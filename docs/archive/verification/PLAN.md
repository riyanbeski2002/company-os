# Verification plan: does what the tracker calls SHIPPED actually work?

Source: `docs/MASTER-TRACKER.md` (116 item IDs, T-001…T-208). Its statuses came
from git and docs, not from running anything. This plan tells four parallel
reviewers how to check each item cheaply and what to write down.

The checks were planned from the tracker, the file listing and the CLI
subcommand list. **Symbol names in the greps are best guesses, not verified.**
If a grep returns nothing, try one alternate name before concluding anything.

## 0. Rules for every reviewer

**Read-only.** No edits, commits, stashes, branch switches, worktree creation,
or pushes of any kind, in `/Users/User/dev/company-os` or any other repo under
`/Users/User/dev`. The checked-out branch (`feat/gate-services-hardened`) is the
live system for every session. The only file you write in the repo is your own
`docs/verification/batch-<n>.md`.

**Never run** `company run`, `gate-group`, `consult`, `advise`,
`capability route`, `capability prepare`, `harnesses --smoke`, `routine fire`,
or anything that starts `claude`/`codex`. They spend tokens, clone, or write to
live event logs. If a test would start a real harness binary, stop and mark the
item UNVERIFIABLE-OFFLINE.

**The live branch guard hook inspects your shell text.** Never put a push
command in a Bash command line, even as test data. Where a check needs such
text (T-160), write it into a scratch JSON file with the Write tool and pipe
the file in.

**In the live repo, the `company` CLI is limited to `--help`.** Everything else
runs in a throwaway repo:

```sh
V=/private/tmp/claude-502/-Users-User-dev-company-os/2e046739-ef67-40a3-8991-268f54547e4a/scratchpad/verify
mkdir -p $V/b<n>/repo && cd $V/b<n>/repo && git init -q && git commit -q --allow-empty -m init
# Before the first `company init`: read cmd_init in tools/company/cli.py and confirm it writes only under cwd.
company init
```

For anything that needs a worker launch, copy the fake-harness pattern from
`tests/test_launch_regressions.py` (`FakeHarnessCase`) into `$V/b<n>/`.

**Running tests without touching the repo:**

```sh
cd /Users/User/dev/company-os && git status --porcelain > $V/b<n>/before.txt
PYTHONDONTWRITEBYTECODE=1 PYTHONPYCACHEPREFIX=$V/b<n>/pyc python3 -m unittest tests.<module> -v 2>&1 | tail -25
git status --porcelain | diff $V/b<n>/before.txt -    # must be empty; if not, report it as a top finding
```

Run only the test modules your batch owns. A **skipped** test is not a pass
(T-118 made tests skip without tmux/ps/`external/`): report the skip count and
treat the item as unproven by that test.

**Order of checks, cheapest first. Stop at the first decisive one:**
1. an existing targeted test
2. a wiring check (callers, config keys, agent-prompt references, hooks in `~/.claude/settings.json` and `hooks/hooks.json`)
3. a dry-run CLI call in the throwaway repo
4. usage evidence in the event logs

A green unit test proves the function works, not that anything calls it. For
every SHIPPED item, do the wiring check too, unless the tracker's "Used?"
column shows real use and step 4 confirms it.

**Usage helper:**
`for f in /Users/User/dev/*/.company/events/events.jsonl; do printf '%s %s\n' "$(grep -c '"EVENT_NAME"' "$f")" "$f"; done`

**Wiring helper:**
`cd /Users/User/dev/company-os && grep -rn 'SYMBOL' tools hooks bin agents config --include='*.py' --include='*.md' --include='*.yaml' --include='*.json' | head`

**PLANNED / ABANDONED / SUPERSEDED items:** one command to confirm nothing was
quietly built (or that it was), one line in the table. No functional check.

## 1. Verdicts

Use exactly one per item.

