# refactor-v3: build plan

*22 Nov 2026. Planner: Opus. Builders: Sonnet Tier-2 workers. One gate round (Sonnet) over the whole group. Failed tasks get an Opus re-review.*
*Spec: [`spec.json`](spec.json). `company plan --spec docs/refactor/spec.json` accepted it: `ok: true`, no overlap, no taken ids, 0 events written. The plan file is `.company/projects/company-os.json`; its previous plan (INSTALL-1, PLATFORM-2, OPENCODE-GUARD-3) was fully staffed.*

## Goal

This build does two things:
1. Finishes Wave 1 of `docs/REDESIGN-PLAN.md`.
2. Ships a concrete first increment of every Wave 2–5 item that fits a Sonnet worker.

The invariants don't change:
- events are truth
- no self-certification
- evidence before DONE
- add-only risk gates
- enforced ownership

Every task is self-contained in its packet. The largest packet is about 1,200 tokens, against a budget of 3,500. The group packet is about 12,100 tokens, against a budget of 25,400.

## Mapping

| Plan item / ESC | Task | Notes |
|---|---|---|
| A-14 (`.company` resolves to the main checkout), cli refactor | RF-01 | Adds `cliutil.py` and the `verbs/` plug-in package (new verbs need no `cli.py` edit). Adds 5 new event names. |
| A-20 (0da9bf9) | RF-02 | Still applies, except `worktrees.py` conflicts with the ESC-014 trusted-git changes. Verified with `git apply --check --cached` per file. |
| A-6 | RF-03 | Also sets `project.yaml` `default_branch` to `main` (it was `pen-test-native-va`). |
| A-12 | RF-04 | |
| A-11 (and the T-050 index going stale) | RF-05 | |
| ESC-019 | RF-06 | |
| A-17, D-11(a), F-1/F-3/F-7 freeze notes, F-4 (T-077 unwired) | RF-07 | |
| A-8 | RF-08 | |
| ESC-018 (the root fix for A-5) | RF-09 | |
| ESC-022 (3) | RF-10, plus packet text in RF-14 | |
| R6 (first increment, D-9) | RF-11 | |
| ESC-020, R7 (TASK_AMENDED, `origin`) | RF-12 | |
| A-10, ESC-022 (4), R4 (stop-the-line) | RF-13 | |
| ESC-022 (1), R7 (intent in packets) | RF-14 | |
| ESC-022 (2), R7 (acceptance criteria required), R10/D-12 (keyword-only advisory) | RF-15 | |
| R2 | RF-16 | |
| F-2 (D-7), R9 (prompt trim, first cut) | RF-17 | |
| R9 (orchestrator lock) | RF-18 | |
| R1 | RF-19 | |
| R5 (first increment), A-9 | RF-20 | |
| R8 (first increment, D-10) | RF-21 | |
| F-5 (D-6, first increment) | RF-22 | |

## DAG

Two serial spines are forced by file ownership. The other tasks run in parallel.

```
cli spine:    RF-01 ─ RF-02 ─ RF-13 ─ RF-14 ─ RF-15 ─ RF-16 ─ RF-17 ─ RF-18   (critical path: 8)
worker spine:         RF-02 ─ RF-08 ─ RF-09 ─ RF-10 ─ RF-11
side:         RF-01 ─ RF-12 ─┘(→RF-14)     RF-08 ─ RF-19 ─ RF-20
              RF-01 ─ RF-21                RF-07 ─ RF-22
roots:        RF-01, RF-03, RF-04, RF-05, RF-06, RF-07
```

- **Levels:**
  - L1: 01, 03–07
  - L2: 02, 12, 21, 22
  - L3: 08, 13
  - L4: 09, 14, 19
  - L5: 10, 15, 20
  - L6: 11, 16
  - L7: 17
  - L8: 18
- **Width:** the widest antichain is 10 (for example 03, 04, 05, 06, 11, 12, 18, 20, 21, 22). `budgets.yaml` caps concurrency at 4 workers, so the PM launches in level order and fills the 4 slots.
- **Overlap:** tasks with no dependency path between them have disjoint `owned_globs`. I checked this pairwise with `staffing._glob_intersections` across all 231 pairs.

