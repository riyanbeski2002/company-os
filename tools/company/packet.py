"""Task packet rendering (§5).

A Tier-2 worker receives exactly this and nothing else: no CEO conversation, no
company history, no other worker's reasoning, no PM deliberation. The role
definition already lives in the agent file — this does not re-teach the worker
what a senior backend engineer is.

Budget: ~3.5k tokens. Over budget means the task is too big or the scoping was
lazy, so `render` raises rather than quietly shipping a bloated packet.
"""

from __future__ import annotations

import json
from pathlib import Path


# ESC-026 (Riyan, 2026-09-11: "go with A"). `company handoff` succeeded, wrote
# a file, emitted HANDOFF_WRITTEN — and no worker packet ever read it, so a
# PM's rescoping brief for a relaunched task silently went nowhere. Caught on
# resolve-os: three relaunches (TASK-254/255/257) exited 0 with byte-identical
# diffs to their first attempt, because the "fix" existed only in a handoff
# file the second worker never opened.
#
# Filename contract is cli.py's cmd_handoff: `{task}-{from}-to-{to}.md`. `to`
# is whatever the PM passed as `--to` — by convention either a role (`pm`) or
# an exact actor name (`backend-engineer-231`). This looks for a handoff
# addressed to the actor about to be launched, OR to its bare role (a PM
# writing a handoff before an actor name is assigned yet still wants it
# found). Newest file wins if more than one matches — a handoff is meant to
# be read once, by the very next worker on this task, not accumulated.
def find_handoff(root: Path, task_id: str, actor: str, role: str) -> Path | None:
    handoffs_dir = root / "handoffs"
    if not handoffs_dir.is_dir():
        return None
    candidates = []
    for target in {actor, role}:
        candidates.extend(handoffs_dir.glob(f"{task_id}-*-to-{target}.md"))
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)

# RAISED 2000 -> 3500 on 5 Sep 2026 by Riyan's explicit decision, after the
# budget blocked TWO finished Wave 7 tasks from being gated at all:
# TASK-MERCHANT-RULE-BUILD rendered ~3002 tokens and TASK-IAM-VOCABULARY-DESIGN
# ~2818, both with one-line briefs. Neither was blocked by a fat brief — the
# packet embeds the task's DIFF and its accumulated gates_failed history, so a
# long design document and a task with ten rounds of recorded findings both
# exceed the cap no matter how tersely the PM writes.
#
# Riyan was offered three options (ship the three already-gated tasks; split
# the two blocked ones; raise the budget) and chose to raise it.
#
# HONEST COST, recorded so this is not mistaken for drift: 2000 was doing real
# work. It flagged TASK-MERCHANT-RULE-BUILD as oversized hours before nine gate
# rounds proved it, and the PM worked around it once instead of splitting —
# which a fable root-cause analysis later identified as a genuine contributing
# factor. Raising the ceiling removes that early warning for every task, not
# just these two. If a task approaches 3500, treat it as the same signal 2000
# used to give and split it rather than raising this again.
# RESTORED to 3500 on 10 Sep 2026. It was raised to 4000 on 8 Sep as
# an explicit loan — Riyan: "raise it but once done bring it back again" — to
# unblock sep08d/sep08e. Those groups are gated and gone, so the loan is repaid.
# The measurements below are kept because they explain what the ceiling is FOR;
# they are the argument for a future exception, not for leaving it raised.
#
# WHY, with measurements rather than assertion. Riyan first chose to SPLIT the
# oversized tasks rather than raise this, which was the right instinct. The
# split was done and measured:
#   9-file task, full brief ......... 3787
#   6-file half, full brief ......... 3853
#   6-file half, TWELVE-WORD brief .. 3644
# Stripping the brief to nothing saved ~200 tokens; the embedded diff alone is
# ~3400. So a half-sized task with an empty brief STILL does not fit. Splitting
# further would work at ~3 files, but that turns five near-identical mechanical
# edits ("stop building IN-lists, page instead") into three separate reviews —
# and a reviewer wants them together precisely to confirm the pattern was
# applied consistently.
#
# That is the distinction this budget could not previously express: it catches
# a task doing too many DIFFERENT things, but a mechanical sweep across N files
# is one thing done N times. 3500 admits that case and still refuses genuinely
# fat ones.
#
# RAISED 3500 -> 3800 on 23 Sep 2026, another explicit loan — Riyan: "raise
# and bring it back later" — to unblock CI-ROLE-ATTRIBUTION's gate packet
# (~3733 tokens: a small, tightly-scoped diff routing one already-identified
# identity-ambiguity case to the review queue, but with 3 accumulated review
# rounds' worth of gates_failed history baked in). REPAID 24 Sep 2026:
# CI-ROLE-ATTRIBUTION merged (PR #321, commit 02a0883), loan restored to 3500.
#
# RAISED 3500 -> 3800 -> 5100 on 28 Sep 2026, same loan terms — Riyan
# (ESC-033, resolve-os): "raise and once done bring it back". resolve-os's
# TASK-255 measured ~4929-4956 tokens even with a near-empty --why (the
# packet's diff + accumulated gates_failed history dominates, not the
# brief), and TASK-259 ~3997-4036. REPAID 28 Sep 2026: both tasks passed
# review+qa+security and were merged via `company integrate`
# (TASK-255 -> 5a5236c, TASK-259 -> 1d4d41e, both into the `integration`
# branch), so the loan's purpose is done. Restored to 3500.
#
# RAISED again to 5100 later the same day (28 Sep 2026), same loan terms —
# Riyan, direct and explicit: "raise for 243 and then bring it back again
# once done" — for resolve-os's TASK-243 (~5029-5099 tokens, same shape:
# several accumulated review rounds since 7-9 Sept, not fresh scoping).
# REPAID 28 Sep 2026: TASK-243 passed review+qa+security (security re-run
# fresh against the actual credential-safety fix, not the stale pre-fix
# pass) and merged via `company integrate` (commit 89ca9e2, into the
# `integration` branch). Restored to 3500.
TOKEN_BUDGET = 3500
CHARS_PER_TOKEN = 4  # rough, deliberately conservative