| Verdict | Use when | Evidence required |
|---|---|---|
| WORKING | Exercised, did the right thing, and something reaches it | command + the output line that shows it |
| BROKEN | Fails when exercised | command + failing output |
| NOT-WIRED | Code exists (tests may pass) but no caller, config key, prompt or hook reaches it | the empty grep, plus where the code is |
| FAULTY | Runs, but does the wrong thing or is unsafe | command + what it should have done |
| MISREPORTED | The tracker's status is wrong (say what it should be) | the fact that contradicts it |
| UNVERIFIABLE-OFFLINE | Only a live paid run can settle it | the exact run that would settle it |

Status-only items get `STATUS-OK` or MISREPORTED. An item covering several
features gets the worst verdict among them, with the failing part named.

## 2. Batches

Each batch owns its item IDs, source files and test modules. Do not run another
batch's tests or judge its items. A problem in another batch's area gets one
line under "Out of batch".

| Batch | Subsystem | Items | Functional | Status-only |
|---|---|---|---|---|
| 1 | Core delivery loop: events, tasks, workers, worktrees, gates, integrate, costs | 26 | 21 | 5 |
| 2 | Guards, policy, harnesses, providers, pen-test, security holes | 30 | 15 | 15 |
| 3 | Capability registry, router, skills, agents | 20 | 14 | 6 |
| 4 | PM surface: doctor/onboard, lessons, goals, sessions, board, routines, JSON contract, staffing, escalations, roadmap | 40 | 14 | 26 |

### Batch 1: core delivery loop

**Files:** `tools/company/{eventlog,taskstate,worker,worktrees,gategroup,integrate,packet,costs,backfill,backup,slots,render,gitutil}.py`, `hooks/emit_exit.py`, `config/{quality-gates,budgets}.yaml`.
**Tests:** `test_eventlog test_eventlog_durability test_event_log_git test_taskstate test_worker_lifecycle test_launch_regressions test_worktrees test_gategroup test_gate_services test_integrate test_cmd_integrate_regression test_packet test_evidence_diff test_costs test_costs_aggregation test_backfill test_detached test_slots test_max_turns test_emit_exit test_plugin_root test_render`