## How a dependent task builds on its dependency

`company staff` cuts every worktree from `main` at staff time. A dependent therefore does not see its dependency's code by default. Every dependent's first acceptance criterion is `git merge --no-edit task/rf-NN`. Branches are fixed in the spec as `task/rf-NN`.

This has three consequences:
- **CONTRACT_PUBLISHED unblocks dependents.** Every task with dependents emits CONTRACT_PUBLISHED after IMPLEMENTATION_READY. `company run` refuses a dependent until its dependency is DONE or has published a contract, and nothing reaches DONE before the single end gate.
- **The group merge is linear.** Each branch contains its predecessors, and spec order (= creation order = group merge order) is topological.
- **Integrate in spec order (RF-01 → RF-22).** Integrate's ownership check diffs `integration...branch`. A dependent integrated before its dependency carries the dependency's files and is refused (`diff outside owned globs`). That failure is safe, but it means you must integrate in order.

## Tasks: intent and risks

- **RF-01 (CLI foundation, A-14).**
  - *Intent:* move the root/emit/die helpers into `cliutil.py` and add a `verbs/` auto-registration package, so later verbs are new files rather than `cli.py` edits. Resolve `.company` to the main checkout when run from a linked worktree, with pure file reads and a verified back-pointer. Add the event names TASK_AMENDED, LESSON_RETIRED, FACT_RECORDED, TICK_RAN and OUTBOX_REJECTED in one place, so that no two tasks edit `EVENTS`.
  - *Risk:* a behaviour change in root resolution. A `.git` file that has been tampered with must make the command die, not be followed.
- **RF-02 (A-20).**
  - *Intent:* cherry-pick 0da9bf9 and resolve `worktrees.py` onto the ESC-014 helpers.
  - *Risk:* the resolution re-introduces `git -C <worktree>`. A test pins this.
- **RF-03 (A-6).**
  - *Intent:* widen governance-mechanism to company-os's own paths, with both config copies kept identical.
  - *Risk:* this table is the plugin default for client repos. A bare `config/**` or `agents/**` would force security gates on ordinary client app code, so the paths are explicit file names plus `agents/*.md` and `tools/company/**`.
- **RF-04 (A-12).**
  - *Intent:* match the commit-secret rule per segment, with the commit message stripped.
  - *Risk:* a quoted pathspec (`git add ".env"`) must still be denied. `_PerSegment` strips quotes, which is why the AC asks for a rule of its own.
- **RF-05 (A-11).**
  - *Intent:* argparse for the index builder, plus `--check` and `--first-party-only`, then refresh the index (`ae-builder`).
  - *Risk:* the worktree has no `external/` clones. A full rebuild there would drop every external unit, so the AC requires `--first-party-only`.
- **RF-06 (ESC-019).**
  - *Intent:* run the integrate and baseline suites under Seatbelt: deny reads of secrets, `~/.ssh` and similar, and deny writes to `.git` and `.company`.
  - *Risks:*
    - Nested `sandbox-exec` fails inside a worker or gate sandbox. That is the `'outer'` mode, so tests of the real Seatbelt path are skipped there. Only the PM's own `company integrate` and `company baseline` exercise it (see post-merge).
    - Linux CI has no Seatbelt. The opt-out env var is set in `.github/workflows/tests.yml`.
- **RF-07 (docs and freezes).**
  - *Intent:* correct the false claims listed in tracker §4. Remove the claim that advisors "run unprompted" (D-11(a)). Write the freeze notes for D-5, F-3 and F-7, and mark T-077 `wired: false`.
  - *Risk:* deleting phrases that `tests/test_agents.py` asserts.
- **RF-08 (A-8).**
  - *Intent:* the SessionEnd hook stays silent while the launcher pid is alive, and `costs.dedupe_worker_exits` removes historical doubles.
  - *Risk:* a pid that has been reused. That only causes a missed fallback exit, never a duplicate.
- **RF-09 (ESC-018).**
  - *Intent:* `events` leaves `SANDBOX_WRITABLE`. Worker-process `EventLog.append` (CLI and hooks alike) spools to a per-launch outbox directory. The launcher ingests it against an allowlist, the launched actor and the launched task ids, before `record_verdicts` and WORKER_EXITED.
  - *Risks:* this is the largest change. Fake-harness launch tests must still see events, and the advisor and read-only launch path must ingest too. The prev_mac chain from ESC-018 is no longer needed once the log is out of reach.