# Matched lessons carried into a worker packet: the top few by
# staffing.find_matching_lessons' own overlap score, each side clipped. Worst
# case ~3 x 2 x 200 chars ≈ 300 tokens of the budget above — enough to warn,
# never enough to crowd out the brief itself.
LESSONS_IN_PACKET = 3
LESSON_CHARS = 200

# A GROUP packet is not a task packet. TOKEN_BUDGET caps one task's brief,
# and 2000 is the right discipline there: if a single task cannot be
# described in 2k tokens it is too big or was scoped lazily. A group packet
# describes N tasks reviewed as one unit, so a fixed cap punishes exactly the
# batching the group gate exists to enable — measured 2026-09-02, a 5-task
# group with real acceptance criteria renders ~2528 tokens and was refused,
# making "one gate for all tasks" structurally impossible past ~3 tasks.
# The packet's fixed scaffolding (instructions, verdict lines, verify, diff
# stat) is roughly constant; only the per-task criteria block scales. So the
# budget scales the same way. This bounds the packet - it does not uncap it.
GROUP_TOKEN_BUDGET_BASE = 1200
# 700 -> 1100 for the same reason and by the same decision: a 2-task group
# rendered ~3226 tokens against a 2600 cap, which made Riyan's standing "gate
# everything as one group" instruction impossible for tasks carrying real
# diffs. Scales with task count as before; this bounds the packet, it does not
# uncap it.
# 1100 -> 1900 (27 Nov, terminal-app Phase A): eight tasks with 7-11 real
# acceptance criteria each render ~1700 tokens per task (13886 for the group
# against a 10000 cap), so one end gate - Riyan's instruction - was refused
# outright and halving the group did not fit either. Same decision as above:
# the bound moves with what real criteria cost; it is not removed.
GROUP_TOKEN_PER_TASK = 1900


def group_token_budget(n_tasks: int) -> int:
    return GROUP_TOKEN_BUDGET_BASE + GROUP_TOKEN_PER_TASK * max(1, n_tasks)


class PacketTooLarge(ValueError):
    pass