| ID | Check | WORKING looks like |
|---|---|---|
| T-001 | `test_eventlog`, `test_taskstate`, `test_integrate`. Scratch: `company task`/`status`/`report`. | Green; scratch repo gets `events.jsonl`; `status` renders the task |
| T-008 | Find the actor/launch-record check: `grep -n 'launch' tools/company/eventlog.py \| head`. Scratch: `company event` a REVIEW_PASSED as an actor with no launch record. | The append is refused |
| T-010 | `test_launch_regressions`, `test_worker_lifecycle`, `test_backfill`. `grep -n GATE_NO_VERDICT tools/company/*.py`. | Green; GATE_NO_VERDICT emitted from the launch path, not only defined |
| T-020 | `grep -n -i 'fast.path\|fast_path' tools/company/*.py agents/company-pm.md config/*.yaml`; `grep -n 'effort\|model' config/staffing.yaml \| head -20`, then where `worker.py` reads them. | ≤1 file / ≤50 lines enforced in code, not prose only; model/effort per tier reaches the launch argv |
| T-021 | `test_packet`, `test_evidence_diff`, `test_max_turns`. `grep -n 'role_overrides\|max_turns\|maxTurns' config/*.yaml tools/company/*.py`. | Green; packet contains the diff; `role_overrides` is read by code |
| T-022 | `test_gategroup`, `test_slots`, `test_detached`. | Green; group launch events > 0 |
| T-023 | `grep -n -i 'milestone\|per.task' agents/company-pm.md tools/company/{gategroup,staffing,cli}.py \| head`. | A code-level refusal or warning for per-task gating. Prose only → FAULTY (rule not enforced) |
| T-030 | `test_gategroup`, `test_worktrees` per-role worktree/branch/claim cases. | Green, with a test naming two gate roles on one task |
| T-031 | `test_taskstate` (MERGED vs DONE), `test_packet`. `grep -n '3500\|3_500\|budget' tools/company/packet.py`. | Green; budget matches and scales with group size |
| T-032 | Six named fixes: SHA-bound verdict, WORKER_EXITED dedupe, review as baseline gate, stale-session reaping, duplicate-staffing refusal, join open gate group. `grep -ln -i 'sha\|dedupe\|stale\|duplicate\|join' tests/test_{gategroup,worker_lifecycle,taskstate,emit_exit}.py`, then run. | Each has a green test; list any of the six with none |
| T-056 | `test_costs`, `test_costs_aggregation`. Scratch: `company costs --json`. | Green; valid JSON; recent exit events in the company-os log carry non-zero tokens |
| T-061 | `test_backfill`, `test_cmd_integrate_regression`. | Green |
| T-069 | `test_eventlog_durability`. `grep -rn 'backup' tools/company/cli.py agents/*.md hooks/*.py ~/.claude/settings.json \| head`; `crontab -l 2>/dev/null \| grep -i company`. | Green. No automatic caller → NOT-WIRED for the backup half; give the newest backup file's date |
| T-070 | Merge ownership half only: `grep -n -i 'owned\|ownership' tools/company/integrate.py`; matching `test_integrate` case. | Integrate refuses a branch that touched files outside the task's globs |
| T-082 | `test_worktrees`. Scratch: `company cleanup --help`, then dry run if one exists. `git -C /Users/User/dev/company-os worktree list \| wc -l`; `ls .company/worktrees \| wc -l`. | Green; few stale worktrees left. Many stale → FAULTY |
| T-099 | `grep -n -i 'localhost\|127.0.0.1\|allowLocal' tools/company/*.py config/*.yaml`. | Gate-role sandbox permits loopback, reached from the launch path |
| T-100 | Code half only: `grep -n -i 'not pushed\|unpushed' tools/company/cli.py`; config-sync code in `init`/`doctor`. | Both paths exist and are called |
| T-118 | `grep -n 'skipUnless\|skipIf\|SkipTest' tests/*.py \| wc -l`; skip totals from your runs. | Skips conditional on a missing tool; report how many skip here |
| T-120 | `test_plugin_root`. `grep -n 'plugin.dir\|plugin_dir' tools/company/worker.py`. | Green; snapshot outside the repo. Unblocking INSTALL-1 → UNVERIFIABLE-OFFLINE (re-run INSTALL-1) |
| T-121 | `git -C /Users/User/dev/company-os branch --contains 0da9bf9`; `grep -rn 'model_reason' tools/company`. | Not on live branch, `model_reason` absent; otherwise MISREPORTED |
| T-123 | `test_gate_services`. `grep -n 'gate_services' tools/company/worker.py config/risk-triggers.yaml .company/config/risk-triggers.yaml`; `grep -c gate_services /Users/User/dev/finos/.company/events/events.jsonl`. | Green; `project.yaml` security-gated; finos log shows services started for a gate on/after 19 Nov |
| T-207 | `grep -n -i 'no id\|missing id\|id-less' tools/company/escalations.py`. | Warning path exists |
| T-059, T-101, T-122, T-208 | Status-only. T-208: `git worktree list \| grep -E 'wt-cost\|wt-gs'`. T-122: `git branch --list 'feat/gate-services'`. | One line each |

### Batch 2: guards, policy, harnesses, providers, pen-test

**Files:** `hooks/{guard,guard_paths,guard_secrets,protect_branches,policy}.py`, `hooks/hooks.json`, `~/.claude/settings.json` (read only), `tools/company/{harness,harnesses,providers,pathrules,advise}.py`, `tools/company/adapters/*`, `config/{harness,providers,authorized-targets}.yaml`, `agents/pen_test.md`, `skills/pen_test/`, `docker/`.
**Tests:** `test_guards test_guard_secrets test_guard_shim test_hook_guards test_policy test_pathrules test_harness test_harnesses test_adapters test_codex_adapter test_providers test_consult test_identity`

