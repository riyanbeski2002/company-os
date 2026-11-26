# Batch 1: Core delivery loop
Reviewed 2026-11-19 on feat/gate-services-hardened @ 82dc3ef. Repo left clean: yes (`git status --porcelain` diff empty before and after).
Tests run: test_eventlog test_eventlog_durability test_event_log_git test_taskstate test_worker_lifecycle test_launch_regressions test_worktrees test_gategroup test_gate_services test_integrate test_cmd_integrate_regression test_packet test_evidence_diff test_costs test_costs_aggregation test_backfill test_detached test_slots test_max_turns test_emit_exit test_plugin_root test_render → 333/0/0 ("Ran 333 tests in 67.915s / OK").

## Top findings
1. T-032 FAULTY: WORKER_EXITED dedupe only works one way. emit_exit.py skips when the launcher already wrote the exit, but the SessionEnd hook usually fires first, so most sessions still get two exit events: finos 267 of 319 sessions since 19 Oct, eden 157/177, resolve-os 59/75. Any count of runs or exits is inflated. Costs are unaffected because the hook's event carries no tokens.
2. T-023 FAULTY: "gate at the milestone, not per task" exists only as prose (7 mentions in company-pm.md). No code refuses or warns on a per-task gate launch, which matches the tracker's note that the rule keeps being broken.
3. T-069 NOT-WIRED (backup half): no hook, agent prompt, cron job or LaunchAgent runs `company backup`. Only doctor warns about it (cli.py:1358). The newest backup is from 6 Nov 2026 (company-os), and finos and resolve-os, the two largest logs, have no backup directory.
4. T-008 note: a forged REVIEW_PASSED from an actor that was never launched is still appended and shown as "✓ review by rogue" in `status`. DONE is refused, so self-certification stays closed, but the status view is misleading.