def _bullets(items, empty="(none)") -> str:
    items = list(items or [])
    if not items:
        return f"  {empty}"
    return "\n".join(f"  - {i}" for i in items)


def _lessons_section(lessons: list[dict] | None) -> str:
    """Lessons matched to this task, already ranked by the caller — bounded,
    so a long lesson log can't crowd the brief out of TOKEN_BUDGET. A lesson
    with no source_ref gets no bracket: an absent citation stays absent."""
    if not lessons:
        return ""
    lines = []
    for lesson in lessons[:LESSONS_IN_PACKET]:
        line = f"  - {_clip(lesson.get('pattern'))} → {_clip(lesson.get('fix'))}"
        ref = lesson.get("source_ref")
        if ref:
            line += f" [source: {ref.get('type')} {ref.get('ref')}]"
        lines.append(line)
    return "\nLESSONS THAT APPLY TO THIS TASK (recorded before — don't repeat them)\n" \
        + "\n".join(lines) + "\n"


def _clip(text, limit: int = LESSON_CHARS) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


# RF-14 / ESC-022(1): a relaunch after a failed gate used to carry only what the
# PM remembered to put in --why. The findings are already in the fold, so the
# packet states them itself — bounded, so a long failure history can't crowd the
# brief out of TOKEN_BUDGET.
FINDING_CHARS = 300
FINDINGS_SECTION_CHARS = 1500


def _gate_findings_section(gate_findings: list[dict] | None) -> str:
    lines = []
    for failed in gate_findings or []:
        findings = failed.get("findings") or ["(the gate recorded no findings)"]
        if isinstance(findings, str):
            findings = [findings]
        for finding in findings:
            text = finding if isinstance(finding, str) else json.dumps(finding, sort_keys=True)
            lines.append(f"  - [{failed.get('gate')} by {failed.get('actor')}] "
                         f"{_clip(text, FINDING_CHARS)}")
    if not lines:
        return ""
    kept, used = [], 0
    for line in lines:
        if used + len(line) + 1 > FINDINGS_SECTION_CHARS:
            break
        kept.append(line)
        used += len(line) + 1
    if len(kept) < len(lines):
        kept.append(f"  ... {len(lines) - len(kept)} more")
    return "\nFINDINGS FROM THE FAILED GATE (fix these first)\n" + "\n".join(kept) + "\n"


