"""Stop-the-line (R4): two launches of one role on a task that each died on the
environment — a sandbox that refused to run the gate, a missing module — are
not evidence about the work. A third launch pays for the same probe and
reproduces the same failure, so `company run` refuses it until someone says
the environment was fixed (`--env-fixed`), or the work itself changes
(a new IMPLEMENTATION_READY, or a TASK_AMENDED)."""

from __future__ import annotations

import re

NO_EXEC_PREFIX = "gate blocked, did not execute"
ENV_FAILURE = re.compile(
    r"sandbox|EPERM|Operation not permitted|command not found|"
    r"No such file or directory|ModuleNotFoundError|node_modules|docker", re.I)


def _launched(ev: dict, task_id: str) -> bool:
    """A WORKER_STARTED that covers this task: a solo launch names it, a gate-group
    launch carries no task and lists its members in data.tasks."""
    if ev.get("task"):
        return ev["task"] == task_id
    return task_id in ((ev.get("data") or {}).get("tasks") or [])


def _env_failure(ev: dict) -> bool:
    data = ev.get("data") or {}
    if ev.get("event") == "GATE_NO_VERDICT":
        return str(data.get("reason") or "").startswith(NO_EXEC_PREFIX)
    return bool(ENV_FAILURE.search(f"{data.get('reason') or ''} {data.get('detail') or ''}"))


def classify(events: list[dict], task_id: str, role: str) -> dict | None:
    """None, or {reason, seqs}: the last two launches of `role` on `task_id`
    each ended in an environment failure, and nothing changed the work since.
    `seqs` are the failure events, oldest first."""
    launches: list[dict] = []
    for ev in events:
        name = ev.get("event")
        if name in ("IMPLEMENTATION_READY", "TASK_AMENDED") and ev.get("task") == task_id:
            launches = []  # the work changed: the failures before it are history
        elif name == "WORKER_STARTED" and _launched(ev, task_id):
            launches.append({"role": (ev.get("data") or {}).get("role"), "failure": None})
        elif ev.get("task") == task_id and name in ("GATE_NO_VERDICT", "TASK_BLOCKED") \
                and _env_failure(ev):
            # A concurrent gate of another role may have launched since, so a
            # verdict names its own role; a block has no role and ends the latest launch.
            want = (ev.get("data") or {}).get("role") if name == "GATE_NO_VERDICT" else None
            ended = next((l for l in reversed(launches)
                          if want is None or l["role"] == want), None)
            if ended and ended["role"] == role and ended["failure"] is None:
                ended["failure"] = ev.get("seq")

    last_two = [l for l in launches if l["role"] == role][-2:]
    if len(last_two) < 2 or any(l["failure"] is None for l in last_two):
        return None
    return {"reason": f"the last two {role} launches on {task_id} each ended in an "
                      f"environment failure (events {last_two[0]['failure']}, "
                      f"{last_two[1]['failure']})",
            "seqs": [l["failure"] for l in last_two]}