- **RF-10 (ESC-022 (3)).**
  - *Intent:* an uncited PASS becomes GATE_NO_VERDICT, never FAILED, so the commit isn't locked. The rule is per role:
    - review and security: a `path:line` citation
    - qa: `criteria_met` plus a `path:line` or a command with its exit code
  - *Risk:* existing test fixtures pass verdicts with no evidence. Those 7 test files are in the task's globs.
- **RF-11 (R6/D-9).**
  - *Intent:* `config/authority.yaml` becomes the one table. Workers get `permissions.deny` for ask-tier actions such as `git push` and deploy. `company authority settings` prints the PM's `ask` block.
  - *Risk:* a project file must only be able to add entries, never remove them.
- **RF-12 (ESC-020/R7).**
  - *Intent:* `company amend` writes a PM-signed TASK_AMENDED (owned and forbidden globs, criteria, depends_on, gate_group, origin). Status and gate evidence are untouched.
  - *Risk:* amending a glob doesn't void gates. That is deliberate (ownership is checked mechanically at integrate), but the gate sees the amendment only from the next packet on.
- **RF-13 (A-10, ESC-022 (4), R4).**
  - *Intent:* three refusals before any spend:
    - a per-task gate launch without a group or an explicit `--why`
    - a gate launch on a branch tip that differs from its IMPLEMENTATION_READY commit
    - a third launch after two environment failures, which also raises one escalation
  - *Risk:* environment-failure classification is regex-based. False positives cost one `--env-fixed`.
- **RF-14 (ESC-022 (1), R7).**
  - *Intent:* a relaunch packet carries the failed gate's findings (bounded). Packets carry the `origin` escalation's title and resolution. The group-packet verdict example states the RF-10 evidence rule.
  - *Risk:* packet budget. The section is capped at 1,500 characters.
- **RF-15 (ESC-022 (2), R7, R10).**
  - *Intent:* plan refuses to overwrite an unstaffed plan without `--replace-plan`, and refuses tier-2 tasks with no acceptance criteria without `--allow-no-criteria`. The plan also reports keyword-only gates, and the gates themselves are unchanged (D-12).
  - *Risk:* existing CLI test specs lack criteria. `test_staffing.py` and `test_goals.py` are owned by this task.
- **RF-16 (R2).**
  - *Intent:* recording a lesson requires a disposition (`enforced:<sha>` or `prose-debt`). A repeated prose-debt lesson suggests a code task and never escalates. `--retire` writes LESSON_RETIRED.
  - *Risk:* `test_lessons.py` fixtures, which are owned by this task.
- **RF-17 (F-2/D-7, R9).**
  - *Intent:* delete the board (BOARD_NOTE stays in EVENTS so old logs replay). Cut `company-pm.md` from about 6,700 words to at most 4,500 by removing only prose that code now enforces.
  - *Risk:* Sonnet cutting a rule that is still prose-only. The reviewer must diff the deleted rules against the code that enforces them.
- **RF-18 (R9 lock).**
  - *Intent:* an orchestrator lock in `.company/state/orchestrator.json`, checked by staff, run, gate-group, integrate and waive. It is skipped for workers and for callers with no identity. Detached children inherit the session id.
  - *Risk:* a stale lock left by a crashed PM. It becomes stale after `STALE_AFTER_S`, and `--take-over` exists.
- **RF-19 (R1).**
  - *Intent:* `company metrics` reuses `tools/lead_time.py`, counts launches from WORKER_STARTED, and computes cost per merge over deduped exits.
  - *Risk:* none beyond correctness. It is read-only.
- **RF-20 (R5, A-9).**
  - *Intent:* `company tick` per discovered repo: backup, safe cleanup, report routines that are due (never fires them), report launches that never started, and report the CFO trigger (D-11). It never launches a worker or spends. `--install-launchd` writes the plist and prints the `launchctl` line.
  - *Risk:* tests must never touch the real `~` or `launchctl`.