## Results
| ID | Tracker status | Verdict | Check run | Evidence (one line) |
|---|---|---|---|---|
| T-001 | SHIPPED | WORKING | tests + scratch `event TASK_CREATED`/`status`/`report` | events.jsonl created; `status` shows "○ V-1 … PLANNED"; report "0 of 1 work items delivered" |
| T-008 | SHIPPED | WORKING | scratch: forged WORKER_STARTED, then REVIEW_PASSED as `rogue`, then `task advance --to DONE` | WORKER_STARTED: "may only be recorded by the trusted launcher"; DONE refused: "actor 'rogue' has no verified 'code-reviewer' launch record". The append itself is accepted (see finding 4) |
| T-010 | SHIPPED | WORKING | tests; grep; event counts | GATE_NO_VERDICT emitted at worker.py:1071, :1212; 137 events across logs (finos 99, eden 16, trade-ai 16, resolve-os 5, ht 1) |
| T-020 | SHIPPED | WORKING | grep staffing.py / cli.py / worker.py | risk-triggers.yaml:180 sets fast_path max 1 file / 50 lines; cli.py:612 refuses a plan with an unreasoned tier escalation; tier model/effort passed to launch at worker.py:952-961. Only checked when the plan supplies files_touched/diff_lines |
| T-021 | SHIPPED | WORKING | test_packet, test_evidence_diff, test_max_turns; grep | all green; `role_overrides` read at staffing.py:307; max_turns resolved at cli.py:702 and used at :788/:943 |
| T-022 | SHIPPED | WORKING | test_gategroup, test_slots, test_detached; log grep | green; `_gate-group-`/`gate_group` appears in 8 logs (finos 757, resolve-os 259, ht 183, …) |
| T-023 | SHIPPED | FAULTY | grep gategroup/staffing/cli/company-pm.md | no ADR-005 or per-task refusal in tools/ or hooks/; rule lives only in company-pm.md (7 "milestone" hits) |
| T-030 | SHIPPED | WORKING | test_gategroup | `test_two_roles_get_independent_worktrees_for_the_same_group … ok`, `test_group_claim_is_per_role_not_per_group … ok` |
| T-031 | SHIPPED | WORKING | test_taskstate, test_packet; grep packet.py | `test_merged_does_not_downgrade_done … ok`; packet.py:137 `group_token_budget = BASE + 1100*n_tasks`; 3500 base (packet.py:42-60) |
| T-032 | SHIPPED via PR #7 | FAULTY | test grep + run; duplicate-exit count in live logs | All six fixes have tests: SHA (test_eventlog TestStaleGateVerdict), dedupe (test_emit_exit:63), baseline review (test_staffing:19), reaping (test_sessions:81), duplicate staffing (test_staffing:610), join group (test_staffing:358). Batch 1 ran only the first two (green); the other three modules belong to other batches. Dedupe fails in live use (finding 1) |
| T-056 | SHIPPED | WORKING | test_costs, test_costs_aggregation; scratch `costs --json`; live log | green; valid JSON with keys by_task, by_actor, …; latest company-os exits carry tokens (e.g. INSTALL-1 output 22062) |
| T-061 | SHIPPED | WORKING | test_backfill (19), test_cmd_integrate_regression (1) | all ok |
| T-069 | SHIPPED | NOT-WIRED | test_eventlog_durability; grep cli/agents/hooks/settings; crontab | durability tests 31 ok; no automatic `backup` caller; crontab has only check_rea_updates.sh; newest backup is `events-20261106T083239…jsonl` (6 Nov) |
| T-070 | SHIPPED | WORKING | grep integrate.py; test_integrate | integrate.py:57 `paths_outside_ownership`, enforced at :114; `test_out_of_glob_file_blocks_the_merge … ok` |
| T-082 | SHIPPED | WORKING | test_worktrees (28 ok); `cleanup --help`; worktree list | `--dry-run` exists; live repo has 6 worktrees: main, 3 task worktrees, 2 in another session's /tmp (T-208) |
| T-099 | SHIPPED | WORKING | grep; ran `sandbox_settings()` in scratch | code-reviewer → `{'allowLocalBinding': True}`; backend-engineer → None; called from launch path worker.py:942, :1129 |
| T-100 | SHIPPED | WORKING | scratch id-less ESCALATION_RAISED; grep doctor | refused: "requires data.id shaped ESC-<n>"; doctor prints "N local commit(s) not yet pushed" (cli.py:1296); config-drift check at cli.py:1386. Drift is reported, not synced automatically |
| T-118 | SHIPPED (unpushed) | WORKING | grep skip decorators; skip count from run | 4 skip decorators + 7 runtime skipTest calls, each conditional on tmux/ps/ffmpeg/numpy/external; 0 skipped in batch 1's 333 tests; `git branch -r --contains a746ddc` empty, so it is unpushed |
| T-120 | LIVE-UNMERGED | UNVERIFIABLE-OFFLINE | test_plugin_root (11 ok); grep worker.py | code half works: `launch_plugin_root` writes a snapshot under ~/.cache and is called at worker.py:943, :1130; b2ba04c is on HEAD, not on main. Unblocking INSTALL-1 needs a live run |
| T-121 | BUILT-UNMERGED | STATUS-OK | `git branch --contains 0da9bf9`; grep model_reason | only on fix/pm-cost-and-stale-worktrees and feat/gate-services; `model_reason` absent from tools/company |
| T-123 | LIVE-UNMERGED | WORKING | test_gate_services (24 ok); grep; finos log | `project.yaml` listed in risk-triggers.yaml:117 (both copies); finos has 8 GATE_SERVICES_UP, the first at 2026-11-19T14:43:28Z, with `"ok":true` |
| T-207 | KNOWN | STATUS-OK | grep escalations.py | warning at escalations.py:116 "skipped malformed … missing 'id'", printed once per process |
| T-059 | SUPERSEDED | STATUS-OK | `git log -1 0fbd8f4` | "Resolve ESC-009: … root cause was workspace trust"; real fix 5227028 is T-120 |
| T-101 | ABANDONED | STATUS-OK | company-os log seq 635-646 | 12 `"to":"ABANDONED"` events, PENTEST-BATCH-102 … VIDEO-LAUNCH-01 |
| T-122 | SUPERSEDED | STATUS-OK | `git branch --list feat/gate-services` | `+ feat/gate-services` (checked out in a /tmp worktree) |
| T-208 | OPEN | STATUS-OK | `git worktree list` | wt-cost (0da9bf9) and wt-gs (f11e1c3) both under another session's /private/tmp scratchpad |

## Needs a live run
| ID | Run that would settle it | Rough cost |
|---|---|---|
| T-120 | Re-run INSTALL-1 (self-hosted backend-engineer launch on company-os) and confirm no sensitive-file prompt blocks writes | one Tier-2 worker run, about $0.50 (INSTALL-1's last run was $0.496) |
| T-032 (dedupe) | One gate launch, then count WORKER_EXITED per session_id. Live logs already show the duplicates, so this only confirms the ordering | one gate run |

## Out of batch
- test_staffing / test_sessions (batches 3/4): hold the T-032 tests for baseline review, stale-session reaping, duplicate staffing and join-group. Not run here.
- config/staffing.yaml:21: says the PM session model row is "Not read by any code today" (batch 4 staffing).
- feat/gate-services also contains 0da9bf9 (T-121's commit). Worth knowing when that superseded branch is pruned.
