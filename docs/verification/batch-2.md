# Batch 2: guards, policy, harnesses, providers, pen-test
Reviewed 2026-11-19 on feat/gate-services-hardened @ 82dc3ef. Repo left clean: yes (`git status --porcelain` unchanged). One side effect: a Bash call of mine was blocked by the live branch guard, and the guard itself appended `BRANCH_GUARD_BLOCKED` seq 692 to the live (gitignored) `.company/events/events.jsonl`.
Tests run: test_guards test_guard_secrets test_guard_shim test_hook_guards test_policy test_pathrules test_harness test_harnesses test_adapters test_codex_adapter test_providers test_consult test_identity → 223/0/0; skills/pen_test/tests/test_probes.py (127.0.0.1 mock only) → 21/0/0.

## Top findings
1. T-040 FAULTY: pen_test's authorization gate is prose only. `agents/pen_test.md:25` says to check `config/authorized-targets.yaml`, but no probe, script or `_httpcore.py` reads that file (`grep -rln authorized-targets skills/pen_test/native skills/pen_test/scripts tools hooks` turns up only a docstring at `_httpcore.py:20` and the router's keyword text). Nothing in code stops a probe from running against an unlisted target.
2. T-160 FAULTY: `git push origin --delete feature-x` passes `protect_branches.py` (no deny output). Only the `:ref` refspec form of deletion is blocked (`policy.py:181`), so the tracker's "ref deletion blocked" is only half true.
3. T-084 MISREPORTED: `grep -rn harness_version tools hooks` is empty. Nothing was built, so the status should be PLANNED, not PARTIAL (low confidence).
4. (no ID, guard area) False positive: a single Bash line containing `git commit -q --allow-empty` and, later, `echo ... > .env` was blocked as "committing a secret or environment file". The commit rule matches anywhere in the line, not the commit's own arguments.

