"""Launcher-side ingestion of a worker's event outbox (ESC-018).

A sandboxed worker has no write access to events/events.jsonl: with
COMPANY_OUTBOX set, EventLog.append spools to a per-launch file instead. The
launcher calls ingest() after the process exits, and only events a worker
legitimately writes, for the task it was launched on, under its own actor,
reach the real log. Everything else — a forged REVIEW_PASSED, a spoofed
WORKER_STARTED, another task's event — becomes an OUTBOX_REJECTED.
"""

from __future__ import annotations

import fcntl
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from eventlog import EventLog, TornTailError, make_event
from escalations import next_id

# What a worker legitimately writes, read off the `company` verbs and hooks
# it can reach. Never a gate verdict (*_PASSED), a lifecycle event the
# launcher owns (WORKER_*, TASK_*), or anything signed.
WORKER_EVENTS = frozenset({
    "TEST_RUN", "IMPLEMENTATION_READY", "CONTRACT_PUBLISHED",
    "HANDOFF_WRITTEN",                          # `company handoff`
    "TASK_BLOCKED", "DEPENDENCY_WAITING",       # `company event`
    # A gate worker's own failing finding; its PASS is the launcher's, signed.
    "REVIEW_FAILED", "QA_FAILED", "SECURITY_REVIEW_FAILED",
    "ESCALATION_RAISED",                        # `company escalate`
    "LESSON_RECORDED",                          # `company lesson`
    "ADVISORY_FINDING",                         # `company advise-finding`
    "CAPABILITY_LOADED",                        # `company capability load` / `prepare`
    # hooks/policy.py records these when it denies the worker's own call.
    "OWNERSHIP_BLOCKED", "BRANCH_GUARD_BLOCKED", "SECRET_READ_BLOCKED",
})

# Not bound to a task: an escalation, a lesson, an advisor's finding and a
# capability load are legitimately project-level.
TASKLESS_EVENTS = frozenset({
    "ESCALATION_RAISED", "LESSON_RECORDED", "ADVISORY_FINDING", "CAPABILITY_LOADED",
})

# A rejected line is quoted back in OUTBOX_REJECTED; bound it so a worker
# can't use the log as a dumping ground.
_QUOTE_LIMIT = 2000


def _refusal(event, actor: str, task_ids) -> str | None:
    if not isinstance(event, dict):
        return "line is not a JSON object"
    name = event.get("event")
    if name not in WORKER_EVENTS:
        return f"{name!r} is not an event a worker may write"
    if event.get("actor") != actor:
        return f"actor {event.get('actor')!r} is not the launched worker {actor!r}"
    task = event.get("task")
    if task is None:
        return None if name in TASKLESS_EVENTS else f"{name} must name a task"
    if task not in task_ids:
        return f"task {task!r} is not one this worker was launched on"
    return None


def _renumber_escalation(log: EventLog, event: dict) -> dict:
    """Two workers racing `company escalate` both read the same last id; the
    second keeps its escalation under the next free one."""
    data = event.get("data") or {}
    existing = [e for e in log.read() if e.get("event") == "ESCALATION_RAISED"]
    taken = {(e.get("data") or {}).get("id") for e in existing}
    if data.get("id") not in taken:
        return event
    free = next_id(existing)
    while free in taken:
        free = f"ESC-{int(free[4:]) + 1:03d}"
    return {**event, "data": {**data, "id": free, "spooled_id": data.get("id")}}


def ingest(company_root: Path, path: Path, *, actor: str, task_ids,
           project: str) -> dict:
    """Append the acceptable lines of one worker outbox to the event log, record
    an OUTBOX_REJECTED for each other, then rename the file out of the way.

    Returns {"accepted": n, "rejected": n}. Must run in the launcher: with
    COMPANY_OUTBOX in this process's env EventLog.append would spool again.
    """
    if os.environ.get("COMPANY_OUTBOX"):
        raise RuntimeError("outbox.ingest must run in the launcher, not a worker")
    path = Path(path)
    counts = {"accepted": 0, "rejected": 0}
    if not path.exists():
        return counts
    log = EventLog(company_root)
    task_ids = set(task_ids)

    def reject(reason: str, quoted, line_no: int) -> None:
        counts["rejected"] += 1
        log.append(make_event(
            event="OUTBOX_REJECTED", actor=actor, project=project,
            data={"reason": reason, "event": quoted, "line_no": line_no}))

    with open(path, encoding="utf-8", errors="replace") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)  # wait out a writer still mid-line
        lines = fh.read().splitlines()
    for line_no, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            reject("line is not valid JSON", line[:_QUOTE_LIMIT], line_no)
            continue
        reason = _refusal(event, actor, task_ids)
        if reason:
            reject(reason, event if len(line) <= _QUOTE_LIMIT else line[:_QUOTE_LIMIT],
                   line_no)
            continue
        event.pop("seq", None)
        event.pop("spooled", None)
        if event["event"] == "ESCALATION_RAISED":
            event = _renumber_escalation(log, event)
        try:
            log.append(event)
        except TornTailError:
            raise  # the log is unwritable: keep the outbox, lose nothing
        except ValueError as exc:
            reject(f"failed validation: {exc}",
                   event if len(line) <= _QUOTE_LIMIT else line[:_QUOTE_LIMIT], line_no)
            continue
        counts["accepted"] += 1

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path.rename(path.with_name(f"{path.name}.ingested-{stamp}"))
    return counts
