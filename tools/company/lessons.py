"""The retrospective loop (V2): corrections become durable, not personal.

Before this, a correction from Riyan only became durable via a personal habit
— hand-writing it to `tasks/lessons.md` in whatever repo happened to be open.
Nothing in Company OS itself captured it, so the same mistake could recur on
a different project with no way to know it had already been made and fixed
once. This is the mechanism the report called Task Observer feeding a
Capability Curator, sized down to what V1/V2 actually needs: append-only,
per-repo, queryable, and it feeds the SAME registry-approval flow as
`capability-curator` rather than a second parallel one.

A lesson is a PATTERN worth not repeating, not a one-off mistake. "I fixed a
typo" is not a lesson; "the deploy script silently swallows the exit code, so
three runs looked green when they'd failed" is.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import gitutil
import staffing
from eventlog import EventLog, make_event
from quarantine import quarantined_seqs as _quarantined_seqs


def parse_source_ref(raw: str) -> dict:
    """`type:ref` (e.g. `commit:6f2fea7`, `test_run:318`, `task:T-14`), or a
    JSON object — the same compact-string-or-JSON shape `--evidence` takes.
    A seq-typed ref (`test_run`/`review`) that is all digits becomes an int.
    Shape is checked once, at append, by eventlog's validate()."""
    raw = raw.strip()
    if raw.startswith("{"):
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"source_ref is not valid JSON: {exc}") from exc
    kind, sep, value = raw.partition(":")
    if not sep:
        raise ValueError(f"source_ref must be type:ref or a JSON object, got {raw!r}")
    value = value.strip()
    if kind in ("test_run", "review") and value.isdigit():
        value = int(value)
    return {"type": kind.strip(), "ref": value}


PROSE_DEBT = "prose-debt"
# Lessons recorded before dispositions existed fold with this one.
UNKNOWN_DISPOSITION = "unknown"
# Two unretired prose-debt lessons sharing this many meaningful words are the
# same pattern recurring: prose alone did not stop it, so it needs code.
REPEAT_MIN_SHARED = 3
REPEAT_NEXT_STEP = "file a task for the code owner to enforce this in code"


def resolve_commit(company_root: Path, sha: str) -> str:
    """The full SHA a 7-40 hex `sha` names in the main checkout, or ValueError.
    Through gitutil.git_trusted — this runs in the PM's process (ESC-014)."""
    sha = sha.strip()
    if not re.fullmatch(r"[0-9a-f]{7,40}", sha):
        raise ValueError(f"{sha!r} is not a commit SHA (7-40 hex characters)")
    r = gitutil.git_trusted(company_root.parent, "rev-parse", "--verify", "--quiet",
                            "--end-of-options", f"{sha}^{{commit}}",
                            capture_output=True, text=True)
    if r.returncode != 0:
        raise ValueError(f"{sha} does not resolve to a commit in this repository — "
                         f"an enforcement claim must point at code that exists")
    return r.stdout.strip()


def parse_disposition(company_root: Path, raw: str) -> str:
    """`enforced:<sha>` (normalised to the full SHA) or `prose-debt`."""
    raw = (raw or "").strip()
    if raw == PROSE_DEBT:
        return raw
    kind, sep, sha = raw.partition(":")
    if kind == "enforced" and sep:
        return f"enforced:{resolve_commit(company_root, sha)}"
    raise ValueError(f"disposition must be enforced:<sha> (the commit that makes the "
                     f"pattern impossible in code) or {PROSE_DEBT}, got {raw!r}")


def record(company_root: Path, *, project: str, pattern: str, evidence: str,
          fix: str, disposition: str, actor: str | None = None,
          skill: str | None = None, source_ref: dict | None = None) -> dict:
    """`skill` is what closes the loop this event log used to leave open: a
    lesson that names the skill/agent it's about is queryable by
    `fold(..., skill=...)`, so 2+ lessons touching the same skill become a
    concrete signal that skill needs a real patch — not a hope that someone
    remembers to go read the log.

    `source_ref` optionally cites where the lesson came from — see
    eventlog.SOURCE_REF_TYPES, which validates its shape at append. Absent is
    the common, valid case.

    `disposition` is where the fix lives: `enforced:<sha>` — code now prevents
    the pattern — or `prose-debt` — only prose says not to. A prose-debt lesson
    overlapping an unretired one of the same project is a repeat: the result
    then carries `repeat_of` and `next_step`. Deliberately not an escalation —
    that would be one more thing for Riyan to touch."""
    if not pattern.strip():
        raise ValueError("a lesson requires a pattern — what kept happening, not just what happened once")
    if not fix.strip():
        raise ValueError("a lesson requires the fix that was actually applied — "
                         "an observation with no fix is a complaint, not a lesson")
    if not evidence.strip():
        raise ValueError(
            "a lesson requires evidence of what actually happened. A vague "
            "feeling that something went wrong is not a pattern worth recording."
        )

    disposition = parse_disposition(company_root, disposition)

    log = EventLog(company_root)
    repeat_of = []
    if disposition == PROSE_DEBT:
        debt = [l for l in fold(log.read(), project) if l["disposition"] == PROSE_DEBT]
        repeat_of = sorted({h["lesson"] for h in staffing.find_matching_lessons(
            [{"id": "new", "title": f"{pattern} {fix}"}], debt,
            threshold=0, min_shared=REPEAT_MIN_SHARED)})

    data = {"pattern": pattern, "fix": fix, "disposition": disposition}
    if skill:
        data["skill"] = skill
    if source_ref is not None:
        data["source_ref"] = source_ref
    log.append(make_event(
        event="LESSON_RECORDED", actor=actor or "company-pm",
        project=project, data=data, evidence={"log": evidence}))
    if repeat_of:
        return {**data, "repeat_of": repeat_of, "next_step": REPEAT_NEXT_STEP}
    return data


