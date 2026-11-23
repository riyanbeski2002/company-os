"""Launcher-side ingestion of a worker's event outbox (ESC-018).

A sandboxed worker has no write access to events/events.jsonl: with
COMPANY_OUTBOX set, EventLog.append spools to a per-launch file instead. The
launcher calls ingest() after the process exits, and only events a worker
legitimately writes, for the task it was launched on, under its own actor,
reach the real log. Everything else — a forged REVIEW_PASSED, a spoofed
WORKER_STARTED, another task's event — becomes an OUTBOX_REJECTED.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path

from eventlog import EventLog, TornTailError, _flock_with_timeout, make_event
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

# The outbox is worker-controlled input. It is read with a size cap, and a
# rejection never quotes it: OUTBOX_REJECTED carries a line number, a byte
# length and a sha256, so the log can't be made to hold a worker's chosen
# bytes — or, were the file ever swapped for a symlink, a secret's.
MAX_OUTBOX_BYTES = 1 << 20
# Past this many OUTBOX_REJECTED in one ingest, one summary stands for the rest.
MAX_REJECTIONS = 20
_REASON_LIMIT = 200
# How long ingest waits for a writer still holding the outbox lock. A leftover
# child holding it forever must not hang the launcher: no verdicts, no WORKER_EXITED.
LOCK_TIMEOUT = 10.0


def _short(value) -> str:
    return repr(value)[:60]


def _refusal(event, actor: str, task_ids) -> str | None:
    if not isinstance(event, dict):
        return "line is not a JSON object"
    name = event.get("event")
    if name not in WORKER_EVENTS:
        return f"{_short(name)} is not an event a worker may write"
    if event.get("actor") != actor:
        return f"actor {_short(event.get('actor'))} is not the launched worker {actor!r}"
    task = event.get("task")
    if task is None:
        return None if name in TASKLESS_EVENTS else f"{name} must name a task"
    if task not in task_ids:
        return f"task {_short(task)} is not one this worker was launched on"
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


def _path_refusal(company_root: Path, path: Path) -> str | None:
    """A worker owns its outbox dir, so a symlink swapped in for the file or any
    directory above it, up to the company root, must not be followed."""
    target = Path(os.path.abspath(path))
    for base in (Path(os.path.abspath(company_root)), Path(os.path.realpath(company_root))):
        try:
            parts = target.relative_to(base).parts
        except ValueError:
            continue
        here = base
        for part in parts:
            here = here / part
            if here.is_symlink():
                return f"{here.relative_to(base)} is a symlink"
        return None
    return "outbox is outside the company root"


def _open_outbox(path: Path):
    """Open the outbox read-only without following a symlink at its parent or
    leaf, and without blocking on a FIFO; return (file, dir_fd, None) or
    (None, None, reason). The caller owns dir_fd and closes it. The fds are
    checked, not the path, so nothing can change between check and read — and
    the dir fd lets the caller rename inside the directory it checked, without
    resolving the path again."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        return None, None, f"outbox directory cannot be opened: {exc.strerror}"
    try:
        fd = os.open(path.name, flags, dir_fd=dir_fd)
    except OSError as exc:
        os.close(dir_fd)
        return None, None, f"outbox cannot be opened without following a link: {exc.strerror}"
    st = os.fstat(fd)
    reason = None
    if not stat.S_ISREG(st.st_mode):
        reason = "outbox is not a regular file"
    elif st.st_uid != os.geteuid():
        reason = "outbox is not owned by the launcher's user"
    elif st.st_nlink != 1:
        reason = "outbox has more than one hard link"
    elif st.st_size > MAX_OUTBOX_BYTES:
        reason = f"outbox is larger than {MAX_OUTBOX_BYTES} bytes"
    if reason:
        os.close(fd)
        os.close(dir_fd)
        return None, None, reason
    return os.fdopen(fd, "rb"), dir_fd, None


def ingest(company_root: Path, path: Path, *, actor: str, task_ids,
           project: str) -> dict:
    """Append the acceptable lines of one worker outbox to the event log, record
    an OUTBOX_REJECTED for each other, then rename the file out of the way.

    Returns {"accepted": n, "rejected": n}. Must run in the launcher: with
    COMPANY_OUTBOX in this process's env EventLog.append would spool again.
    An outbox that is not a plain, launcher-owned, size-capped file is refused
    whole — one OUTBOX_REJECTED, none of it read into the log.
    """
    if os.environ.get("COMPANY_OUTBOX"):
        raise RuntimeError("outbox.ingest must run in the launcher, not a worker")
    path = Path(path)
    counts = {"accepted": 0, "rejected": 0}
    if not os.path.lexists(path):
        return counts
    log = EventLog(company_root)
    task_ids = set(task_ids)
    recorded = 0

    def record(reason: str, **data) -> None:
        log.append(make_event(
            event="OUTBOX_REJECTED", actor=actor, project=project,
            data={"reason": reason[:_REASON_LIMIT], **data}))

    def reject(reason: str, raw: bytes, line_no: int) -> None:
        nonlocal recorded
        counts["rejected"] += 1
        if recorded >= MAX_REJECTIONS:
            return
        recorded += 1
        record(reason, line_no=line_no, bytes=len(raw),
               sha256=hashlib.sha256(raw).hexdigest())

    refusal = _path_refusal(company_root, path)
    fh = dir_fd = None
    if not refusal:
        fh, dir_fd, refusal = _open_outbox(path)
    if refusal:
        counts["rejected"] += 1
        record(refusal, outbox=str(path))
        return counts
    try:
        try:
            _flock_with_timeout(fh, LOCK_TIMEOUT)  # wait out a writer still mid-line
        except TimeoutError:
            counts["rejected"] += 1
            record("outbox still locked", outbox=str(path))
            return counts
        data = fh.read(MAX_OUTBOX_BYTES + 1)  # it may have grown since fstat
        if len(data) > MAX_OUTBOX_BYTES:
            counts["rejected"] += 1
            record(f"outbox is larger than {MAX_OUTBOX_BYTES} bytes", outbox=str(path))
            return counts

        for line_no, raw in enumerate(data.split(b"\n"), 1):
            if not raw.strip():
                continue
            try:
                event = json.loads(raw.decode("utf-8", errors="replace"))
            except ValueError:
                reject("line is not valid JSON", raw, line_no)
                continue
            reason = _refusal(event, actor, task_ids)
            if reason:
                reject(reason, raw, line_no)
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
                reject(f"failed validation: {exc}", raw, line_no)
                continue
            counts["accepted"] += 1

        if counts["rejected"] > recorded:
            record(f"{counts['rejected'] - recorded} further lines rejected, not recorded",
                   suppressed=counts["rejected"] - recorded)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        # Relative to the checked dir fd: the path may have been swapped for a symlink
        # since, and a rename through it would move something else.
        new_name = f"{path.name}.ingested-{stamp}"
        os.rename(path.name, new_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        return counts
    finally:
        fh.close()
        os.close(dir_fd)