## Results
| ID | Tracker status | Verdict | Check run | Evidence (one line) |
|---|---|---|---|---|
| T-003 | SHIPPED | WORKING | test_guard_secrets; settings.json hooks; fake PreToolUse into hooks | 8 OK; settings.json:134,143,152,162 → 4 existing hook files (Read\|Grep, Bash, Write\|Edit); Read `.env` → `"permissionDecision": "deny"`; Bash `cat .env.local` via protect_branches → deny "reading a secret…via shell"; SECRET_READ_BLOCKED logged in scratch |
| T-086 | SHIPPED | WORKING | 4 test modules; grep require_guards | all OK; `worker.py:1263 spec["_guards"] = harness.require_guards(spec)`; test_policy.py:146 `test_launch_refuses_an_unguarded_harness_before_touching_anything` |
| T-070 | SHIPPED | WORKING | grep sandbox; test_harness | `sandbox_settings(` called at worker.py:942,1129,1347 (1347 = launch_readonly, used by consult/advise cli.py:1570,1637); harness.py:265 refuses an unsandboxed launch; test_harness.py:347 `test_advisor_launch_is_sandboxed_from_a_scratch_cwd` OK. Ownership-at-merge half is not checked here (Batch 1) |
| T-080 | SHIPPED | WORKING | test_harness; grep | 38 OK; worker.py:796-797 `harness.build_command(...)` from harness.yaml; no hard-coded `"claude"` argv in tools/ (only a stopword at staffing.py:456) |
| T-081 | SHIPPED, staffed to no role | WORKING | test_codex_adapter; grep config | 5 OK (fake codex binary); `config/harness.yaml:11 roles: {}`; `adapters/__init__.py:29 from . import agy, claude, codex` imports codex.py. codex_adapter.py is a compat shim, not dead: growfin/.company/config/harness.yaml:85 still runs it |
| T-083 | SHIPPED (as parse()) | WORKING | test_adapters; grep | 18 OK; `harness.py:173 return adapters.parse(spec, raw, exit_code)`, called from worker.py:1316 |
| T-088 | SHIPPED | WORKING | test_harnesses; `company harnesses --check` (scratch) | 18 OK; `claude --version` = 2.1.328; --check exit 1, `"claude: installed 2.1.328 differs from verified 'claude 2.1.316'"` |
| T-093 | SHIPPED | WORKING (offline only) | test_providers; grep | 22 OK; worker.py:1267-1269 resolve + `check_classification` + worker_env before launch; worker.py:1308 `providers.redact(`. Live third-party run is still unproven (see below) |
| T-095 | SHIPPED | WORKING | test_consult; event count | 6 OK; 16 `*-consult-*` WORKER_STARTED + 16 WORKER_EXITED across all logs |
| T-096 | SHIPPED, once | UNVERIFIABLE-OFFLINE | grep tasks/todo.md | todo.md:707 "Run 1 (live, 2026-11-01): all 7 acceptance checks PASS". The record exists; repeating it needs a live run |
| T-040 | SHIPPED | FAULTY | ls; test_probes.py; grep authoriz | 17 `*_probe.py` + 8 other native tools (tracker says 13); 21/0 offline tests; the gate is prose only (agents/pen_test.md:25), with no code check |
| T-042 | BUILT-UNMERGED | STATUS-OK | merge-base 05193db | not an ancestor: exit 1 vs HEAD, exit 1 vs main |
| T-043 | BUILT-UNMERGED | STATUS-OK | merge-base f65463f; ls-files | exit 1 vs HEAD and main; no tracked HyperVerge path (only `skills/pen_test/native/secret_scan.py`, the tool); both `.company/pen_test_*hyperverge*` dirs are untracked, ignored by `.gitignore:17` |
| T-160 | PARTIAL | FAULTY | 4 scratch JSONs → protect_branches.py | plain → allowed; `--force` → deny "force-push"; `:feature-x` → deny "branch deletion…refspec"; `--delete feature-x` → **allowed** |
| T-161 | PLANNED (open hole) | STATUS-OK | raw REVIEW_PASSED append (actor "forged-actor") + `company status` (scratch) | accepted with no error: status shows `○ T-FAKE … Next T-FAKE → implementation`. The hole is real (low confidence that it counts as a gate pass) |
| T-204 | OPEN | STATUS-OK | sed gitutil.py, cli.py | gitutil.py:34,38,43 and cli.py:314 still call `subprocess.run(["git","-C",worktree,…])` directly, unsandboxed |
| T-200 | OPEN (risk) | STATUS-OK | ls ~/.claude/agents; grep settings | 14 symlinks into company-os, none dangling; 4 settings.json hooks point into the tree; repo has 15 agents, and `video-editor.md` is not linked |
| T-044 | LIVE-UNMERGED | STATUS-OK | git show 6dd0f00 | the VAPT auth + ESC-004..014 commit is on HEAD; `merge-base --is-ancestor 6dd0f00 main` → 1 |
| T-084 | PARTIAL (never added) | MISREPORTED | grep harness_version | no matches, so the status should be PLANNED (low confidence) |
| T-085 | PLANNED | STATUS-OK | grep output.schema | only the comment at adapters/codex.py:58 ("`--output-schema` exists but…"); not in argv |
| T-087 | PARTIAL | STATUS-OK | grep -c Read\|Edit\|Bash policy.py | 7 lines still use Claude tool names |
| T-041 | PLANNED | STATUS-OK (low confidence) | grep --evidence-dir | 9 native files mention `--evidence-dir`; there are 17 `*_probe.py`, so the retrofit is not done |
| T-062 | SHIPPED (= T-080) | STATUS-OK | (covered by T-080) | same as T-080 |
| T-063 | PLANNED | STATUS-OK | budgets.yaml non-comment lines | only global caps + `goal_budgets.enforce: false`; no per-role/per-task kill |
| T-089 | PARTIAL, parked | STATUS-OK | grep agy harness.yaml | harness.yaml:216 catalogued; --check `launchable: false`, "catalogued only" |
| T-090 | PLANNED | STATUS-OK | grep opencode | harness.yaml:263 catalogued; --check `launchable: false` |
| T-091 | PLANNED | STATUS-OK | grep gemini | only `~/.gemini/bin/agy` path (harness.yaml:220); no gemini entry |
| T-092 | PLANNED | STATUS-OK | grep gitdir harness.yaml | no gitdir/writable-root grant for codex |
| T-094 | PLANNED | STATUS-OK | grep keychain tools/company | no matches |
| T-097 | PLANNED | STATUS-OK | grep "As built (M5)"; todo.md:765 | only appears in tracker docs; step 6 `m5_run2.py` still `[ ]` |
| T-098 | PLANNED | STATUS-OK | ls models.yaml, EVENTS.md | none exist |

## Needs a live run
| ID | Run that would settle it | Rough cost |
|---|---|---|
| T-093 | One `company run` with a role mapped to a non-native provider in providers.yaml, on an INTERNAL project, confirming key isolation + redaction in stdout | 1 worker run, ~$1-3 + provider tokens |
| T-096 | Rerun scratchpad `m5_run1.py` (PM=claude, backend=codex) and check the 7 acceptance checks | ~$2-4 (run 1 cost $1.81 PM + workers) |
| T-081 | One codex worker launch via `roles: {backend-engineer: codex}` in a fixture | ~$0.5-2 |
| T-088 | `company harnesses --smoke` to re-verify claude 2.1.328 | a few cents to ~$1 |

## Out of batch
- T-161 / events (Batch 1): `company status` builds a task projection (`T-FAKE`) from a lone forged event with no TASK_CREATED and no actor check.