| ID | Check | WORKING looks like |
|---|---|---|
| T-003 | `test_guard_secrets`. `sed -n 125,170p ~/.claude/settings.json`: each of 4 hook paths exists; matchers cover Read, Bash, Edit/Write. Pipe fake PreToolUse JSON (Read `.env`, Bash `cat .env.local`) into `hooks/guard_secrets.py` from scratch cwd. | Green; paths resolve; both blocked (exit 2 or deny). A miss → FAULTY |
| T-086 | `test_policy`, `test_guards`, `test_guard_shim`, `test_hook_guards`. `grep -n 'guard' tools/company/worker.py tools/company/harness.py \| head`. | Green; launch refuses a harness with no guard, and a test covers it |
| T-070 | Sandbox half: `grep -n -i 'sandbox' tools/company/{worker,harness,advise}.py config/harness.yaml \| head -20`. | Sandbox flags reach built argv for workers and advisors (argv test in `test_harness`) |
| T-080 | `test_harness`. `grep -n 'harness.yaml' tools/company/*.py`; `grep -n '"claude"' tools/company/*.py`. | Green; argv built through `harness.py`, no hard-coded `claude` launch left |
| T-081 | `test_codex_adapter`. `grep -n -i codex config/staffing.yaml config/harness.yaml`. | Green; "staffed to no role" confirmed. Say which of `adapters/codex.py` / `adapters/codex_adapter.py` is imported and whether the other is dead. Real run → UNVERIFIABLE-OFFLINE |
| T-083 | `test_adapters`. `grep -n 'parse' tools/company/worker.py tools/company/adapters/__init__.py`. | Green; `worker.py` reads results via adapter `parse()` |
| T-088 | `test_harnesses`. Scratch: `company harnesses --json`, `company harnesses --check` (never `--smoke`); `claude --version`. | Green; `--check` flags the version drift. Unflagged → FAULTY |
| T-093 | `test_providers`. `grep -n 'providers' tools/company/worker.py tools/company/harness.py`; `grep -n -i 'classif\|redact' tools/company/providers.py \| head`. | Green; launch path consults providers and refuses restricted data to third parties. Real run → UNVERIFIABLE-OFFLINE |
| T-095 | `test_consult` only; consult event count across logs. | Green; ~16 events. Do not run `consult` |
| T-096 | Search `tasks/todo.md` for the 1 Nov M5 run record. | Record exists; repeatability → UNVERIFIABLE-OFFLINE |
| T-040 | `ls skills/pen_test/{native,engines,scripts,tests}`; run offline tests only if they need no network (read the runner first). `grep -n -i 'authoriz' agents/pen_test.md \| head`; `head -30 config/authorized-targets.yaml`. | ~13 probes; offline tests green; authorization gate in the live prompt **and** enforced by a script check. Prose only → FAULTY. No exploitation of any target |
| T-042 | `git merge-base --is-ancestor 05193db HEAD; echo $?` (and against `main`). | Exit 1 for both |
| T-043 | `git merge-base --is-ancestor f65463f HEAD; echo $?`; `git ls-files \| grep -i -E 'hyperverge\|secret_scan' \| head`. | Not an ancestor; report any tracked HyperVerge path (two `.company/pen_test_*_hyperverge_*` dirs exist: tracked or not?) |
| T-160 | `sed -n 170,190p hooks/policy.py`. With the Write tool, create three scratch JSON files (Bash tool_input: a plain push, a forced push, a ref-deleting push) and pipe each file into `hooks/protect_branches.py`. Never type those commands in Bash. | PARTIAL honest: forced and deleting blocked, plain allowed |
| T-161 | Scratch: append a raw REVIEW_PASSED line to `.company/events/events.jsonl`, then `company status`. | Hole real (accepted) → STATUS-OK; closed → MISREPORTED |
| T-204 | `sed -n 34,46p tools/company/gitutil.py`; `sed -n 310,318p tools/company/cli.py`. | Still unsandboxed outside gate_services |
| T-200 | `ls -l ~/.claude/agents \| grep -c company-os`; `grep -c company-os ~/.claude/settings.json`. | Links and hooks point into the tree; report agent count (repo has 15, tracker says 14) |
| T-044, T-084, T-085, T-087 | Status-only. T-044: `git show --stat 6dd0f00 \| head`. T-084: `grep -rn harness_version tools hooks`. T-085: `grep -rn 'output.schema' tools/company`. T-087: `grep -c -E 'Read\|Edit\|Bash' hooks/policy.py`. | One line each |
| T-041, T-062, T-063, T-089, T-090, T-091, T-092, T-094, T-097, T-098 | Status-only. T-063: `grep -n -i 'kill\|limit\|max' config/budgets.yaml`. T-089: `grep -n agy config/harness.yaml config/staffing.yaml`. T-090/091: `grep -n -i 'opencode\|gemini' config/harness.yaml`. | One line each |

