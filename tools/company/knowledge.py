"""Scoped facts (R8): what is true, where it came from, and when it was last
checked.

Three scopes. A *project* fact is a FACT_RECORDED event in that repo's log.
*Machine* and *global* facts are lines in `facts.jsonl` under
$COMPANY_KNOWLEDGE_HOME (default ~/.company/knowledge), appended under flock:
they belong to no repo, so no repo's log can hold them.

Precedence (D-10): machine beats global for the same key. A project fact beats
either only when it says `overrides_global` AND was verified no earlier than
the fact it would override; otherwise the machine/global value stands and the
disagreement is reported as a contradiction, with both sources, rather than
silently resolved.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
from datetime import date, timedelta
from pathlib import Path

from eventlog import EventLog, _flock_with_timeout, compact, make_event

SCOPES = ("project", "machine", "global")
DEFAULT_STALE_DAYS = 30

_KEY = re.compile(r"[a-z0-9][a-z0-9_-]*(\.[a-z0-9][a-z0-9_-]*)*")


def knowledge_home() -> Path:
    return Path(os.environ.get("COMPANY_KNOWLEDGE_HOME")
                or Path.home() / ".company" / "knowledge")


def _facts_path() -> Path:
    return knowledge_home() / "facts.jsonl"


def today() -> date:
    return date.today()


def _check_verified(verified: str) -> str:
    try:
        when = date.fromisoformat(verified)
    except ValueError:
        raise ValueError(f"verified must be a YYYY-MM-DD date, got {verified!r}") from None
    if len(verified) != 10:
        raise ValueError(f"verified must be a YYYY-MM-DD date, got {verified!r}")
    if when > today():
        # A future date would outrank every real verification (D-10).
        raise ValueError(f"verified {verified} is in the future")
    return verified


def record(company_root: Path, *, scope: str, key: str, value: str, source: str,
           recorded_by: str, project: str | None = None, verified: str | None = None,
           overrides_global: bool = False) -> dict:
    """Append one fact and return it. A newer record for the same
    (scope, key) supersedes the older one; nothing is rewritten."""
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {', '.join(SCOPES)}, got {scope!r}")
    if not _KEY.fullmatch(key):
        raise ValueError(f"key must be a dotted slug like 'deploy.region', got {key!r}")
    if not value.strip():
        raise ValueError("a fact requires a value")
    if not source.strip():
        raise ValueError("a fact requires a source — a path, URL, event seq or command "
                         "it can be re-checked against")
    if overrides_global and scope != "project":
        raise ValueError("--overrides-global applies to project facts only")
    fact = {"key": key, "value": value, "scope": scope, "source": source,
            "verified": _check_verified(verified or today().isoformat()),
            "recorded_by": recorded_by}
    if scope == "project":
        fact["overrides_global"] = bool(overrides_global)
        if not project:
            raise ValueError("a project fact requires a project")
        data = {k: v for k, v in fact.items() if k != "recorded_by"}
        EventLog(company_root).append(make_event(
            event="FACT_RECORDED", actor=recorded_by, project=project, data=data))
        return fact
    path = _facts_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        _flock_with_timeout(fh)
        try:
            fh.write(compact(fact) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
    return fact


def _host_facts() -> dict[tuple[str, str], dict]:
    """Latest machine/global fact per (scope, key). A line that isn't a fact
    is skipped, not fatal: one torn write must not hide every other fact."""
    path = _facts_path()
    if not path.exists():
        return {}
    out = {}
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            try:
                fact = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(fact, dict) and fact.get("scope") in ("machine", "global") \
                    and isinstance(fact.get("key"), str):
                out[(fact["scope"], fact["key"])] = fact
    return out


def _project_facts(events: list[dict], project: str) -> dict[str, dict]:
    out = {}
    for ev in events:
        if ev.get("event") != "FACT_RECORDED" or ev.get("project") != project:
            continue
        data = ev.get("data") or {}
        if isinstance(data.get("key"), str):
            out[data["key"]] = {**data, "scope": "project", "recorded_by": ev.get("actor"),
                                "seq": ev.get("seq")}
    return out


def _is_stale(fact: dict, stale_days: int) -> bool:
    try:
        return date.fromisoformat(fact["verified"]) < today() - timedelta(days=stale_days)
    except (KeyError, TypeError, ValueError):
        return True  # no usable verify date is as good as never verified


def resolve(events: list[dict], project: str | None,
            stale_days: int = DEFAULT_STALE_DAYS) -> dict:
    """{"facts": [...], "contradictions": [...]}, facts sorted by key, each the
    winning fact for its key with a `stale` flag. A contradiction is a project
    fact that lost to a machine/global fact holding a different value."""
    host = _host_facts()
    project_facts = _project_facts(events, project) if project else {}
    keys = sorted({k for _, k in host} | set(project_facts))
    facts, contradictions = [], []
    for key in keys:
        base = host.get(("machine", key)) or host.get(("global", key))
        proj = project_facts.get(key)
        winner = base or proj
        if base and proj:
            wins = proj.get("overrides_global") is True \
                and str(proj.get("verified")) >= str(base.get("verified"))
            winner = proj if wins else base
            if not wins and proj.get("value") != base.get("value"):
                contradictions.append({
                    "key": key, "kept": base, "ignored": proj,
                    "sources": [base.get("source"), proj.get("source")],
                    "reason": "project fact does not override: "
                              + ("it is older than" if proj.get("overrides_global") is True
                                 else "it does not set overrides_global over")
                              + f" the {base['scope']} fact",
                })
        facts.append({**winner, "stale": _is_stale(winner, stale_days)})
    return {"facts": facts, "contradictions": contradictions}
