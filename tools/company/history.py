"""The web command center's time series: one repo's event log folded into per-day
counters, task state transitions and worker spans. Read-only, like portfolio.py:
it reads events.jsonl and its signing key, never writes either.

    history(root, days) -> {
      days:        [{date, repo, done, started, gate_pass, gate_fail,
                     spend_settled, worker_minutes}],   # one per UTC day, oldest first
      transitions: [{repo, task, from, to, at}],        # log order
      workers:     [{repo, actor, role, task, start, end, usd}],  # end/usd null while running
    }

Days are UTC dates of the event's `ts`. `done` / `started` count distinct tasks
that moved to DONE / IN_PROGRESS that day; `gate_pass` / `gate_fail` count the
reviewers' verdict events; `spend_settled` is the sum of cost_usd_estimate on
WORKER_EXITED (the only event that carries a cost, so never a live figure);
`worker_minutes` is span time falling on that day (a running span counts to now).
Only trusted events are folded (gatesig.trusted_events), and an event that cannot
be read as one (not an object, no usable ts) is skipped, never raised on.
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import costs
import gatesig
import portfolio
import taskstate
from eventlog import GATE_EVENT, GATE_FAIL_EVENT, EventLog

MAX_DAYS = 90
DEFAULT_DAYS = 14
_GATE_PASS = frozenset(GATE_EVENT.values())
_GATE_FAIL = frozenset(GATE_FAIL_EVENT.values())


def _cost(ev: dict) -> float | None:
    """The event's cost_usd_estimate as a float, or None unless it is a real,
    finite, non-negative number: a NaN, Infinity (1e999 parses as one), an int
    too big for a float or a negative cost is a forged or broken figure, not spend."""
    cost = (ev.get("data") or {}).get("cost_usd_estimate")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) \
            or not 0 <= cost <= sys.float_info.max:  # False for NaN
        return None
    return float(cost)


def _next_status(status: str, ev: dict) -> str:
    """The task's status after `ev`: taskstate.fold's rules for what moves it,
    kept to the ones that change a status (fold itself returns only the end state)."""
    name, data = ev.get("event"), ev.get("data") or {}
    if name == "TASK_CREATED":
        return "PLANNED" if status == "DRAFT" else status
    if name == "TASK_SNAPSHOT":
        return data.get("status") or status
    if name == "STATUS_CHANGED":
        return data.get("to") or status
    implied = taskstate.IMPLIED_STATUS.get(name)
    if (name == "TASK_BLOCKED" and (data.get("attempted_transition")
                                    or data.get("stage") == "integration")) \
            or (name == "WORKER_STARTED" and data.get("role") in taskstate.GATE_ROLES):
        implied = None
    if implied is None:
        return status
    if status == "MERGED" and name == "TASK_COMPLETED":
        return implied
    return status if status in taskstate.TERMINAL_STATUSES else implied


def _readable(ev) -> dict | None:
    """`ev` if the fold can use it: an object with a string event and actor, a
    parseable ts and an object `data` whose role / to / status are strings; None for anything else (skipped). A
    non-string session_id is dropped from a copy so the exit dedupe can hash it."""
    if not isinstance(ev, dict) or not isinstance(ev.get("event"), str) \
            or not isinstance(ev.get("actor", ""), str) or not portfolio._parse_ts(ev.get("ts")):
        return None
    data = ev.get("data")
    if data is None:
        return ev
    if not isinstance(data, dict) \
            or not all(isinstance(data.get(k, ""), str) for k in ("role", "to", "status")):
        return None
    if not isinstance(data.get("session_id", ""), str):
        return {**ev, "data": {k: v for k, v in data.items() if k != "session_id"}}
    return ev


def _bucket(days: dict, ts: datetime) -> dict:
    return days.setdefault(ts.date().isoformat(), {
        "done": set(), "started": set(), "gate_pass": 0, "gate_fail": 0, "spend_settled": 0.0})


def _fold(root: Path) -> dict:
    """Everything history() needs from the log, independent of the window and of
    the clock: per-day buckets, every transition, every worker span (end None while
    open). This is what gets cached."""
    events = [e for e in map(_readable, EventLog(root).read()) if e]
    trusted = gatesig.trusted_events(events, portfolio._read_key(root))
    events = costs.dedupe_worker_exits(trusted)
    days: dict[str, dict] = {}
    status: dict[str, str] = {}
    transitions: list[dict] = []
    open_spans: dict[str, dict] = {}
    spans: list[dict] = []
    for ev in events:
        name, actor, task = ev.get("event"), ev.get("actor") or "", ev.get("task")
        at = ev["ts"]
        day = _bucket(days, portfolio._parse_ts(at))
        if name in _GATE_PASS:
            day["gate_pass"] += 1
        elif name in _GATE_FAIL:
            day["gate_fail"] += 1
        if isinstance(task, str) and task:
            before = status.setdefault(task, "DRAFT")
            after = status[task] = _next_status(before, ev)
            if after != before:
                transitions.append({"task": task, "from": before, "to": after, "at": at})
                if after == "DONE":
                    day["done"].add(task)
                elif after == "IN_PROGRESS":
                    day["started"].add(task)
        if name == "WORKER_STARTED":
            if actor in open_spans:  # relaunched under the same id: the earlier span ended there
                spans.append({**open_spans.pop(actor), "end": at})
            open_spans[actor] = {"actor": actor, "role": (ev.get("data") or {}).get("role"),
                                 "task": task, "start": at, "end": None, "usd": None}
        elif name == "WORKER_EXITED":
            cost = _cost(ev)
            if cost is not None and math.isfinite(day["spend_settled"] + cost):
                day["spend_settled"] += cost
            span = open_spans.pop(actor, None)
            if span:
                spans.append({**span, "end": at, "usd": cost})
    spans.extend(open_spans.values())
    spans.sort(key=lambda s: s["start"])
    return {"days": days, "transitions": transitions, "workers": spans}


_cache: dict[str, tuple[tuple[int, int], dict]] = {}


def _folded(root: Path) -> dict:
    """_fold, re-run only when events.jsonl's (mtime, size) changed; raises
    OSError / ValueError for a log that cannot be read (or is a symlink)."""
    path = EventLog(root).path
    if path.is_symlink():  # a repo's log is its own file; a link could point anywhere
        raise OSError(f"{path} is a symlink; refusing to read it")
    stat = path.stat()
    sig = (stat.st_mtime_ns, stat.st_size)
    hit = _cache.get(str(path))
    if hit and hit[0] == sig:
        return hit[1]
    folded = _fold(root)
    _cache[str(path)] = (sig, folded)
    return folded


def _minutes_on(span: dict, day: datetime, now: datetime) -> float:
    """Minutes of `span` that fall on the UTC day starting at `day`."""
    start = portfolio._parse_ts(span["start"])
    end = portfolio._parse_ts(span["end"]) if span["end"] else now
    lo, hi = max(start, day), min(end or now, day + timedelta(days=1))
    return max(0.0, (hi - lo).total_seconds() / 60)


def history(repo_company_root, days: int = DEFAULT_DAYS, now: datetime | None = None) -> dict:
    """One repo's series for the last `days` UTC days (clamped to 1..MAX_DAYS),
    today included. `repo_company_root` is the repo's .company/ folder; the repo's
    name is its parent folder's. Raises OSError / ValueError for a log that cannot
    be read."""
    root = Path(repo_company_root)
    repo = root.resolve().parent.name
    days = min(max(int(days), 1), MAX_DAYS)
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    folded = _folded(root)
    window = [today - timedelta(days=n) for n in range(days - 1, -1, -1)]
    first = window[0].strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    for day in window:
        date = day.date().isoformat()
        b = folded["days"].get(date, {})
        rows.append({
            "date": date, "repo": repo,
            "done": len(b.get("done", ())), "started": len(b.get("started", ())),
            "gate_pass": b.get("gate_pass", 0), "gate_fail": b.get("gate_fail", 0),
            "spend_settled": round(b.get("spend_settled", 0.0), 6),
            "worker_minutes": round(sum(_minutes_on(s, day, now) for s in folded["workers"]), 1),
        })
    return {
        "days": rows,
        "transitions": [{"repo": repo, **t} for t in folded["transitions"] if t["at"] >= first],
        "workers": [{"repo": repo, **s} for s in folded["workers"]
                    if s["end"] is None or s["end"] >= first],
    }