### Batch 3: capability registry, router, skills, agents

**Files:** `tools/{capability,capability_router,capability_gap_audit,build_capability_index,categorize_capabilities,sync_external_capabilities,pin_external_commits,promote_skill,propose_skill,repoint_to_fork}.py`, `config/{capability-registry,capability-index,capability-map,playbooks}.yaml`, first-party `skills/` dirs (no `__` in the name), `agents/*.md` except `company-pm.md` and `pen_test.md`, `.github/workflows/tests.yml`, `KNOWN_GAPS.md`.
**Tests:** `test_capability_cli test_capability_map test_capability_prepare test_capability_curator_registry_check test_build_capability_index test_sync_external_capabilities test_pin_external_commits test_route_outcome_cli test_skills test_skill_authoring test_agents test_ae_builder test_scroll_animation_evals`

| ID | Check | WORKING looks like |
|---|---|---|
| T-004 | `test_capability_curator_registry_check`. `grep -n -i 'classif' skills/capability-curator/SKILL.md agents/*.md \| head`. | Green; research agents told to load it; its registry-check script runs with `--help` |
| T-006 | `test_agents`. `ls skills/ux-flow`; `grep -n product-designer config/staffing.yaml agents/company-pm.md \| head`. | Valid frontmatter; staffable from PM prompt and config |
| T-011 | `test_skills`, `test_skill_authoring`. `grep -n -i 'read.only\|refus' tools/company/lessons.py`. | Green; code-level refusal for read-only roles; skill `scripts/`/`evals/` run |
| T-013 | `test_agents`; `grep -n -E 'finance-analyst\|legal-analyst' config/{staffing,capability-map,playbooks}.yaml agents/company-pm.md`. | Staffable from config. Nothing routes to them → NOT-WIRED. End to end → UNVERIFIABLE-OFFLINE |
| T-014 | `test_scroll_animation_evals`; `ls skills/{motion-vocabulary,scroll-animation}`; `grep -n -E 'motion-vocabulary\|scroll-animation' agents/frontend-engineer.md`. | Green; skills referenced by frontend-engineer |
| T-015 | `head -5 LICENSE`; `git grep -n -I -i -E '@gmail\.com' -- ':!external' ':!skills/*__*' \| head`. | Proprietary licence; no personal emails in first-party files |
| T-024 | `grep -n -i 'clone' tools/capability.py agents/*.md \| head`. | Registered repos clone without prompt; unregistered refused in code |
| T-050 | `test_build_capability_index`, `test_sync_external_capabilities`, `test_pin_external_commits`. Count registry entries; `ls external \| wc -l`. `company capability list`/`search`/`show` only (never `prepare`/`route`). `ls -l config/capability-*.yaml`. | Green; ~122 entries / ~105 clones; search returns hits. Index older than registry → FAULTY |
| T-052 | `test_ae_builder`, `test_agents`; `grep -n -E 'ae-builder\|video-editor\|motion-graphics' config/*.yaml agents/*.md \| head`. | No stale `ae-builder` agent reference; named skill exists under its real dir (`motion-graphics-video`) |
| T-060 | `git show --stat 343d66f 141ee08 6cdd62d \| head -40`, then one wiring grep per mechanism. | Each of 4 mechanisms has a live caller; list those without |
| T-074 | `test_capability_prepare`. `grep -n prepare agents/company-pm.md \| head`; CAPABILITY_LOADED count. | Green; PM prompt says when to use it. Do not run `prepare` |
| T-075 | `test_capability_map`, `test_capability_cli`, `test_route_outcome_cli`. `company capability explain "<outcome>"` only if `capability_router.py` shows it neither clones nor writes events. `grep -n -E 'capability (explain\|route)\|outcome' agents/company-pm.md`; ROUTE_OUTCOME count. | Green; `explain` returns a playbook. 0 ROUTE_OUTCOME and no PM instruction → NOT-WIRED |
| T-076 | `cat .github/workflows/tests.yml`; `git config core.hooksPath`; `ls .git/hooks \| grep -v sample`; `python3 tools/capability_gap_audit.py --help`. | CI runs the suite and a pre-commit hook is installed. **Lead:** none found in planning → "pre-commit runs the suite" likely MISREPORTED |
| T-077 | `git show --stat b56c28f \| head -20`; `ls` the added paths. | Files exist on live branch and are referenced. **Lead:** no `skills/` dir matches `insta` |
| T-051, T-053, T-054, T-055, T-073, T-162 | Status-only. T-054: `ls skills/capture-and-tailor`; T-055: `ls skills/claude-image-generation` (a real SKILL.md in either may make PLANNED MISREPORTED). T-162: task events for finance/legal/product-designer. | One line each |

