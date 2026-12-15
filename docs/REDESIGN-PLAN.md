# Company OS: redesign plan

*19 Nov 2026. From `archive/verification/batch-1..4.md`, `MASTER-TRACKER.md` (T-IDs), `FIRST-PRINCIPLES-REVIEW.md` (P2-#n Part 2, N# Part 3, R# Part 4).*

---

## 1. Reconciliation

| ID | Source says | Evidence says |
|---|---|---|
| T-032 | Tracker: SHIPPED | FAULTY. The SessionEnd hook fires first, so most sessions log 2 WORKER_EXITED (finos 267/319). **Metrics counting exits are inflated**: R1 must count WORKER_STARTED; re-check the review's launch numbers on that basis. |
| T-023 | Tracker: SHIPPED | FAULTY. Prose only; no code refuses a per-task gate, hence ~19 repeat lessons. |
| T-069 | Tracker: SHIPPED | NOT-WIRED. Nothing runs `company backup`; finos and resolve-os have **no backup**. |
| T-008 / T-161 | Tracker: T-008 closes self-certification | DONE is refused, but a forged REVIEW_PASSED is appended and shown as "✓ review" in `status`, and a lone forged event creates a phantom task. Worse than P2-#2 says: `status` lies. |
| T-040 | Tracker: SHIPPED. Review P2-#22: "keep the rule" | FAULTY. **No authorization check exists in code** (only `agents/pen_test.md:25`). Review verdict becomes *Build*. 17 probes, not 13. |
| T-160 | Tracker: "ref deletion blocked" | FAULTY. `push --delete X` is allowed; only `:ref` is blocked. |
| T-009 | Tracker: SHIPPED. Review P2-#23: Keep | FAULTY. Only 5 files listed, so `integrate.py`, `routines.py` and `company-pm.md` get no security gate. "Keep" is wrong until fixed. |
| T-050 | Tracker: SHIPPED | FAULTY. Index stale since 6 Nov (`ae-builder` unfindable); `--help` rewrites a tracked file. |
| T-077 | Tracker: SHIPPED | NOT-WIRED. Registry entry only. |
| T-054 | Tracker: PLANNED (also §5) | MISREPORTED. `skills/capture-and-tailor/` exists, so SHIPPED. |
| T-055 | Tracker: "reference repos only" | 8 vendored image-generation skills exist; understated. |
| T-084 | Tracker: PARTIAL | Nothing built, so PLANNED. |
| T-057 | Review: keyword routing | Confirmed (low confidence): a CSS or docs change containing "auth" still forces security. |
| T-071/075/078/064 | Tracker: unused | Confirmed: ROUTINE 0, ROUTE_OUTCOME 0, BOARD_NOTE 0, GOAL_LINKED 1. |
| P2-#45–47 | Review: Agent-tool model leak | Corroborated: `staffing.yaml:21`'s PM model row "is not read by any code". |
| T-200 | Tracker: 14 agents symlinked | `video-editor.md` isn't linked, so it's unreachable outside company-os. |
| P2-#4 | Review: a refused launch prints `ok:true` | **Not verified** by any batch. Check file:line before fixing. |
| no ID | none | Guard false positive: the commit rule matches anywhere in the line, so `git commit …; echo > .env` is blocked. |

---

## 2. Action list

### FIX-NOW (broken, faulty or unsafe, with small, clear fixes)

| ID(s) | Action | Why (evidence) | Size | Depends on |
|---|---|---|---|---|
| A-1 · T-040, T-203 | Make pen_test authorization code: `_httpcore.py` (the shared engine) refuses any target not in `config/authorized-targets.yaml`; add a test | Prose-only gate (batch 2 finding 1); ESC-005 open since 19 Sep | S | — |
| A-2 · T-042, T-043 | Delete `pen-test-skill-hardening` locally and on origin (it holds the auth-gate removal and HV data) | Tracker §3 "never merge"; a merge would reverse A-1 | S | D-2 |
| A-3 · T-206, T-044 | Rebuild the live branch without 6dd0f00. Keep the VAPT authorization outside git | ESC-016 blocking; commit is unpushed, so no remote rewrite | S | D-1 |
| A-4 · T-160 | Block `push --delete`/`-d` in `policy.py`; add tests for both forms | Batch 2 finding 2 | S | — |
| A-5 · T-161, T-008, P2-#2 | Refuse gate-verdict appends from actors with no launch record (append time, not just DONE); `status` ignores tasks with no TASK_CREATED; sandbox `denyWrite` on `events.jsonl` for workers | Forged pass shown as ✓; phantom task | M | — |
| A-6 · T-009 | Widen `governance-mechanism` to `tools/company/**`, `hooks/**`, `agents/**`, `config/**` (both copies) | integrate.py gets review only | S | — |
| A-7 · T-204 | Route `gitutil.py:34,38,43` and `cli.py:314` git calls through the sandboxed path used by gate_services | ESC-014, unsandboxed `git -C` | M | — |
| A-8 · T-032 | Make WORKER_EXITED idempotent per session_id from both writers; dedupe in fold for historical logs | 2 exits per session in 3 repos | S | — |
| A-9 · T-069 | Interim: launchd job running `company backup` across onboarded repos daily; back up finos and resolve-os now | No backup of the two largest logs | S | — (moves to driver, R5) |
| A-10 · T-023 | CLI refuses a per-task gate launch unless the task is in a gate group or `--why` is given | ~19 repeat lessons; the November gate re-pay | S | — |
| A-11 · T-050 | argparse in `build_capability_index.py`; rebuild the index; add a test that fails when the index is stale | Index stale; `--help` writes | S | — |
| A-12 · guard FP | Match the commit-secret rule against the `git commit` command's own arguments, not the whole line | Batch 2 finding 4 | S | — |
| A-13 · P2-#4 | Verify, then make a refused launch return non-zero and emit an event | 13 lessons, 6 repos; unverified here | S | check file:line |
| A-14 · N12 | CLI resolves `.company/` to the main checkout's root (via `git rev-parse --git-common-dir`); refuse or redirect when run from a worktree | Forked `events.jsonl`, 3 lessons + 8 memories | S | — |
| A-15 · P2-#16 | BRANCH_GUARD_BLOCKED records the reason | 560 empty reasons, so value unknown | S | — |
| A-16 · T-088 | `company harnesses --smoke` against claude 2.1.328, then update the verified version | Drift confirmed | S | Riyan runs (paid) |
| A-17 · docs | Correct T-054→SHIPPED, T-084→PLANNED, T-055 note, ESC-012/ESC-009 resolutions, README/NORTH_STAR false claims (tracker §4) | Tracker §4, batch 2/3 | S | — |

### FINISH (built, but not merged or not wired)

| ID(s) | Action | Why (evidence) | Size | Depends on |
|---|---|---|---|---|
| A-20 · T-121 | Cherry-pick 0da9bf9 onto the live branch | Approved (ESC-012) but not live; `model_reason` absent | S | — |
| A-21 · T-120, T-123, T-044 | Merge the live branch to `main` and push (`main` is also 1 ahead: T-118) | 4 live commits aren't on main; can't reproduce from GitHub | S | A-3, A-20 |
| A-22 · tracker §3, T-122, T-208 | Delete `feat/gate-services`, `fix/self-hosted-plugin-root`, `pen-test-native-va`, `pen-test-skill-clean`, 5 `origin/pen-test-*`; prune `/tmp` worktrees | Superseded or equivalent | S | A-20, A-21 |
| A-23 · T-200 | The live system runs from a dedicated `live` worktree pinned to `main`; repoint the agent symlinks and hooks; add the missing `video-editor` link (or drop it under D-6) | Any `git checkout` changes production | M | A-21, D-8 |
| A-24 · T-111, T-120 | Commit INSTALL-1's staged work to its branch so it isn't lost; nothing more | 326 lines staged for 9 days | S | D-4 |

### REDESIGN (review Part 4)

| ID(s) | Action | Why (evidence) | Size | Depends on |
|---|---|---|---|---|
| R1 · P2-#43, T-158 | `company status` shows lead time + idle share (split by waiting on Riyan / dependency / nobody), launches and cost per merge, escalations and Riyan touches per merge, corrections per session | No outcome metric exists; Nov 26.1 launches/merge | S | A-8 |
| R2 · P2-#53, T-005, T-065 | `company lesson` requires a disposition (`enforced:<sha>` or `prose-debt`); a repeated prose lesson auto-escalates; company-os lessons are filed once in company-os; retire a lesson when its fix lands | ~90% of lessons are prose; 49 against the PM | S–M | R1 |
| R3 · N1, N2, N9 | Evidence for every claim: report lines cite an event, command + exit code, or file, or are marked unverified; commands for Riyan dry-run and labelled with the host; visual work shows a screenshot of the real render | About half of Riyan's corrections | M | R1 |
| R4 · N5, N13, P2-E | Stop the line: classify environment failures and block relaunch with one escalation; preflight the base, deps and services, and hydrate worktrees inside `staff`; size tasks against time caps | 100/380 gates launched more than once; main driver of the Nov spike | M | A-13, R1 |
| R5 · T-150, T-071, T-155, T-157, T-069, T-082, N10, P2-#34/#55/#59/#64/#67 | Driver: `company tick` on launchd advances policy-determined steps, runs backup, cleanup, routines and officer triggers, detects never-started launches and silent shipped systems | Over 99% idle; 4 mechanisms built but never fired | M | R4, A-9, D-11 |
| R6 · N3, N4, T-160, P2-#45–47, T-159 | Per-action authorization tiers in config, enforced by settings denies and CLI refusals; Agent-tool subagents get the model policy and the sandbox; per-worktree service isolation (DB, migration numbers) | 15 memories in 9 projects; DB wiped 4× in 48 h; Opus leak, 9 lessons | M | D-9, A-4 |
| R7 · N6, N7, N11 | Acceptance criteria required; the originating ESC or decision attached to the gate packet; failed-verdict findings auto-injected on relaunch; TASK_AMENDED event | 8 fidelity + 12 green-but-broken lessons; 15 amend lessons | S–M | — |
| R8 · N8, T-205, T-152 | Knowledge at 3 scopes (global/machine, tool, project), each fact with a verify date and source; resolve contradicting memories | Facts rediscovered in 5–9 projects; 10 contradictions | M | D-10 |
| R9 · A3, P2-#30, T-012, N14, T-023 | Move deterministic PM rules into code; PM prompt under 1,500 words (from 6,649); one orchestrator per checkout via a lock; drop most session etiquette | PM prompt read every turn; 1,248 words of etiquette | M, incremental | A-10, R5 |
| R10 · A4–A6, P2-#37–41, T-074, T-075, T-057 | Context-aware capability routing as a plan-time command, judged by ROUTE_OUTCOME; don't grow the catalog until it works | 8 staffing corrections; ROUTE_OUTCOME 0 | M | R1, D-6 |

### FREEZE / DELETE

| ID(s) | Action | Why (evidence) | Size | Depends on |
|---|---|---|---|---|
| F-1 · T-084, T-085, T-087, T-089–T-094, T-096, T-097, T-098 | Freeze vendor-harness work. Keep T-080/T-083/T-086 (seam, parse, guards) and T-095 `consult` | 0 third-party runs; PM still Claude-only (A5) | — | D-5 |
| F-2 · T-078, P2-#5, P2-#31 | Delete the board and its placeholder-evidence rule | 0 BOARD_NOTE | S | D-7 |
| F-3 · T-064, P2-#11, P2-#52 | Freeze goals and per-goal spend | 1 GOAL_LINKED | — | — |
| F-4 · T-050, T-077, P2-#57 | Remove the 105-clone/12 GB catalog from the default install; fetch lazily on first use; drop the T-077 entry or mark it unwired | 81 loads total, 3 in finos | M | D-6 |
| F-5 · T-040, T-041, T-013, T-162, T-052, T-054, T-055, P2-#42 | Move pen_test, video, finance/legal and media skills out into plugins, with core keeping the authorization file (A-1) | Products inside the delivery OS | M | A-1, D-6 |
| F-6 · P2-#54 | Tests run against a temp root only, then delete quarantine | 291 test-polluted lessons | S | — |
| F-7 · T-151, T-153, T-156 | Freeze the ADR CLI, cross-repo status and unprompted proposals; escalations already serve as the decision log | P2-#56 | — | — |
| F-8 · T-022 `--detach`, T-012 ping | Simplify once the driver and lock exist | P2-#34, #30 | S | R5, R9 |
| F-9 · T-207 | Accept the existing malformed-event warning; no action | Harmless | — | — |

---

## 3. Sequencing

| Wave | Theme | Items | Exit check |
|---|---|---|---|
| **1. Safety, correctness, unblock** (≈1 week) | Decisions first, then close holes and make the live system reproducible | D-1, D-2, D-3, D-4, D-8 → A-1…A-17 → A-20, A-21, A-22, A-24 → A-23 | `main` = live, pushed; pen_test refuses an unlisted target; forged verdict refused; 1 exit per session; every repo backed up |
| **2. Measure, then eliminate** | Get the four numbers, then cut | R1 (with the idle-time split) → F-1, F-2, F-3, F-6, F-7 → D-6 → F-4, F-5 | `company status` prints the baseline numbers; default install is smaller (record the size) |
| **3. Simplify and standardize** | Turn prose into constraints; make intent and authority explicit | R2, R7, R4 (stop-the-line + hydration), R6 (tiers, Agent-tool policy), R3, R8 | Launches and escalations per merge fall vs W2 baseline; lessons carry dispositions |
| **4. Automate** | Close the idle gap | R5 driver (absorbs A-9; fires routines, cleanup, officers) → R9 (PM prompt under 1,500 words, lock) → R10 routing → F-8 | Idle share falls; ROUTE_OUTCOME > 0; Riyan touches per merge fall |
| **5. Re-measure** | Revisit the freezes against the numbers | Re-run tracker extraction; re-check the trend after M5 closes; unfreeze only on a concrete trigger | Each freeze has a written keep/delete call |

R4 sits in W3: it removes waste rather than automating a step, and needs R1's baseline to prove its effect.

---

## 4. Riyan's decisions

| # | Decision | Options | Recommendation |
|---|---|---|---|
| D-1 | 6dd0f00 (ESC-016) | (a) drop it and keep the VAPT authorization outside git; (b) redact and keep it; (c) keep it | **(a)**. Unpushed, so free; unblocks A-21. |
| D-2 | `pen-test-skill-hardening` | (a) delete local + origin; (b) archive outside the repo, then delete | **(a)**; (b) encrypted outside every repo only if the HV contract requires retention. |
| D-3 | ESC-001, ESC-002, ESC-005 (open since Aug/Sep) | Answer each, or close it as superseded | ESC-001: close, superseded by R5/R9. ESC-002: fold into Wave 1 (A-5, A-7). ESC-005: no pen_test staffing until A-1 lands. |
| D-4 | Free installer (T-110…T-117) | (a) resume (re-run INSTALL-1, ~$0.50); (b) freeze after committing the staged work (A-24); (c) abandon | **(b)**. The free tier is opencode, which only runs ungated (T-090, T-113), breaking the "guards in every session" invariant. |
| D-5 | Vendor independence (A5) | Continue M5, or freeze until a trigger (price, outage, a better model) | **Freeze** (F-1). |
| D-6 | Core vs products | Extract pen_test, video, finance/legal and the catalog into plugins, or keep them in core | **Extract.** Core keeps the authorization file and capability routing. |
| D-7 | Board | Delete or freeze | **Delete.** 0 uses, and the placeholder-evidence rule goes with it. |
| D-8 | How live is deployed (T-200) | (a) a dedicated `live` worktree pinned to `main`; (b) keep using the checked-out branch | **(a)**. |
| D-9 | Default autonomy for the R6 tiers | One global table, overridable per project | Read and local write: auto. Push, merge to main, deploy, spend, external messages: ask. Destructive DB operations: ask, always, with no project override. |
| D-10 | Precedence when memories conflict (ESC-015) | Global wins, or project wins | **Project overrides global only when it does so explicitly and with a date.** Otherwise global wins. |
| D-11 | Officers "run unprompted" | (a) remove the claim now and add triggers in the driver; (b) schedule them now | **(a)**; R5 adds triggers (e.g. CFO when cost per merge doubles). |
| D-12 | T-057: downgrade auth gating for CSS/docs-only changes? | Extend the downgrade list, or leave it | **Leave it** ("never quietly lower the bar"); handle it in R10 routing. |