- **RF-21 (R8, D-10).**
  - *Intent:* `company fact` with three scopes, source and verify date. A project fact overrides global only explicitly and with a date that is as recent or newer.
  - *Risk:* scope creep into Claude memory files. The AC keeps it to its own store.
- **RF-22 (F-5/D-6).**
  - *Intent:* move `finance-analyst` and `legal-analyst` (0 task events) into `plugins/business/`. This proves the extraction pattern before pen_test and video move.
  - *Risk:* the live `~/.claude/agents` symlinks dangle after merge (see post-merge).

## Decision-dependent tasks (confirm with Riyan before staffing)

| Task | Depends on | Default taken |
|---|---|---|
| RF-07 | D-5 freeze, D-11(a), F-3/F-7 freezes | Freeze. Remove the "unprompted" claim. |
| RF-17 | D-7 | Delete the board. |
| RF-22 | D-6 | Extract (finance/legal first). |
| RF-20 | D-11(a); open question "may a driver launch paid workers?" | Report-only triggers. Tick never spends. |
| RF-15 (R10 part) | D-12 | Leave the bar. Advisory output only. |
| RF-12 | ESC-020 (open) | TASK_AMENDED, a new PM-signed event (not TASK_ASSIGNED carrying globs). Reconciles ESC-020 with R7. |
| RF-09 | ESC-018 (open) | The broker/outbox ("broader alternative"), not the prev_mac chain. |
| RF-10, RF-13, RF-14, RF-15 | ESC-022 option A | Per the brief, Riyan chose to fix. ESC-022 is still open in the log, so the PM should resolve it. |

ESC-023 (finish Wave 1) is answered by this build. Resolve it, along with ESC-018/019/020/022, when the build merges.

## Excluded, and why

- **A-16:** a paid smoke run. Riyan runs it.
- **A-22:** branch deletions. The PM does them, guarded.
- **A-17 parts that aren't tracked code:**
  - MASTER-TRACKER rows T-054, T-084 and T-055 are in an untracked doc, so the PM edits them directly.
  - The ESC-012 and ESC-009 resolution text needs PM-signed events.
  - `tasks/todo.md` is a live PM file and already modified in the working tree.
  - `harness.yaml`'s verified version waits for A-16.
- **F-4:** already true. `install.sh` clones nothing, and the catalog loads lazily via `capability.py`. Only the T-077 note remains (RF-07).
- **F-5 beyond finance/legal** (pen_test, video, media skills): each one repoints live symlinks, capability-index and router paths, and the pen_test authorization tests. Do it after RF-22 proves the pattern.
- **F-6:** deferred on evidence. There have been 0 test-polluted lessons since 27 Oct. All 278 `project: p` lessons are older, and the last 5 lessons are all company-pm. Quarantine still has to fold those 278 lessons, so deleting it would bring them back.
- **F-8** waits for RF-18 and RF-20 to be live. **F-9** needs no action. **F-1, F-3 and F-7** need no code (RF-07 documents them).
- **R3** (evidence for every claim): the review says do it only with a real validator, and there is no design yet. RF-10 covers the gate half.
- **Deferred remainder of the other R items:**

| Item | Deferred part | Why |
|---|---|---|
| R1 | Corrections per session | Not in the log. |
| R2 | File company-os lessons once in company-os | |
| R4 | Worktree hydration, sizing tasks against time caps | |
| R5 | Paid launches by the driver | Open decision. |
| R6 | Agent-tool model policy and sandbox, per-worktree DB isolation | |
| R8 | Resolving contradictions in Claude memory files | Those live outside the repo. |
| R9 | PM prompt under 1,500 words | Needs RF-19's PM cost baseline first. |
| R10 | Plan-time capability routing judged by ROUTE_OUTCOME | |

## Gate plan

These are the gates the risk table forced on each task at plan time:

| Trigger | Tasks | Forced gates |
|---|---|---|
| governance-mechanism | 01–04, 08–18 | review, security |
| secrets | 04 | review, security |
| infrastructure (`.github/workflows`) | 06 | review, security |
| authentication (keyword "session") | 08, 18 | review, qa, security |
| authorization (keyword "permission") | 10, 11 | review, qa, security |
| payments (keyword "checkout", a D-12 false positive) | 18 | review, qa, security |
| none (baseline review only) | 05, 07, 19, 20, 21, 22 | review |