def render(task: dict, *, why: str, contracts: list[dict] | None = None,
           architecture: list[str] | None = None, decisions: list[str] | None = None,
           handoff_target: str = "pm", max_turns: int = 60,
           timeout_s: int = 1800, enforce_budget: bool = True,
           verify: str | None = None, baseline: dict | None = None,
           diff_summary: str | None = None, handoff_text: str | None = None,
           lessons: list[dict] | None = None,
           gate_findings: list[dict] | None = None) -> str:
    contracts = contracts or []
    verify = verify or task.get("test_command")
    if not verify:
        raise ValueError(
            f"no verify command for {task['id']}. The Evidence Rule needs a command "
            f"that produces a real exit code — run `company detect --write` or set "
            f"`verify:` in .company/config/project.yaml."
        )

    # On a brownfield repo the suite may already be red. Say so plainly, or the
    # worker will waste its budget chasing failures it did not cause.
    if baseline and not baseline.get("green"):
        base_note = (
            f"  ⚠ This repo was ALREADY RED before your task: exit "
            f"{baseline.get('exit_code')}"
            + (f", {baseline['failures']} failures" if baseline.get("failures") is not None else "")
            + ".\n"
            "  Do NOT try to fix pre-existing failures — they are out of scope and\n"
            "  will burn your budget. You must simply not add any. Report the real\n"
            "  exit code and failure count either way."
        )
    else:
        base_note = "  The repo is green at baseline. Any failure you report is yours to fix."

    contract_text = "  (none — nothing downstream depends on your interface)"
    if contracts:
        contract_text = "\n".join(
            f"  - {c.get('name')}: {c.get('summary')}" for c in contracts)

    # CFO audit, 2026-08-24: a gate role (review/qa/security) is launched
    # against this same task after implementation, and previously received
    # this identical packet with no record of what actually changed — it had
    # to rediscover the diff itself via Bash (git log/diff, then read whole
    # files) before it could review anything, every single time. Riyan,
    # 2026-08-24: the fix isn't complete until a gate is actually HANDED the
    # change, not just told where to go look for it — so this carries the
    # real patch content (bounded — see cli.py's cap), not just a file list.
    # A gate still has full Read/Grep/Bash if it genuinely needs more
    # surrounding context; this just means it no longer has to start blind.
    diff_section = ""
    if diff_summary:
        diff_section = f"\nCHANGES SO FAR (what to review — full patch unless noted otherwise)\n{diff_summary}\n"

    # ESC-026 / A: the actual content, not just a pointer telling you a file
    # exists — same reasoning diff_section above already gives for gates. A
    # worker has Read and could open the file itself, but "it's in
    # .company/handoffs/ if you want it" is exactly the kind of optional
    # context a Tier-2 worker with a narrow objective has no reason to go
    # looking for, which is how this went unread the first time.
    handoff_section = ""
    if handoff_text:
        handoff_section = (
            "\nHANDOFF FROM THE PM (read this — it is why you were relaunched)\n"
            f"{handoff_text}\n"
        )

    packet = f"""TASK {task['id']} — {task.get('title', 'untitled')}
TIER {task.get('tier', 2)}

OBJECTIVE
  {task.get('title', '')}

WHY IT MATTERS
  {why}

OWNERSHIP (enforced by a PreToolUse hook — writes outside this are blocked)
  owned:
{_bullets(task.get('owned_globs'))}
  forbidden:
{_bullets(task.get('forbidden_globs'))}

BRANCH    {task.get('branch')}
WORKTREE  you are already in it; this is your entire working copy

DEPENDENCIES
{_bullets(task.get('depends_on'), empty='(none)')}

CONTRACTS PUBLISHED BY YOUR DEPENDENCIES (build against these, not guesses)
{contract_text}
{diff_section}{handoff_section}{_gate_findings_section(gate_findings)}{_lessons_section(lessons)}
RELEVANT ARCHITECTURE (pointers, read them if you need them)
{_bullets(architecture, empty='(nothing beyond the files in your owned globs)')}

RELEVANT DECISIONS
{_bullets(decisions, empty='(none)')}

ACCEPTANCE CRITERIA
{_bullets(task.get('acceptance_criteria'))}

REQUIRED VERIFICATION
  Run: {verify}
{base_note}
  Report the REAL exit code via a TEST_RUN event, including when it fails, and
  include a failure count when the runner prints one:
    --data '{{"cmd":"...","exit_code":N,"failures":N}}'

BUDGET
  max turns: {max_turns}   wall clock: {timeout_s}s

HOW TO REPORT
  company event {task['id']} TEST_RUN --data '{{"cmd":"...","exit_code":N}}' --evidence <log-path>
  company event {task['id']} IMPLEMENTATION_READY --evidence <commit-sha>
  company event {task['id']} CONTRACT_PUBLISHED --data '{{"name":"...","summary":"..."}}' --evidence <path>
  company handoff {task['id']} --from {task.get('department', 'engineering')} --to {handoff_target} --stdin

  Commit your work before emitting IMPLEMENTATION_READY — the SHA is the evidence.
  A task cannot reach DONE without a diff, a green test run, and a review by
  someone other than you. Do not attempt to certify your own work.
"""
    if enforce_budget:
        estimate = len(packet) // CHARS_PER_TOKEN
        if estimate > TOKEN_BUDGET:
            raise PacketTooLarge(
                f"packet for {task['id']} is ~{estimate} tokens, over the "
                f"{TOKEN_BUDGET} budget. The task is too big or the scoping is "
                f"lazy — split it rather than raising the budget."
            )
    return packet


def estimate_tokens(packet: str) -> int:
    return len(packet) // CHARS_PER_TOKEN


