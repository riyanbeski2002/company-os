# Batch 4: PM surface
Reviewed 2026-11-19 on feat/gate-services-hardened @ 82dc3ef. Repo left clean: yes (`git status --porcelain | diff before.txt -` empty).
Tests run: test_onboard test_baseline test_lessons test_quarantine test_goals test_routines test_board test_board_cli test_sessions test_cli_json_contract test_escalations test_escalate_list test_staffing test_teams → 337/0/1 (338 run; skipped: `test_goals.TestRealLogReplaysUnchanged.test_no_goal_views_and_rebuild_verify_passes`, "this log has started recording goals").

## Top findings
1. T-009 FAULTY: `governance-mechanism` lists only 5 files under `tools/company/` (worker, staffing, cli, taskstate, eventlog), so `tools/company/integrate.py` (merge-on-green), `routines.py` and `agents/company-pm.md` get `['review']` only, with no security gate.
2. T-071 NOT-WIRED: routines define/list/due work, but nothing fires them. crontab has one company-os line (`check_rea_updates.sh`), not `routine fire`. There's no LaunchAgent and no hook, and 0 ROUTINE events exist across all logs. The PM prompt (`company-pm.md:410-412`) assumes a cron/launchd job that was never installed.
3. T-057 FAULTY (low confidence): the downgrade only covers content/copy/landing/locales/i18n paths. A CSS-only change (`src/styles/login.css`) or a markdown-only change (`docs/auth.md`) with "auth" in the request still forces `security`.
4. T-078 WORKING but unused: board round-trip works and `company-pm.md:371` tells the PM to use it, but there are 0 BOARD_NOTE events across all logs.
5. T-064 WORKING but barely used: the goal round-trip works, but there is 1 GOAL_LINKED event across all logs. The tracker's "barely used" is accurate.

