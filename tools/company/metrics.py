"""Delivery metrics (`company metrics`) — pure aggregation over the event log,
kept apart from the verb (verbs/metrics.py) so it is directly testable.

Per merged task, and in total: lead time (TASK_CREATED -> first MERGED), where
that time went (busy / riyan / dependency / nobody), implementer and gate
launches, failed verdicts, escalations raised, and cost per merge.

The idle split is tools/lead_time.py's — its `intervals` and `covered` are
imported, not reimplemented, so this can't drift from the review's numbers.
Launches are counted from WORKER_STARTED (one per launch), never from
WORKER_EXITED (historical logs carry two per session). Cost is the sum of
`cost_usd_estimate` over `costs.dedupe_worker_exits`, so a doubled exit is
charged once.
"""

from __future__ import annotations

import collections
import datetime as dt
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lead_time  # noqa: E402
from costs import dedupe_worker_exits  # noqa: E402

COHORT_DAYS = 30


def _day(s: str) -> float:
    """YYYY-MM-DD (UTC midnight) -> epoch seconds. ValueError if malformed."""
    return dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc).timestamp()


def _task_rows(events: list[dict]) -> list[dict]:
    """One row per task that was created and then merged (first of each)."""
    created, merged = {}, {}
    impl = collections.Counter()
    gates = collections.Counter()
    fails = collections.Counter()
    escalations = collections.Counter()
    for e in events:
        k, d = lead_time.task_of(e), e.get("data") or {}
        name = e["event"]
        if name == "TASK_CREATED" and k:
            created.setdefault(k, e["ts"])
        elif name == "MERGED" and k:
            merged.setdefault(k, e["ts"])
        elif name == "WORKER_STARTED":
            for x in [k] if k else list(d.get("tasks") or []):
                if d.get("role") in lead_time.GATE_ROLES:
                    gates[x] += 1
                elif d.get("role") in lead_time.IMPL_ROLES:
                    impl[x] += 1
        elif name in lead_time.FAILED and k:
            fails[k] += 1
        elif name == "ESCALATION_RAISED" and k:
            escalations[k] += 1

    busy, riyan, dep = lead_time.intervals(events)
    rows = []
    for k, m in merged.items():
        if k not in created or m < created[k]:
            continue
        lo, hi = lead_time.ts(created[k]), lead_time.ts(m)
        b = lead_time.covered(busy[k], lo, hi)
        r = lead_time.covered(riyan[k], lo, hi, minus=busy[k])
        dp = lead_time.covered(dep[k], lo, hi,
                               minus=lead_time.union(busy[k], riyan[k]))
        rows.append({
            "task": k, "created": created[k], "merged": m,
            "lead_s": hi - lo, "busy_s": b, "riyan_s": r, "dependency_s": dp,
            "nobody_s": max(0.0, hi - lo - b - r - dp),
            "impl_launches": impl[k], "gate_launches": gates[k],
            "failed_verdicts": fails[k], "escalations": escalations[k]})
    return sorted(rows, key=lambda r: (r["merged"], r["task"]))


def _summary(rows: list[dict], cost: float) -> dict:
    n = len(rows)
    if not n:
        return {"merges": 0, "cost_usd_total": round(cost, 4)}
    lead = sum(r["lead_s"] for r in rows) or 1.0

    def per_merge(key):
        return round(sum(r[key] for r in rows) / n, 2)

    def median(key):
        return round(statistics.median(r[key] for r in rows), 2)

    return {
        "merges": n,
        "lead_h_median": round(statistics.median(r["lead_s"] for r in rows) / 3600, 2),
        # time-weighted shares of all lead time in the set
        "share_busy_pct": round(100 * sum(r["busy_s"] for r in rows) / lead, 1),
        "share_riyan_pct": round(100 * sum(r["riyan_s"] for r in rows) / lead, 1),
        "share_dependency_pct": round(100 * sum(r["dependency_s"] for r in rows) / lead, 1),
        "share_nobody_pct": round(100 * sum(r["nobody_s"] for r in rows) / lead, 1),
        "impl_launches_per_merge": per_merge("impl_launches"),
        "gate_launches_per_merge": per_merge("gate_launches"),
        "failed_verdicts_per_merge": per_merge("failed_verdicts"),
        "escalations_per_merge": per_merge("escalations"),
        "impl_launches_median": median("impl_launches"),
        "gate_launches_median": median("gate_launches"),
        "failed_verdicts_median": median("failed_verdicts"),
        "escalations_median": median("escalations"),
        "cost_usd_total": round(cost, 4),
        "cost_usd_per_merge": round(cost / n, 4),
    }


def _cost_since(events: list[dict], since: float | None) -> float:
    return sum(
        (e.get("data") or {}).get("cost_usd_estimate") or 0
        for e in dedupe_worker_exits(events)
        if e["event"] == "WORKER_EXITED"
        and (since is None or lead_time.ts(e["ts"]) >= since))


def compute(events: list[dict], project: str | None = None,
            since: str | None = None, now: float | None = None) -> dict:
    """Metrics over `events`, restricted to `project` and to merges at or
    after the `since` day (YYYY-MM-DD, UTC); exits are windowed the same way,
    so cost per merge compares like with like. `now` (epoch seconds, default
    the current time) anchors the last-30-days cohort."""
    if project:
        events = [e for e in events if e.get("project") == project]
    # intervals() pairs exits by actor; the deduped list keeps the real one.
    events = dedupe_worker_exits(events)
    floor = _day(since) if since else None
    if now is None:
        now = dt.datetime.now(dt.timezone.utc).timestamp()
    recent = now - COHORT_DAYS * 86400

    rows = [r for r in _task_rows(events)
            if floor is None or lead_time.ts(r["merged"]) >= floor]
    last = [r for r in rows if lead_time.ts(r["merged"]) >= recent]
    return {
        "project": project,
        "since": since,
        "total": _summary(rows, _cost_since(events, floor)),
        f"last_{COHORT_DAYS}_days": _summary(
            last, _cost_since(events, max(recent, floor or recent))),
        "tasks": rows,
    }