### Batch 4: PM surface

**Files:** `tools/company/{cli,detect,baseline,lessons,quarantine,goals,sessions,board,routines,escalations,staffing,teams,gallery}.py` (in `cli.py` only the `cmd_*` functions for these commands), `agents/company-pm.md`, `config/{staffing,risk-triggers}.yaml`, `teams/`, `install.sh`, `.company/{decisions,escalations,goals}/`, `NORTH_STAR.md`.
**Tests:** `test_onboard test_baseline test_lessons test_quarantine test_goals test_routines test_board test_board_cli test_sessions test_cli_json_contract test_escalations test_escalate_list test_staffing test_teams`

| ID | Check | WORKING looks like |
|---|---|---|
| T-002 | `test_onboard`, `test_baseline`. Scratch: `company onboard` (after reading `cmd_onboard`), `company doctor; echo $?`. | Green; onboard completes; doctor exits 0 or names a real problem |
| T-005 | `test_lessons`. Scratch: record + list a lesson. `grep -n -i lesson agents/company-pm.md \| head -5`. | Round-trip works; PM prompt says when to record/read |
| T-007 | `grep -n -i 'unblock\|tier' agents/company-pm.md \| head`; check named commands exist in `company --help`. | Instructions present; commands exist |
| T-009 | `test_staffing`. `grep -n -A6 governance-mechanism config/risk-triggers.yaml`; `diff config/risk-triggers.yaml .company/config/risk-triggers.yaml`. | Change to `hooks/` or `tools/company/` triggers security review. Copies differ → FAULTY |
| T-012 | `test_sessions`. Scratch: `company session announce`/`list`/`ping`. | Round-trip works; session events > 0 in logs |
| T-057 | `test_staffing` presentational cases; `grep -n -i presentational tools/company/staffing.py config/risk-triggers.yaml`. | CSS/markdown-only change with a keyword doesn't trigger security review; real auth path does |
| T-064 | `test_goals`, `test_quarantine`. Scratch: `company goal define`/`link`/`tree`/`assess`. `grep -n -i goal agents/company-pm.md \| head`. | Round-trip works. No PM instruction to link tasks → NOT-WIRED |
| T-065 | Scratch: record a lesson, then `company plan`/`task` with a matching outcome. | Lesson printed at plan time |
| T-066 | `test_cli_json_contract`. Scratch: `status report costs harnesses "goal tree" "lesson list" "session list" board "escalate --list"` each with `--json \| python3 -m json.tool >/dev/null; echo $?`. | Every one exits 0 with valid JSON; list failures |
| T-071 | `test_routines`. Scratch: `company routine define`/`list`/`due` (not `fire`). `crontab -l 2>/dev/null \| grep company`; `ls ~/Library/LaunchAgents \| grep -i company`; `grep -n -i routine agents/company-pm.md hooks/*.py`. | Green. No scheduler and no prompt reference → NOT-WIRED |
| T-072 | `test_lessons` provenance cases. Scratch: `company lesson search <term>`. `grep -n -i catalog tools/company/cli.py \| head`. | Search returns lesson with provenance; catalog printed at plan time |
| T-078 | `test_board`, `test_board_cli`. Scratch: post + read. `grep -n -i board agents/*.md \| head`. | Round-trip works. No prompt mentions it → NOT-WIRED |
| T-100 | `test_escalations`, `test_escalate_list`. Scratch: `company escalate` with no id. | Id-less escalation refused |
| T-058, T-111, T-150, T-151, T-154, T-157 | Status-only. T-058: `git show --stat 4a31c4a \| head`. T-111: `ls -la .company/worktrees/INSTALL-1/` (never run `get.sh`). T-150: `company --help \| grep -i tick`. T-151: `ls .company/decisions`. T-154: `grep -n -i 'urgency\|blocking' tools/company/escalations.py`. T-157: date of last advisor finding across logs. | One line each |
| T-201, T-202, T-203, T-205, T-206 | `head -12 .company/escalations/ESC-0{01,02,05,15,16}.md` (ESC-001/002/005 may exist only in the event log: grep it). T-206: `git merge-base --is-ancestor 6dd0f00 HEAD; echo $?`. | Still open, as stated |
| T-067, T-068, T-110, T-112, T-113, T-114, T-115, T-116, T-117, T-124, T-125, T-152, T-153, T-155, T-156, T-158, T-159 | Status-only. T-114: `company --help \| grep -w code`. T-117: `grep -n -i 'get.sh\|opencode' README.md`. T-152: `grep -rn -i truthgraph tools hooks \| wc -l`. T-159: `grep -n -i permission tools/company/cli.py \| head -3`. | One line each |

