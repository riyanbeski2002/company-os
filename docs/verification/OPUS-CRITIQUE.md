# Critique of FIRST-PRINCIPLES-REVIEW.md and REDESIGN-PLAN.md

*20 Nov 2026. Read-only. Spot-checks ran against `finos/.company/events/events.jsonl` (13,196 lines) and `.company/escalations/`. "Review" means FIRST-PRINCIPLES-REVIEW (FPR), "plan" means REDESIGN-PLAN (RP).*

## 1. Spot-checks of the five claims the plan depends on most

| # | Claim | Check | Verdict | Sev |
|---|---|---|---|---|
| C1 | F6: "for >99% of elapsed time nothing runs"; worker median 0.23 h (FPR:36) | Over 270 merged tasks: median lead time 12.1 h, median worker time 0.22 h, **median idle share 98.0%**. Only **35%** of tasks are >99% idle. 21% merge within 1 h. Quartiles of lead time: 2.0 / 12.1 / 48.7 h. | The worker median holds. **">99%" is wrong**: about 98% at the median, with a long tail. The conclusion survives, but the "1% vs 99%" framing that drives A1 is overstated. | MED |
| C2 | Nov spike: 26.1 launches and $18.1 per merge (FPR:64) | Launches are WORKER_STARTED (Aug 306/143 = 2.1, Nov 291/11 = 26.5). **Total estimated spend: Aug $347, Sep $878, Oct $55, Nov $202.** November spent *less* than September. All 11 November MERGED events go into `m5/phase1-integration`, and 109 tasks were created. | **A denominator artifact.** Per-month launches ÷ per-month merges counts work in flight as waste. Nothing shows November rework cost. The review's "main driver of November's spike" (N5, FPR:308) and the plan's R4 justification rest on it. Recompute per merged task, by creation cohort. | **HIGH** |
| C3 | T-032: double WORKER_EXITED inflates metrics; "R1 must count STARTED; re-check the review's launch numbers" (RP:11) | Exits per session: 1×189, 2×267, **3×840**, 38 with no session id. The plan's "2 exits, 267/319" undercounts. Only one exit per session carries `cost_usd_estimate` (0 sessions have cost on more than one), and the review already used STARTED. | The bug is real and worse than stated (mostly **3** per session). But **no headline number is inflated**, so A-8 is hygiene, not a Wave-1 blocker, and R1 doesn't need to depend on it. | MED |
| C4 | 560 BRANCH_GUARD_BLOCKED with empty reasons (FPR:157) | 560/560 have an empty `reason`. | Confirmed. | — |
| C5 | Escalations: 74 `human_action` → "Riyan is the environment" (FPR:224) | Kinds: decision 76, human_action 74, risk 34, approval 25, information 23. | Count confirmed. Decisions are the **largest** class, and FPR's own p90 of 170 h resolution means Riyan's latency is a strong candidate for the idle time. Neither doc tests it (see G1). | MED |
| C6 | T-161: a forged REVIEW_PASSED "shown as ✓ review"; "`status` lies" (RP:14) | batch-2.md:28 says status shows `○ T-FAKE … Next → implementation`, with "**low confidence** that it counts as a gate pass". | The plan **overstates its own evidence**, which is the same N1 failure it sets out to fix. | MED |

## 2. Reasoning errors (the documents do what they criticise)

- **HIGH: the plan inflates the system.** The review faults growth in mechanisms (A4, FPR:74-77). The plan then adds 17 A items, 5 FINISH items, 10 R items (8 of them M), 9 F items and 12 decisions. R3, R6 and R8 are each a new subsystem. The plan has no "delete N lines" target and no budget on the size of the system.
- **HIGH: R2 sends more work to Riyan.** "A repeated prose lesson auto-escalates" (RP:71) adds escalations, while the north-star metric is Riyan's touches per merge. It should file a task to the code owner, not escalate.
- **MED: R1's "corrections per session" uses an LLM classifier** (FPR:379, ±10%). That is a non-executable signal, against F3 ("only executable signals can be trusted"). Keep it as an offline review metric, not in `company status`.
- **MED: R3 is prose dressed as enforcement.** "Report lines cite evidence or are marked unverified" has no checker. Unless a validator rejects uncited claims in PM output, this is prompt text, the failure the review names first (FPR:257-296).
- **MED: the review's own numbers aren't reproducible.** "I computed them by hand" (FPR:115). No script is committed, so every number here, including C1 and C2, has to be re-derived. R1 should start by committing that script.
- **LOW: "~90% prose" (FPR:259)** comes from an LLM clustering pass, but the review states it as fact.

## 3. Gaps and misidentified root causes