def retire(company_root: Path, lesson_id: str, *, enforced: str, reason: str,
           actor: str | None = None) -> dict:
    """Retire a lesson whose fix has landed in code, so it stops being injected
    into packets and matched at plan time. Appends LESSON_RETIRED under the
    lesson's own project."""
    if not reason.strip():
        raise ValueError("retiring a lesson requires a --reason")
    log = EventLog(company_root)
    match = [l for l in fold(log.read()) if l["id"] == lesson_id]
    if not match:
        raise ValueError(f"no active lesson {lesson_id!r} (unknown, quarantined or already retired)")
    sha = resolve_commit(company_root, enforced)
    data = {"lesson": lesson_id, "enforced": sha, "reason": reason}
    log.append(make_event(
        event="LESSON_RETIRED", actor=actor or "company-pm",
        project=match[0]["project"], data=data, evidence={"commit": sha}))
    return data


def fold(events: list[dict], project: str | None = None,
        skill: str | None = None, include_retired: bool = False) -> list[dict]:
    """Every recorded lesson, oldest first.

    A lesson is not 'resolved' — the fix already happened by the time it's
    recorded. What matters is that the next task, on this repo or another, can
    be told to check it. It leaves that flow only when a LESSON_RETIRED says its
    fix now lives in code; `include_retired` keeps it, marked under `retired`.
    A lesson recorded before dispositions existed folds as 'unknown'.

    `skill` filters to lessons tagged with that skill/agent name — this is
    the query that turns repeated lessons into a concrete signal a skill
    needs patching, instead of accumulating unread.

    A seq named by a LESSONS_QUARANTINED correction is skipped (quarantine.py):
    test-fixture lessons that leaked into the real log aren't deleted from the
    append-only log, they're disregarded here — so the unfiltered fold used by
    cross-project listing and `skills_with_repeated_lessons` stops counting
    them, which a project filter alone never did for a fold across all projects.
    """
    quarantined = _quarantined_seqs(events)
    retired = {(ev.get("data") or {}).get("lesson"): ev.get("data")
               for ev in events if ev.get("event") == "LESSON_RETIRED"}
    out = []
    for ev in events:
        if ev.get("event") != "LESSON_RECORDED":
            continue
        if ev.get("seq") in quarantined:
            continue
        if project and ev.get("project") != project:
            continue
        data = ev.get("data") or {}
        if skill and data.get("skill") != skill:
            continue
        lesson_id = f"LESSON-{ev.get('seq')}"
        if lesson_id in retired and not include_retired:
            continue
        out.append({
            "id": lesson_id,
            "project": ev.get("project"),
            "disposition": data.get("disposition") or UNKNOWN_DISPOSITION,
            "retired": retired.get(lesson_id),
            "ts": ev.get("ts"),
            "actor": ev.get("actor"),
            "pattern": data.get("pattern"),
            "fix": data.get("fix"),
            "skill": data.get("skill"),
            "source_ref": data.get("source_ref"),
            "evidence": (ev.get("evidence") or {}).get("log"),
        })
    return out


def count_by_disposition(found: list[dict]) -> dict[str, int]:
    """`enforced` (whatever the SHA), `prose-debt`, `unknown` -> how many."""
    counts: dict[str, int] = {}
    for lesson in found:
        kind = lesson["disposition"].partition(":")[0]
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def skills_with_repeated_lessons(events: list[dict], threshold: int = 2) -> dict[str, int]:
    """Skills/agents with `threshold`+ lessons tagged against them — the
    actual trigger for "this skill needs a real patch," not a hope someone
    remembers to go read the log. A single lesson might be a one-off; a
    repeated one is the golden-path-worth-harvesting signal."""
    counts: dict[str, int] = {}
    for lesson in fold(events):
        skill = lesson.get("skill")
        if skill:
            counts[skill] = counts.get(skill, 0) + 1
    return {s: n for s, n in counts.items() if n >= threshold}
