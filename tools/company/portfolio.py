"""The data layer under the Command Center: one repo's event log folded into
plain-dict shapes that the terminal app, the web view and the pixel view all
render the same way. No textual, and nothing here writes: it reads each repo's
events.jsonl and (for liveness) its worker pid files, never the other way.

The four shapes (plain dicts, JSON-ready):

  RepoSummary  {repo, name, onboarded, counts_by_state, blocking_escalations,
                open_escalations, running_workers, last_activity,
                settled_spend_today, error}
  InboxItem    {repo, esc, rank}
  AgentCard    {name, role, repo, task, task_title, phase, elapsed_s, usd, flag}
  PipelineNode {id, title, status, gates, deps}

`company portfolio --json` is a list of RepoSummary, one per registry entry.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

import costs
import escalations
import gatesig
import render
import taskstate
from eventlog import EventLog

# Fixed on purpose: an agent's name is hash(actor) -> index, so the same actor
# gets the same name in every view and every run. Reordering renames everyone.
NAMES = (
    "Ada", "Alan", "Grace", "Linus", "Margaret", "Dennis", "Barbara", "Ken",
    "Radia", "Donald", "Frances", "Edsger", "Hedy", "Claude", "Katherine",
    "Tim", "Joan", "Guido", "Sophie", "Bjarne", "Annie", "Niklaus", "Lynn",
    "Brian", "Mary", "Vint", "Karen", "Rob", "Shafi", "Leslie", "Jean", "Larry",
)


def agent_name(actor: str) -> str:
    """Stable display name for an actor id. sha256, not hash(): Python's is
    salted per process."""
    digest = hashlib.sha256(actor.encode("utf-8")).digest()
    return NAMES[int.from_bytes(digest[:4], "big") % len(NAMES)]


# --- folds over one repo's events --------------------------------------------

def last_activity(events: list[dict]) -> str | None:
    """The ts of the last event in the log, None for an empty one."""
    return events[-1].get("ts") if events else None


def running_workers(events: list[dict], project: str | None = None) -> list[dict]:
    """WORKER_STARTED minus WORKER_EXITED, per actor: the actors whose last
    lifecycle event is a start. [{actor, role, task, started_at}], oldest first;
    only one project's with `project`."""
    running: dict[str, dict] = {}
    for ev in events:
        if project and ev.get("project") != project:
            continue
        name = ev.get("event")
        actor = ev.get("actor", "")
        if name == "WORKER_STARTED":
            running.pop(actor, None)  # a relaunch under the same id moves to the back
            running[actor] = {"actor": actor, "role": (ev.get("data") or {}).get("role"),
                              "task": ev.get("task"), "started_at": ev.get("ts")}
        elif name == "WORKER_EXITED":
            running.pop(actor, None)
    return list(running.values())


def _parse_ts(ts: str | None) -> datetime | None:
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def _local_day(ts: str | None) -> str | None:
    then = _parse_ts(ts)
    return then.astimezone().date().isoformat() if then else None


def spend_by_day(events: list[dict]) -> dict[str, float]:
    """Sum of cost_usd_estimate on WORKER_EXITED, keyed by local date. Only
    exits carry a cost, so this is settled spend, never a live figure."""
    out: dict[str, float] = {}
    for ev in costs.dedupe_worker_exits(events):
        if ev.get("event") != "WORKER_EXITED":
            continue
        data = ev.get("data") or {}
        cost = data.get("cost_usd_estimate", data.get("cost_usd"))
        day = _local_day(ev.get("ts"))
        if day and isinstance(cost, (int, float)) and not isinstance(cost, bool):
            out[day] = out.get(day, 0.0) + cost
    return out