Every task is planned with **review, qa and security**, added with a recorded `gate_reason`. The single end round is one launch per role over the whole group, and the union of the forced gates already includes all three.

**One round = 3 launches, after all 22 tasks are IMPLEMENTATION_READY:**
```
company gate-group refactor-v3 --role code-reviewer      --max-turns 80 --timeout 5400 --detach --why "refactor-v3 end gate"
company gate-group refactor-v3 --role qa-engineer        --max-turns 80 --timeout 5400 --detach --why "refactor-v3 end gate"
company gate-group refactor-v3 --role security-reviewer  --max-turns 80 --timeout 5400 --detach --why "refactor-v3 end gate"
```
The default gate budget is 15 turns, which is far too few for a combined diff of about 5,000 lines (the packet will carry only `--stat`), so pass `--max-turns` and `--timeout`. Each reviewer must return 22 `task_verdicts`.

**For each failed task:**
1. Relaunch its implementer, on Sonnet. Put the findings in `--why`, because RF-14 isn't live during the build.
2. Re-review that task solo on Opus: `company run RF-NN --role <gate> --model opus --why "re-review after <gate> fail"`.

**Integrate:** in spec order, then fast-forward `main` in a quiet window. `main` is live for every session (A-23).

## Known merge hazards

1. **Same-file chains.**
   - `cli.py`: 01→02→13→14→15→16→17→18
   - `worker.py`: 02→08→09→10→11
   - `packet.py`: 14
   - `eventlog.py`: 01→09
   - `company-pm.md`: 02→16→17

   These are safe only if each dependent really merges its predecessor's branch first. If a predecessor is reworked after a failed gate, its dependents carry the old version, so re-merge them before the re-review.
2. **Integrate order matters.** An out-of-order integrate is refused on ownership, which is safe but blocks.
3. **The build runs on today's `main` code.** None of the new refusals apply during the build: A-10, plan criteria, the outbox and the lock all take effect only after merge.
4. **Each worker commit runs the full suite** through the pre-commit hook (about 3 minutes). Merge commits do too.
5. **RF-06's real Seatbelt path is never exercised in a sandbox.** Before trusting it, the PM must run `company baseline` on company-os after merge. If some company-os test writes outside the allowed paths, that surfaces there.
6. **RF-22 dangles live symlinks** for `finance-analyst.md` and `legal-analyst.md` in `~/.claude/agents` until they are repointed.

## Post-merge (PM, not workers)

- Repoint the two agent symlinks (RF-22).
- Install the tick job: run `company tick --install-launchd`, then the printed `launchctl bootstrap` line.
- Back up finos and resolve-os now with `company tick --scan ~/dev` (A-9).
- Paste `company authority settings --audience pm` into `~/.claude/settings.json` (RF-11).
- Run `company baseline` (RF-06).
- Resolve ESC-018/019/020/022/023.
- Run A-16 and A-22.

*Note: while I was checking whether 0da9bf9 applies, the branch guard blocked my scratch `git worktree remove` attempt. That wrote one BRANCH_GUARD_BLOCKED event (seq 790) to company-os's log. Nothing else was written.*

## Addendum (22 Nov, PM): RF-23, RF-24 from eden's reports

RF-24 amendment, to be handed to its worker at launch (TASK_AMENDED doesn't exist until RF-12 lands):
the escaping-symlink refusal must EXEMPT the links company-os itself creates in a worktree
(worker.py: loaded skills/<id> -> main repo's external/, and the external/ link; worktrees.py
already knows "what ensure_worktree itself put there"). Refuse only an escaping link that is a
DIRECTORY (node_modules, .venv, venv, vendor, target, ...); an escaping FILE link (e.g. .env ->
main checkout's .env, common in finos) is reported as a warning in the output, not refused.
Seen 22 Nov: 7+ finos worktrees have node_modules -> /Users/User/dev/finos/.claude/worktrees/release-r4/node_modules.

RF-24 scope cut (22 Nov): the changed-files overlap check shipped early on main (eden deadlock); RF-24 now only adds the escaping-symlink refusal (with the exemptions above) and keeps the overlap tests green.