| # | Gap | Evidence | Sev |
|---|---|---|---|
| G1 | **Idle time isn't attributed, yet the plan builds the driver to fix it.** If most of the wait is on Riyan (p90 170 h) or on dependencies (164 DEPENDENCY_WAITING), a driver doesn't move lead time. FPR:370-372 admits this, but RP puts R5 in Wave 4 without gating it on R1's split. | FPR:35, 370; DEPENDENCY_WAITING=164 | **HIGH** |
| G2 | **WIP and the integration-branch model aren't examined.** November: 109 tasks created, 11 merges, all into one integration branch. The likely November story is batch size and WIP (gate once per milestone), not environment failures. Neither doc proposes a WIP limit. | C2 | **HIGH** |
| G3 | **Data loss is ranked below hygiene.** "DB wiped 4× in 48 h… real user data lost" (FPR:307) is the most severe harm in either doc, yet per-worktree DB isolation and a never-override DB-destroy deny sit in R6, Wave 3. A-15, A-16 and A-17 (docs, reason strings) are in Wave 1. | FPR:307, RP:75, 101 | **HIGH** |
| G4 | **The PM's own cost is unmeasured** (FPR:205), yet R9 shrinks the prompt from 6,649 to under 1,500 words without a baseline. | FPR:205 | LOW |
| G5 | **Nothing defines success thresholds.** Wave exit checks say "falls vs baseline" with no target, so every wave passes trivially. | RP:103-104 | MED |

## 4. Plan quality

| Issue | Detail | Sev |
|---|---|---|
| **Unsafe: A-5 `denyWrite` on `events.jsonl`** | Worker-side hooks and the CLI append to the live log from inside the session. batch-2.md:2 shows the guard writing BRANCH_GUARD_BLOCKED from the session, and 560 guard plus 193 ownership events come from worker hooks. A blanket deny breaks those writes, or gets silently bypassed. It needs an append broker (or writer-identity checks inside the CLI) first. | **HIGH** |
| **Unsafe: A-3 rebuilding the live branch** | It rewrites the branch that *is* production (T-200: "any checkout changes production"), before A-23 creates a separate live worktree. Do A-23 first, or use `git revert`, not a rebuild. | **HIGH** |
| **Unsafe: A-2 deleting on origin** | This is irreversible and the branch holds HV contract data. D-2(a) is recommended before the retention question is answered. Default to (b) archive first, then delete. | MED |
| A-14 "refuse **or redirect**" | Silent redirect is the same implicit-location bug as N12. Refuse only. | LOW |
| **Contradicts Riyan's approval: D-4** | ESC-011 (Approved 'good to go', 2026-11-10) approved the free installer with opencode as the free tier. D-4 recommends freezing it and lists this only as an option, not as reversing an approval. The review never assesses the installer. Present it as "reverse ESC-011?", with the guard gap (T-090) as the stated reason, or fix the opencode guards. | **HIGH** |
| Coupling not decided | D-4 and D-5/F-1 share the opencode harness. Freezing vendor work decides D-4 by default. | MED |
| Missing decision | Whether R5's driver may *launch* paid workers unattended (spend authority) isn't settled before R5. D-9 says spend means "ask", which conflicts with a driver that launches. | **HIGH** |
| Over-scoped Wave 1 | 22 items in "≈1 week". Only A-1, A-4, A-5, A-6, A-7, A-9 and A-14 are safety. A-8, A-11, A-15, A-16 and A-17 are hygiene and belong in Wave 2. | MED |
| Ordering | R4 (stop-the-line) waits for R1, but its C2 justification is weak. The driver waits on R4, R6 and R8 although only R1 gates it. Move R5-lite (`tick` for backup and cleanup plus never-started detection) next to R1. | MED |
| D-12 | It's right to keep the over-triggering gate. It's consistent. | — |

## 5. The smallest version: five things

1. **Commit the metrics script and add R1 with the idle split** (Riyan / dependency / nobody), computed per merged task by cohort. *Why:* C1, C2 and G1 show the core diagnosis rests on uncomputed or mis-normalised numbers. Everything else is prioritised on them.
2. **Destructive-DB and outward-action denies in settings, with no project override, plus per-worktree DB names** (the narrow core of R6). *Why:* this is the only harm in the evidence that is irreversible and fell on real users (G3).
3. **pen_test authorization in code (A-1) and the `push --delete` block (A-4).** *Why:* one is an unenforced legal boundary, the other an unblocked irreversible action. Both are small.
4. **A-23 then A-21: a separate live worktree pinned to `main`, then merge and push.** *Why:* reproducibility, and it makes A-3/A-22 branch surgery safe.
5. **Gate per milestone enforced in the CLI (A-10) plus a WIP cap per milestone.** *Why:* this is the most-repeated lesson (~19 times), and G2's batch/WIP problem. It's a refusal, not prose.

Defer the rest until #1 shows where the lead time actually goes.