def _today(now: datetime | None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone().date().isoformat()


# --- per-repo digest, cached by the log's (mtime, size) -----------------------

_cache: dict[str, tuple[tuple[int, int], dict]] = {}


def _read_key(root: Path) -> bytes | None:
    """gatesig.load_key, minus its side effect of writing the secrets dir's
    .gitignore: the portfolio must not change a repo."""
    try:
        return bytes.fromhex(gatesig.key_path(root).read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None


def _fold(root: Path) -> dict:
    events = EventLog(root).read()
    key = _read_key(root)
    trusted = gatesig.trusted_events(events, key)
    return {
        "root": root,
        "tasks": taskstate.fold(events, key),
        "gate_key": key,
        "escalations": list(escalations.fold(trusted).values()),
        "running_workers": running_workers(events),
        "last_activity": last_activity(events),
        "spend_by_day": spend_by_day(events),
        # all stall detection needs from the log (render.workers_that_ended_cleanly)
        "lifecycle": [e for e in events if e.get("event") in
                      ("WORKER_STARTED", "WORKER_EXITED", "TASK_FAILED")],
    }


def digest(root) -> dict:
    """One repo's folded state: tasks, open escalations, running workers, last
    activity, spend per day. Re-folded only when events.jsonl's (mtime, size)
    changed; raises OSError / ValueError for a log that cannot be read (or is a
    symlink)."""
    root = Path(root)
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


# --- the four shapes ----------------------------------------------------------

def _blocking(escs: list[dict]) -> int:
    return sum(1 for e in escs if e.get("blocking"))


def repo_summary(entry: dict, now: datetime | None = None) -> dict:
    """RepoSummary for one tui.recent.describe() entry. Never raises: whatever
    stops the repo being read lands in `error`, with the numbers left empty."""
    row = {"repo": entry["path"], "name": entry["name"], "onboarded": entry["onboarded"],
           "counts_by_state": {}, "blocking_escalations": 0, "open_escalations": 0,
           "running_workers": 0, "last_activity": None, "settled_spend_today": 0.0,
           "error": None}
    if entry["missing"] and not entry["onboarded"]:
        row["error"] = "folder missing or no longer holds a .company/"
        return row
    if not entry["onboarded"]:
        row["error"] = "not onboarded: no .company/events/"
        return row
    try:
        d = digest(Path(entry["path"]) / ".company")
    except (OSError, ValueError, KeyError, TypeError) as exc:  # ValueError: a corrupt line
        row["error"] = f"cannot read the event log: {exc}"
        return row
    counts: dict[str, int] = {}
    for task in d["tasks"].values():
        counts[task.get("status", "UNKNOWN")] = counts.get(task.get("status", "UNKNOWN"), 0) + 1
    row.update(counts_by_state=counts, blocking_escalations=_blocking(d["escalations"]),
               open_escalations=len(d["escalations"]), running_workers=len(d["running_workers"]),
               last_activity=d["last_activity"],
               settled_spend_today=round(d["spend_by_day"].get(_today(now), 0.0), 6))
    return row


def portfolio(entries: list[dict], now: datetime | None = None) -> list[dict]:
    """One RepoSummary per registry entry, in registry order."""
    return [repo_summary(e, now) for e in entries]


def inbox(digests: dict[str, dict]) -> list[dict]:
    """Open escalations across repos ({repo path: digest}) as InboxItems: blocking
    first, then oldest first; `rank` is the 1-based position."""
    items = [(repo, esc) for repo, d in digests.items() for esc in d["escalations"]]
    items.sort(key=lambda it: (not it[1].get("blocking"), it[1].get("raised_at") or "",
                               it[0], it[1].get("id") or ""))
    return [{"repo": repo, "esc": esc, "rank": rank} for rank, (repo, esc) in enumerate(items, 1)]


def agent_cards(repo: str, d: dict, now: datetime | None = None) -> list[dict]:
    """AgentCard per running worker of one repo digest. `usd` is None: spend
    only arrives on WORKER_EXITED, so a live card has none to show. Phase is
    reviewing for a gate role, else waiting on an open escalation for its task,
    else working. flag is STUCK (the repo's stalled) or EARLY (its early_warning)."""
    now = now or datetime.now(timezone.utc)
    tasks = list(d["tasks"].values())
    stalled = {**render.detect_stale_tasks(tasks),
               **render.detect_stalls(d["root"], tasks, d["lifecycle"])}
    blockers = {e["task"]: e for e in d["escalations"] if e.get("blocking") and e.get("task")}
    early = {k: v for k, v in render.detect_early_warning_tasks(tasks, blockers, now).items()
             if k not in stalled}
    waiting = {e.get("task") for e in d["escalations"]}
    cards = []
    for w in d["running_workers"]:
        task = d["tasks"].get(w["task"]) or {}
        if w["role"] in taskstate.GATE_ROLES:
            phase = "reviewing"
        elif w["task"] in waiting:
            phase = "waiting"
        else:
            phase = "working"
        started = _parse_ts(w["started_at"])
        cards.append({
            "name": agent_name(w["actor"]), "role": w["role"], "repo": repo, "task": w["task"],
            "task_title": task.get("title"), "phase": phase,
            "elapsed_s": max(0, int((now - started).total_seconds())) if started else None,
            "usd": None,
            "flag": "STUCK" if w["task"] in stalled else "EARLY" if w["task"] in early else None,
        })
    return cards


def pipeline_nodes(d: dict) -> list[dict]:
    """PipelineNode per task of one repo digest: gates is {gate: satisfied}
    (passed or waived at the reviewed commit), deps the task's depends_on."""
    return [{"id": t["id"], "title": t.get("title"), "status": t.get("status"),
             "gates": {g: taskstate.gate_satisfied(t, g, d["gate_key"])
                       for g in t.get("gates") or []},
             "deps": list(t.get("depends_on") or [])}
            for t in d["tasks"].values()]