## 3. Output: `docs/verification/batch-<n>.md`

Under 150 lines. Only these sections:

```markdown
# Batch <n>: <subsystem>
Reviewed <date> on feat/gate-services-hardened @ <short sha>. Repo left clean: yes/no.
Tests run: <modules> → <passed>/<failed>/<skipped>.

## Top findings
1. <ID> <VERDICT>: <one sentence: what is wrong and what it affects>
(max 8, worst first; BROKEN, FAULTY, NOT-WIRED before MISREPORTED)

## Results
| ID | Tracker status | Verdict | Check run | Evidence (one line) |
|---|---|---|---|---|

## Needs a live run
| ID | Run that would settle it | Rough cost |

## Out of batch
- <ID or file>: <one line>
```

Evidence is a quoted output fragment, an exit code, a `file:line`, or an event
count. "Looks fine" is not evidence. If you ran nothing, the verdict cannot be
WORKING.

## 4. Effort cap

- Per item: at most 3 commands / ~5 minutes for a functional check; 1 command for status-only. Still undecided → best-supported verdict + "(low confidence)", move on.
- Per batch: ~80 tool calls / ~60 minutes. At the cap, write what you have and list the rest as `NOT-REVIEWED`.
- Read code with `grep -n` and `sed -n` ranges, never whole files (`cli.py`, `worker.py`, `company-pm.md` are large).
- No root-cause diagnosis, fixes, code-quality review, or re-audits. One sentence on what failed.
- No new items, no subagents, no chasing failures into another batch's files.
- A failing test that maps to no item: one line in "Top findings" with the test name.