def render_group(tasks: list[dict], *, group_id: str, why: str,
                 diff_summary: str | None, verify: str, baseline: dict | None = None,
                 max_turns: int = 60, timeout_s: int = 1800,
                 enforce_budget: bool = True,
                 decisions: dict[str, list[str]] | None = None) -> str:
    """Grouped gate packet (efficiency addendum, 2026-08-24): several tasks
    that touch the same core get ONE gate launch instead of one each — this
    is that launch's packet. It does not change what a gate must verify or
    the Evidence Rule's per-task bookkeeping: the worker is instructed to
    give a verdict for EVERY task listed below, individually, in its
    structured output's `task_verdicts`, which the launcher records. `cli.py`'s `cmd_gate_group` then checks each task
    actually got one — a task that doesn't is unreviewed, exactly like a
    solo gate that exits with no verdict, never silently passed through
    because a sibling in the group was reviewed.
    """
    if baseline and not baseline.get("green"):
        base_note = (
            f"  ⚠ This repo was ALREADY RED before this group's work: exit "
            f"{baseline.get('exit_code')}"
            + (f", {baseline['failures']} failures" if baseline.get("failures") is not None else "")
            + ".\n  Pre-existing failures are out of scope — do not fail the group over them."
        )
    else:
        base_note = "  The repo is green at baseline. Any new failure is this group's to explain."

    task_lines = []
    for t in tasks:
        task_lines.append(
            f"  {t['id']} — {t.get('title', 'untitled')}\n"
            f"    owned: {', '.join(t.get('owned_globs') or []) or '(none declared)'}\n"
            f"    acceptance criteria:\n"
            + "\n".join(f"      - {c}" for c in (t.get('acceptance_criteria') or ['(none declared)']))
            + (f"\n    RELEVANT DECISIONS\n"
               + "\n".join(f"      - {d}" for d in decisions[t['id']])
               if (decisions or {}).get(t['id']) else "")
        )
    tasks_text = "\n".join(task_lines)
    # The Evidence Rule, stated where the verdict shape is: a verdict with
    # nothing cited is recorded as no verdict at all.
    verdict_lines = "\n".join(
        f'    {{"task": "{t["id"]}", "verdict": "pass"|"fail", "findings": [...], "criteria_met": [...]}}'
        for t in tasks)
    evidence_rule = (
        "  Evidence rule: review and security findings cite path:line. A qa\n"
        "  verdict also lists criteria_met and a command with its exit code.\n"
        "  The evidence goes INSIDE each task's entry: in a group, top-level\n"
        "  findings and criteria_met are not read. An uncited pass is recorded\n"
        "  as no verdict.\n")

    diff_section = ""
    if diff_summary:
        diff_section = f"\nCOMBINED CHANGES (what to review — full patch unless noted otherwise)\n{diff_summary}\n"

    packet = f"""GATE GROUP {group_id} — {len(tasks)} tasks reviewed together, one pass
These tasks touch the same core and are being reviewed as one unit instead of
{len(tasks)} separate passes. Review them together — the combined diff below
is the real unit of change; do not review each task's slice in isolation.

TASKS IN THIS GROUP
{tasks_text}

WHY IT MATTERS
  {why}
{diff_section}
REQUIRED VERIFICATION
  Run: {verify}
{base_note}

BUDGET
  max turns: {max_turns}   wall clock: {timeout_s}s

HOW TO REPORT
  You MUST give a verdict for EVERY task above, individually, in your
  structured output's `task_verdicts` (the launcher records and signs it;
  `company event` cannot pass a task). A task with no entry is treated as
  unreviewed, the same as a solo gate exiting silently:
{verdict_lines}
{evidence_rule}
  Do not certify a task you did not actually examine. If the group's diff
  reveals that one task is fine and another is not, FAIL that one task and
  PASS the rest — a group review is still an independent judgment per task,
  not a single verdict rubber-stamped across all of them.
"""
    if enforce_budget:
        estimate = len(packet) // CHARS_PER_TOKEN
        budget = group_token_budget(len(tasks))
        if estimate > budget:
            raise PacketTooLarge(
                f"group packet for {group_id} is ~{estimate} tokens, over the "
                f"{budget} budget for {len(tasks)} tasks. Split the group, or "
                f"drop the embedded patch (a large combined diff pushes this "
                f"over on its own)."
            )
    return packet