## Results
| ID | Tracker status | Verdict | Check run | Evidence (one line) |
|---|---|---|---|---|
| T-002 | SHIPPED | WORKING | tests; scratch `company onboard`, `company doctor` | onboard exit 1, `"stopped_at": "baseline"` + "no verify command"; doctor exit 1, naming real problems (verify command, no backup, dirty tree) |
| T-005 | SHIPPED | WORKING | test_lessons; scratch record + list; PM grep | `"id": "LESSON-1"` round-trip; `company-pm.md:622,627` say when to record/read; 649 LESSON_RECORDED across logs |
| T-007 | SHIPPED | WORKING | PM grep; `company --help` | `company-pm.md:534 ## Do your own unblocking` names doctor/detect --write/baseline, which all exist in `--help` |
| T-009 | SHIPPED | FAULTY | test_staffing; `company gates --paths …`; diff config copies | hooks/guard_paths.py and tools/company/worker.py give `['review','security']`, but tools/company/integrate.py gives `['review'] []`. Config copies are identical. |
| T-012 | SHIPPED | WORKING | test_sessions; scratch announce/list/ping | list shows both actors and their `doing`; ping fails `can't find pane: s-a` (tmux-only fallback, no pane in scratch); `state/sessions` dirs present in 7 repos |
| T-057 | SHIPPED | FAULTY (low confidence) | test_staffing; `company gates` | `src/landing/hero.tsx` + auth gives `['review']`, auth downgraded. `src/styles/login.css` + auth gives `['review','qa','security']`. |
| T-064 | SHIPPED | WORKING | test_goals, test_quarantine; scratch define/link/assess/tree | tree: `G-003 key_result … 1 open of 1 \| outcome achieved`; `company-pm.md:471-473` says to set plan spec `goal` |
| T-065 | SHIPPED | WORKING | scratch lesson then `company plan` | `matching_lessons: [{"lesson":"LESSON-1","new_task":"W-1","overlap":1.0,…}]` |
| T-066 | SHIPPED | WORKING | test_cli_json_contract; 9 commands piped into json.tool | status --json, costs, harnesses, goal tree --json, lesson, session list, board read, `escalate --list all` all rc 0. `report` is text-only by the contract doc (`cli-json-contract.md:153`). |
| T-071 | SHIPPED | NOT-WIRED | test_routines; scratch define/list/due; crontab/LaunchAgents/hooks | `due: [{"routine":"R-001","slot":"…16:39Z"}]`; no `routine fire` in crontab, no LaunchAgent, 0 hook refs |
| T-072 | SHIPPED | WORKING | test_lessons; `lesson --search widget`; plan | search returns LESSON-1 with `source_ref`; plan returns `matching_capabilities: [{"name":"explainer-video","overlap_score":5…}]` |
| T-078 | SHIPPED | WORKING | test_board, test_board_cli; scratch note + read; agents grep | read returns `"content": "index lives in db/idx"`; referenced in company-pm.md (8), frontend-engineer.md (3); 0 BOARD_NOTE in logs |
| T-100 | SHIPPED | WORKING | test_escalations, test_escalate_list; raw id-less event | `error: ESCALATION_RAISED requires data.id shaped ESC-<n>`, rc=1 |
| T-058 | SHIPPED | STATUS-OK | `git show --stat 4a31c4a` | "Audit all 27 open advisory findings…", 9 files, +187 |
| T-111 | PARTIAL | STATUS-OK | `git -C …/INSTALL-1 diff --cached --stat` | 4 staged files (get.sh, tests, merge_opencode_config.py, ready_check.sh), 326 insertions, uncommitted |
| T-150 | PARTIAL | STATUS-OK | `company --help \| grep -ci tick` | 0 |
| T-151 | PARTIAL | STATUS-OK | `ls .company/decisions` | 6 ADRs (001–006); no `decision` verb in `--help` |
| T-154 | PARTIAL | STATUS-OK | grep escalations.py | only `blocking: bool = True` (escalations.py:42); no urgency |
| T-157 | PARTIAL | STATUS-OK | last ADVISORY_FINDING across logs | `2026-10-29T13:33:36Z` |
| T-201 | OPEN | STATUS-OK | event log grep | ESC-001 raised 2026-08-16, 0 resolved |
| T-202 | OPEN | STATUS-OK | event log grep | ESC-002 raised 2026-08-16, 0 resolved |
| T-203 | OPEN | STATUS-OK | event log grep | ESC-005 raised 2026-09-19, 0 resolved |
| T-205 | OPEN | STATUS-OK | head ESC-015.md | `**Status**: open` |
| T-206 | OPEN | STATUS-OK | head ESC-016.md; merge-base | `**Status**: open ⛔ blocking`; 6dd0f00 is still an ancestor of HEAD (rc=0) |
| T-067 | ABANDONED | STATUS-OK | ls web/server dirs, grep http frameworks | nothing built |
| T-068 | ABANDONED | STATUS-OK | `ls teams/` | only README.md, web-app.yaml |
| T-110 | PLANNED | STATUS-OK | `ls tools/install get.sh` (main tree) | neither exists outside the INSTALL-1 worktree |
| T-112 | PLANNED | STATUS-OK | `git -C …/PLATFORM-2 status --short` | 0 changes |
| T-113 | ABANDONED | STATUS-OK | `git -C …/OPENCODE-GUARD-3 status --short` | 0 changes |
| T-114 | PLANNED | STATUS-OK | `company --help \| grep -w code` | only match is the "code review" help text; no `code` verb |
| T-115 | ABANDONED | STATUS-OK | grep litellm in tools/config | only capability-catalog entries, no proxy |
| T-116 | ABANDONED | STATUS-OK | grep ollama in tools/config | no local-tier code |
| T-117 | PLANNED | STATUS-OK | `grep -i 'get.sh\|opencode' README.md` | no match |
| T-124 | IN PROGRESS | STATUS-OK | git status | `?? docs/FIRST-PRINCIPLES-REVIEW.md` |
| T-125 | IN PROGRESS | STATUS-OK | git status | `?? docs/MASTER-TRACKER.md` |
| T-152 | PLANNED | STATUS-OK | `grep -rni truthgraph tools hooks \| wc -l` | 0 |
| T-153 | PLANNED | STATUS-OK | `company status --help` | no cross-repo option |
| T-155 | PARTIAL | STATUS-OK | see T-071 | routines built, nothing fires them |
| T-156 | PLANNED | STATUS-OK | grep "contradict" tools/company | 0 |
| T-158 | PLANNED | STATUS-OK | grep tier-inflation tools/config | 0 |
| T-159 | PLANNED | STATUS-OK | `grep -ni permission tools/company/cli.py` | no match |

## Needs a live run
| ID | Run that would settle it | Rough cost |
|---|---|---|
| T-012 | `company session ping` against a real peer Claude session in a tmux pane (SendMessage path) | 2 live sessions, small |
| T-071 | Install the cron/launchd `company routine fire --due` job and confirm it plans a task | 1 planned task; worker cost only if staffed |

## Out of batch
- `company report` writes a file as a side effect (documented in `doc/integrations/cli-json-contract.md:174`). Not judged here.
- The ADVISORY_FINDING log stops on 2026-10-29, so the advisors (batch 3/2 area) haven't run since.
