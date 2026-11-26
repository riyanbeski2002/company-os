# Stream B: in-repo design docs, roadmaps and plans vs. the code

Repo: /Users/User/dev/company-os. Checked out: `feat/gate-services-hardened` (main `a746ddc` + 5227028, b2ba04c, 6dd0f00, 82dc3ef). Checked 2026-11-19.

**How this was verified.** For each planned item I grepped `tools/company/`, `hooks/` and `config/`, and checked the git log on main and on every local branch. I then ran the feature tests listed below: 400 tests, `OK (skipped=1)`, 61s. "Used?" counts events across all 12 `/Users/User/dev/*/.company/events/events.jsonl` (25,970 lines) with a stdlib aggregator. `company harnesses` was also run live; it makes no model calls.

Tests run: test_worktrees, test_adapters, test_codex_adapter, test_policy, test_guard_shim, test_harness, test_harnesses, test_providers, test_consult, test_board, test_board_cli, test_routines, test_goals, test_gate_services, test_capability_map, test_hook_guards.

**Harness usage across every log.** WORKER_STARTED `data.harness` values:
- `claude`: 771
- missing (launches before the harness field existed): 1,777
- `codex`: **2**, both a company-os `cfo-advisor` on 2026-10-19
- `agy`, `opencode`, `gemini`: **0**

`data.provider`: `native` 472, missing 2,078, any other provider **0**. `data.guards`: `claude-plugin` 482, missing 2,068, `shim` **0** (the codex M5 run was in a scratch fixture outside ~/dev).

---

## 1. Harness-agnostic redesign: docs/HARNESS-AGNOSTIC-MIGRATION.md (Architecture Directive V2, 2026-10-30)

| Item | Source (doc + section) | Status | Code evidence (file:line / commit) | Used? | Notes |
|---|---|---|---|---|---|
| M0: safe worktree lifecycle W1–W8, `WORKTREE_*` events, `company cleanup` | §4.3, §5 M0 | SHIPPED | `tools/company/worktrees.py`; `eventlog.py:95`; `cli.py:2322 cmd_cleanup`; `131b7b5`; tests/test_worktrees.py | **Yes, heavily.** WORKTREE_REMOVED 496 (trigger: manual 377, rebuild 35, gate_verdict 32, ABANDONED 28, MERGED 17, DONE 7); WORKTREE_CREATED 174; CLEANUP_BLOCKED 8 | W3 tmux pane-cwd check is built (`worktrees.py:178-193`). |
| M0 follow-up: "landed" worktrees (IMPLEMENTATION_READY, HEAD already in default branch) removable; `staff` spawns a detached cleanup | not in a doc (commit message) | BUILT-UNMERGED | `0da9bf9` on `fix/pm-cost-and-stale-worktrees` and `feat/gate-services`; not an ancestor of HEAD | No | Motivated by finos: 377 worktrees, about 43 GB, swept by hand on 2026-11-18. |
| M1: per-harness output adapters, normalized result | §4.1, §5 M1 | SHIPPED | `tools/company/adapters/{__init__,claude,codex,agy}.py`, `adapters/__init__.py:43 parse`; `8e065ea`; test_adapters, test_codex_adapter | Yes (claude path, every run since 2026-10-30) | Built as a `parse()` function per format, not the full `Adapter` class (`detect`/`capabilities`/`build_launch`/`resume_argv`). `resume_argv` doesn't exist. |
| M1: `NormalizedResult` carries `harness_version`, `provider`, `model`; WORKER_STARTED carries `harness_version` | §4.1, §4.2 | PARTIAL | WORKER_STARTED has `harness`/`provider`/`model`/`guards`; `grep harness_version tools/company` finds nothing | `harness` and `provider` seen in events | `harness_version` is missing everywhere. |
| M1: codex `--output-schema` wired into the argv | §3 codex row, §5 M1 | PLANNED | `adapters/codex.py:58` and `harness.yaml:115,144` say "not yet wired" | No | Live-verified 2026-10-31, never wired. |
| M2: neutral policy core plus shims (`hooks/policy.py`, `hooks/guard.py codex\|agy`) | §4.6 H1, "As built (M2)" | SHIPPED | `hooks/policy.py:31,107,264`; `hooks/guard.py`; `3f64704`; test_policy, test_guard_shim | Policy: yes, via Claude shims (OWNERSHIP_BLOCKED 420, BRANCH_GUARD_BLOCKED 1,243, SECRET_READ_BLOCKED 31; last 2026-11-19). The codex/agy shim fired only in live smoke tests in throwaway repos. | |
| M2: H3, no launch without a guard mode (`require_guards`) | §4.6 H3 | SHIPPED | `harness.py:111 require_guards`, `worker.py:1250 _guarded_spec` | Yes: `guards: claude-plugin` on 482 starts | |
| M2: tool names mapped to neutral capabilities (`read`/`search`/`edit`/`shell`/`web`), fail-closed in agent frontmatter | §3 "ROLE_TOOLS + agents frontmatter" | PARTIAL | Only `hooks/guard.py:82-83` maps `$COMPANY_ALLOWED_TOOLS` to read/shell for shim harnesses. `worker.py:146 ROLE_TOOLS` and `agents/*.md` still use Claude names. | n/a | The goal (a read-only role can't write under a shim) is met. The neutral vocabulary isn't. |
| M2: OS sandbox as a neutral policy each adapter renders | §3 `sandbox_settings()` | PARTIAL | `worker.py:318 sandbox_settings` is still the Claude `--settings` schema. codex uses `self_sandboxed: true` with its own `-c sandbox_mode`. | claude: yes | No neutral form. |
| M3: `company harnesses [--check]`, version-stamped capability catalogue for claude/codex/agy/opencode | §2, §5 M3 | SHIPPED | `tools/company/harnesses.py`, `cli.py:2296,2853`; `config/harness.yaml`; `335fe6e`, `f33bcef`; test_harnesses | Yes. Run live today: claude 2.1.328 **drifted** from verified 2.1.316 (`problems` lists it); codex 0.163.0 launchable (shim); agy and opencode not launchable | |
| M3: `company harnesses --smoke <name>` (live guard smoke test) | §4.6 "Automated" | SHIPPED | `cli.py:2856`; `da7032c` | Run by hand on 2026-10-31 (codex and claude passed), per tasks/todo.md:600-638. Not visible in ~/dev logs: it uses temp repos. | Re-verify is overdue for claude 2.1.328. |
| M3: codex harness launchable (guards: shim, `guards_verified`) | §4.6 "Current state" | SHIPPED | `harness.yaml` codex: `guards_verified: "2026-10-31 codex-cli 0.163.0"` | 2 WORKER_STARTED (2026-10-19, before the guards existed) plus the M5 run1 fixture | Staffed to no role (`roles: {}`). |
| M3: codex workers can commit (gitdir writable under `workspace-write`) | tasks/todo.md M5 run1 "Found" | PLANNED | No writable-roots change in `harness.yaml` | n/a | Open: the PM had to commit for codex. |
| M3: agy adapter | §2, M3 | PARTIAL, parked | `adapters/agy.py`; catalogued in harness.yaml with no `command`; `9e7e6be` "Park agy" | 0 launches | Blocked on an OS sandbox (the shell can write to $HOME and /tmp) and on stdin delivery (stream-json only). |
| M3: opencode adapter | §2, M3 | PLANNED (catalogued only) | harness.yaml `opencode` has no `command` and no adapter module | 0 | No blocking hook found on 2.2.2. The daemon snapshotted $HOME. The OPENCODE-GUARD-3 task is blocked (see §6). |
| gemini CLI adapter | §2 "gemini 0.32.1 installed... adapter-ready later" | PLANNED | Not in harness.yaml; `gemini` is on PATH | 0 | |
| §4.4 canonical source → generated per-harness config, materialized inside the worktree (`.agents/` for agy) | §4.4 | PLANNED | No `.agents/` or "generated-from" code in tools/company. codex gets its hook via `-c` argv instead. | n/a | Personas for non-native harnesses are still frontmatter-stripped and prepended (`harness.load_persona`). |
| §4.2 `doc/EVENTS.md` alias table plus optional event `v` field | §4.2 | PLANNED | `doc/EVENTS.md` doesn't exist; there's no `v` in `eventlog.py` | n/a | |
| Rollback ledger for partial launches | §3 PORT row | PLANNED | No rollback or ledger in `worker.py` | n/a | |
| `staffing.yaml` abstract model classes (`high`/`standard`/`economy`) plus `models.yaml` | §3 staffing row | PLANNED | `config/models.yaml` doesn't exist; staffing.yaml still uses `sonnet`/`opus` | n/a | BYO-MODEL.md separately says staying in Claude vocabulary is "on purpose", so the docs disagree. |
| Model by workload (`tier2_retry` row: opus once a gate has failed) | not in a doc (commit 0da9bf9) | BUILT-UNMERGED | `0da9bf9`; `grep tier2_retry config/staffing.yaml` = 0 on HEAD | WORKER_STARTED `model_reason` is never set (0/2,550) | |
| M4: BYO-key providers (`providers.yaml`, `key_ref`, redaction, classification gate) | §4.5 "As built (M4)" | SHIPPED | `tools/company/providers.py`, `config/providers.yaml`; `32fd814`; test_providers | **Never used with a real provider.** `provider: native` 472, others 0; `providers: {}` | |
| M4: keychain lookup; codex provider wiring; live third-party-key run | §4.5 "Not done" | PLANNED | No keychain code; `provider_env` only on claude | 0 | |
| M5 part 1: `company consult` (Tier-1 judgment without Claude's Agent tool) | tasks/todo.md M5 items 1–4 | SHIPPED | `cli.py:1606 cmd_consult`, `worker.py:1324 launch_readonly`; `9564b80`; test_consult | Yes: 16 `*-consult-*` WORKER_STARTED (for example company-os, 2026-11-10) | |
| M5: PM persona drives work only through `company` verbs | §3 company-pm row, M5 item 2–3 | SHIPPED (doc and persona) | `agents/company-pm.md` rewritten in `9564b80` | Indirectly | Never exercised with a non-Claude PM. |
| M5 run 1: mixed workforce (PM claude, backend codex, gates claude) | §5 M5 | SHIPPED, run once | tasks/todo.md:704-716: "Run 1 (live, 2026-11-01): all 7 acceptance checks PASS" | Once, in a scratch fixture (no ~/dev log) | Guards weren't exercised. |
| M5 run 2: PM on codex; acceptance; "As built (M5)" docs | §5 M5, todo items 6–8 | PLANNED | No m5_run2 result, no "As built (M5)" section | No | |
| Route `docker/untrusted-review` through adapters | §3 DEFER row | PLANNED (deferred) | `docker/untrusted-review/entrypoint.sh:72` still hardcodes `claude -p` | n/a | |
| `company workers --attach` tmux view | §3 DEFER | PLANNED (deferred) | Not in the CLI | n/a | |
| Model routing by cost/budget, provider failover, leases, multi-repo | §3 DEFER "to V2" | PLANNED | none | n/a | |
| Vendor-independence work as a whole | docs/FIRST-PRINCIPLES-REVIEW.md Part 2-I (untracked, 2026-11-19) | Recommended **freeze** (proposal) | n/a | n/a | It recommends keeping `consult` and the normalized result and building nothing further until a trigger exists. |

## 2. Bring-your-own model, free/cheap CLIs: doc/BYO-MODEL.md, the installer plan, the ESC-010 "free tier"

| Item | Source (doc + section) | Status | Code evidence (file:line / commit) | Used? | Notes |
|---|---|---|---|---|---|
| Harness seam (`harness.py` plus `harness.yaml` roles map) | BYO-MODEL intro, "harness.yaml fields" | SHIPPED | `tools/company/harness.py`, `aa5a0eb`; test_harness `TestClaudeHarnessIsUnchanged` | Yes (all launches) | |
| Contract pt 2: `output:` formats claude-json, codex-jsonl, agy-json | "The contract" §2 | SHIPPED | `adapters/*.py` | claude-json yes; codex-jsonl 2 runs plus the fixture; agy-json 0 | |
| Contract pt 4: "never push", with a static scanner | "The contract" §4 | PARTIAL | `hooks/policy.py:179-182` blocks force-push and ref deletion only. A plain `git push` isn't blocked by policy; codex has `network_access=false`. There's no scanner. | n/a | The doc itself admits "no scanner yet". |
| `refuse_project_paths` (`.codex/` refusal) | "Guards" | SHIPPED | `harness.py:135 check_workdir`; `da7032c` | n/a | |
| codex as the second real harness | "Worked example: codex" | SHIPPED, not staffed | harness.yaml `codex`; `82f23a9` | 2 runs (2026-10-19) | `model_flag` is deliberately unset; the account model catalog is unconfirmed. |
| Free tier: one-line `get.sh` installer, choose Claude/Codex/Free (opencode with key-free models) | tasks/todo.md "One-line install" (2026-11-10, `82135e6`), ESC-010 B / ESC-011 | PARTIAL, uncommitted, blocked | Task INSTALL-1: `get.sh`, `tools/install/merge_opencode_config.py`, `tools/install/ready_check.sh` and `tests/test_install_helpers.py` are **staged but uncommitted** in worktree `.company/worktrees/INSTALL-1` (branch `task/1-…` has no commits beyond main). `install.sh` on HEAD has no `--assistant`/opencode. | INSTALL-1: 1 worker run, TEST_RUN exit 1 (6 failures), TASK_BLOCKED 2026-11-10 (Claude 2.1.322 "sensitive file" write refusal, ESC-009) | This is the "free/payless CLI coding" item, and it isn't delivered. |
| Company OS runs as orchestrator on the platform chosen at install | task PLATFORM-2 (2026-11-10) | PLANNED | Branch `task/2-…` has no commits; the worktree is empty | DEPENDENCY_WAITING on INSTALL-1 | |
| Live-verify opencode 2.2.2 as a guarded harness (`--standalone`, plugin hook) | task OPENCODE-GUARD-3; harness.yaml opencode comments | PLANNED (attempted, blocked) | Branch `task/3-…` has no commits | 1 worker run, TASK_BLOCKED (no model credential and no port binding in the sandbox) | |
| `company code` wrapper (`--standalone`, refuses $HOME) | todo "One-line install" step 4 | PLANNED | Not in the CLI | 0 | |

## 3. NORTH_STAR.md roadmap and "What must always be true"

| Item | Source (doc + section) | Status | Code evidence (file:line / commit) | Used? | Notes |
|---|---|---|---|---|---|
| V1: event log, Evidence Rule, ownership enforcement, headless workers, contract-first, gates, integrate on green, report | V1 "(done)" | SHIPPED | `eventlog.py`, `taskstate.py`, `hooks/guard_paths.py`, `worker.py`, `integrate.py` | Yes: MERGED 551, CONTRACT_PUBLISHED 150, REVIEW_PASSED 862 | |
| V2: detect, baseline, doctor, escalations, tmux gallery, concurrency budget, detached workers, costs, one-command install | V2 "(current)" | SHIPPED | `cli.py:1170,1199,1235,1915,2266`; `slots.py`; `install.sh` | Yes: BASELINE_RECORDED 135, ESCALATION_RAISED 519, gallery.sh in 4 repos | |
| V3: PM polls its own detached workers and drives fix→review→integrate to completion | V3 | PARTIAL | `agents/company-pm.md:608` ("poll `company status`") is prose only. finos has hand-rolled `state/poller/gate-poller.sh` and night-run scripts. There's no `company tick`. | Partly, through ad-hoc scripts | FIRST-PRINCIPLES #5 proposes `company tick` on launchd. |
| V3: ADRs so settled architecture isn't re-derived | V3 | PARTIAL | 6 hand-written ADRs in `.company/decisions/` (tracked). There's no `company decision` CLI. | ADRs exist; DECISION_MADE 1 (growfin) | |
| V3: TruthGraph as the cross-project memory Company OS writes to | V3 | PLANNED | `grep -ri truthgraph tools agents hooks config` = 0 | No | |
| V4: one `company status` across every repo | V4 | PLANNED | cli-json-contract.md: "There is no multi-repo command" | No | |
| V4: escalations queued by urgency | V4 | PARTIAL | Only the `blocking` flag sorts first (`escalations.py`); there's no urgency field | n/a | |
| V4: standing work (dependency upgrades, security sweeps) without being asked | V4 | PARTIAL | `company routine` built (`1762334`, `cli.py:2147-2197`, test_routines), but there's no scheduler to fire it. Only `tools/check_rea_updates.sh` runs on cron. | **Never used**: ROUTINE_DEFINED/FIRED = 0 in all logs | |
| V5: proposes work unprompted (no tests, contradicting an ADR) | V5 | PLANNED | No contradiction detection; `company advise` runs only when invoked | ADVISORY_FINDING 89, last on **2026-10-29** | |
| Advisors (CTO/CISO/CFO/COO) "run unprompted" | "The CEO is not all-knowing" | PARTIAL | `advise.py:28 OFFICERS`, `cli.py:1533`; there's no trigger or schedule | Yes until 2026-10-29, none since | The "unprompted" claim is false: they need a manual `company advise`. |
| Always-true #1–#4, #7, #10 (events are truth, no self-certification, evidence, table-driven gates, survive session death, never lower the bar) | "What must always be true" | SHIPPED | taskstate Evidence Rule, `risk-triggers.yaml`, `rebuild --verify`, baseline | Yes | |
| Always-true #5: a hook blocks writes outside a task's globs | same | SHIPPED (worker-only) | `hooks/guard_paths.py` plus the merge-time check `integrate.paths_outside_ownership` | OWNERSHIP_BLOCKED 420 | |
| Always-true #9: no advisor may recommend saving cost by checking less | same | PARTIAL | Agent prompt only; the CLI checks evidence, not this rule | n/a | |

## 4. README.md

| Item | Source (doc + section) | Status | Code evidence (file:line / commit) | Used? | Notes |
|---|---|---|---|---|---|
| "Not built yet: Tier-1 as true subagents" | Not built yet | SUPERSEDED / PARTIAL | `company consult` (`9564b80`) and `launch_readonly` give a cheap headless Tier-1 path. Interactive PMs still use `Agent`. | consult 16 | |
| "Not built yet: `company decision` for ADRs" | Not built yet | PLANNED (claim still true) | No `decision` subcommand in `cli.py` | n/a | |
| "Not built yet: Escalation CLI… nothing writes to it yet" | Not built yet | SHIPPED (**doc false**) | `cli.py:1915 cmd_escalate`, `:1954 cmd_resolve`; `escalations.py` | ESCALATION_RAISED 519, RESOLVED 454 | The same README documents `company escalate` in its Commands table. |
| Efficiency addendum v1 (D9 fast path, D10 risk-based review, D11 model/effort per tier) | "Efficiency addendum (v1)"; ADR-001 | SHIPPED | `6f2fea7`; `staffing.py` `fast_path`/`reconcile`; `config/staffing.yaml`; `quality-gates.yaml` `baseline_gates: []` | Yes (every staffing run) | |
| Bash containment: OS sandbox plus ownership check at merge | "Bash containment" | SHIPPED | `worker.py:309,318`; `d853ebc` | Yes | Open (the README says so): a worker can append raw lines to events.jsonl. |
| Guards fire in every session, not only workers | "Fixed: the guards…" | SHIPPED | `ec`-donation commit; test_hook_guards | BRANCH_GUARD_BLOCKED includes PM sessions | |
| Layout: "agents/ 13 roles"; `hooks/` = 3 scripts; `tools/company/` module list | Layout | Stale | 15 agents exist (plus pen_test, video-editor). hooks also has guard_secrets.py, guard.py, policy.py. tools/company has about 31 modules plus adapters/. | n/a | |
| CI: `.github/workflows/tests.yml`; pre-commit hook | Tests | (not checked in depth) | `tools/git-hooks` exists | n/a | |

## 5. Hooks (hooks/, hooks/hooks.json)

| Item | Source (doc + section) | Status | Code evidence (file:line / commit) | Used? | Notes |
|---|---|---|---|---|---|
| `guard_paths.py`: PreToolUse Write/Edit/NotebookEdit/MultiEdit, ownership (worker-only) | hooks.json; README | SHIPPED, wired | Plugin `hooks/hooks.json` **and** `~/.claude/settings.json` (install.sh:103) | OWNERSHIP_BLOCKED 420 | Workers now use `--setting-sources project,local`, so the guards fire once (`4a0265b`). |
| `protect_branches.py`: PreToolUse Bash, force-push, protected checkout, destructive deletes, worktree escape | same | SHIPPED, wired | install.sh:104; `policy.py:264 check_command` | BRANCH_GUARD_BLOCKED 1,243 | |
| `guard_secrets.py`: PreToolUse Read/Grep, secret reads | same | SHIPPED, wired | install.sh:105; `policy.py:107` | SECRET_READ_BLOCKED 31 | Bash `cat .env` is covered by `check_command`. |
| `emit_exit.py`: SessionEnd → WORKER_EXITED | same | SHIPPED, wired | install.sh:106; test_emit_exit | WORKER_EXITED 6,439 | |
| `policy.py`: neutral policy core | migration M2 | SHIPPED | not a hook itself; imported by the shims | yes | |
| `guard.py <codex\|agy>`: non-Claude shim | migration M2 | SHIPPED; wired only for codex | `harness.yaml` codex `-c hooks.PreToolUse=… guard.py codex`; agy isn't wired (parked) | Smoke tests only | |

## 6. ADRs (.company/decisions/, tracked in git) and D-numbered decisions

| Item | Source (doc + section) | Status | Code evidence (file:line / commit) | Used? | Notes |
|---|---|---|---|---|---|
| ADR-001 D9/D10/D11 | ADR-001 | SHIPPED | `6f2fea7` | yes | |
| ADR-002: governance-mechanism trigger extended; dependency-manifest trigger; `cmd_plan` refuses an unreasoned tier escalation; diff summary in gate packets; PM `maxTurns` | ADR-002 "acted on" | SHIPPED | `risk-triggers.yaml`, `packet.render(diff_summary)`, `--allow-tier-escalation` | yes | |
| ADR-002: scope workers' `~/.claude/settings.json` permissions | ADR-002 "not acted on" | SHIPPED later | harness.yaml claude `--setting-sources project,local` plus the per-launch sandbox `--settings` (`4a0265b`, `d853ebc`) | yes | The ADR still lists it as not done. |
| ADR-002: gate-tier-inflation visibility; move security-reviewer incident lessons into a skill | ADR-002 "queued" | PLANNED | No code; `agents/security-reviewer.md` is 115 lines; there's no security-lessons skill | n/a | |
| ADR-003: grouped gating (`gate-group`) | ADR-003 | SHIPPED | `gategroup.py`, `cli.py:861` | 291 gate-group WORKER_STARTED | |
| ADR-004: role_overrides/maxTurns gate cost cuts | ADR-004 | SHIPPED | `staffing.yaml`, agents frontmatter | yes | |
| ADR-005: gate at the milestone/PR, code-reviewer runs `/code-review low` | ADR-005 | SHIPPED | `agents/code-reviewer.md` | yes | |
| ADR-006: goal hierarchy (goal CLI, 4 events, budgets per goal) | ADR-006 | SHIPPED | `goals.py`, `cli.py:2038-2128`; `3952648`; test_goals | **Barely**: GOAL_DEFINED 19 (3 repos), GOAL_LINKED 1, OUTCOME_ASSESSED 1, GOAL_CLOSED 0; finos 0 | The ADR header still says "proposed — design only". |
| Per-role/per-task budget attribution in budgets.yaml | tasks/todo.md Phase 2 (deferred to ADR-006 Phase 3) | PLANNED | Nothing in `config/budgets.yaml` | n/a | |

## 7. KNOWN_GAPS.md, KNOWN_ISSUES.md, doc/CAPABILITY-ROUTER-FIXES.md

| Item | Source (doc + section) | Status | Code evidence (file:line / commit) | Used? | Notes |
|---|---|---|---|---|---|
| KNOWN_GAPS #1–#6: router wiring (video-editor, REA, fallback rule, video toolset, audio gate, legal_review), `confirm: true` | KNOWN_GAPS #1–6 | SHIPPED | `cd6d015`; `playbooks.yaml:280,296,313`; `capability_router.py:25`; test_capability_map `KnownGapsClosedTest`, `EveryAgentIsReachableTest` | CAPABILITY_LOADED 81 (mostly "you know it"); ROUTE_OUTCOME **0** | Entries #1–#4 still carry "Fix (not yet applied)" headings under "Status: Fixed". |
| KNOWN_GAPS #7: coordination board (`BOARD_NOTE`, `company board`) | KNOWN_GAPS #7 | SHIPPED | `board.py`, `cli.py:1859-1887`; `b5de323`; test_board(_cli) | **Never used**: BOARD_NOTE 0 | FIRST-PRINCIPLES #10 proposes freezing it. |
| KNOWN_GAPS #8: worktree lifecycle | KNOWN_GAPS #8 | SHIPPED | see M0 | yes | |
| Route-outcome feedback loop (`capability outcome(s)`) | `cd6d015` | SHIPPED | `cli.py:1819,1837` | **Never used**: ROUTE_OUTCOME 0 | |
| KNOWN_ISSUES #1–#3 (zero tokens, quadruple implementation, silent gate exit) | KNOWN_ISSUES | SHIPPED | `0dfb3e8`, `baf0d74`, `bb3c688`, `31c1462`; test_launch_regressions | GATE_NO_VERDICT 137; TOKENS_BACKFILLED 1 | |
| Capability router Findings 1–5 plus rounds 2–12 | CAPABILITY-ROUTER-FIXES | SHIPPED | `capability_router.py:105 _signals`, `:111 _when_match`, `:143 RISK_GATES`, `:259 _risk_gates`; `8b14ab6`; 98 tests in test_capability_map | via `capability explain/prepare` | |

## 8. Smaller docs: GOAL, AGENT-PERMISSIONS, UNTRUSTED-REVIEW, integrations, AGENT-ROSTER

| Item | Source (doc + section) | Status | Code evidence (file:line / commit) | Used? | Notes |
|---|---|---|---|---|---|
| CLI JSON contract for cmd-center (`--json` everywhere, `progress_pct`) | doc/integrations/cli-json-contract.md | SHIPPED | test_cli_json_contract | Consumer: cmd-center (separate repo) | It fixes 2 of todo Phase 5's 3 "not fixed" findings (progress_pct, uniform `--json`). |
| Untrusted-review container | doc/UNTRUSTED-REVIEW.md | SHIPPED (standalone) | `docker/untrusted-review/`, `82f23a9` | Pipeline proven with a stub `claude`; **a real model run was never done** | Not wired into the event log, by design. |
| AGENT-PERMISSIONS: script that diffs the table against `agents/*.md` and `ROLE_TOOLS` and fails `doctor` | doc/AGENT-PERMISSIONS.md "Exceptions" | PLANNED | No such check in `cmd_doctor` | n/a | |
| AGENT-PERMISSIONS table vs. `ROLE_TOOLS` | doc/AGENT-PERMISSIONS.md | Accurate on spot-check | `worker.py:146-153` matches the table's 6 headless roles | n/a | |
| Team bundles (`company team show`) | AGENT-ROSTER / `82f23a9` | SHIPPED | `teams.py`, `teams/web-app.yaml`; test_teams | Unknown (read-only, emits no event) | |
| finance/legal/product-designer end-to-end through the evidence loop | tasks/todo.md Phase 5 "not done" | PLANNED | n/a | 0 task events for these roles | |
| GOAL.md "not vendor-exclusive by design" | doc/GOAL.md | PARTIAL | Seam exists, but every production run is claude | claude only | |

---

## (a) Planned and not built

**Harness-agnostic / free CLI:**
- M5 run 2 (the PM on codex) and the M5 acceptance write-up.
- codex `--output-schema` wiring.
- codex workers can't commit: the gitdir isn't writable.
- codex provider wiring and keychain lookup.
- A live third-party-key run. Providers have never been used.
- agy is parked: no sandbox, no stdin delivery.
- opencode is catalogued only: no blocking hook, and the $HOME-snapshot daemon is unresolved.
- gemini has no entry at all.
- §4.4 generated per-harness config.
- `doc/EVENTS.md` and the event `v` field.
- Rollback ledger.
- Abstract model classes and `models.yaml`.
- `harness_version` in events.
- `company workers --attach`.
- untrusted-review through adapters.
- Cost-based routing and failover.

**The free tier:**
- INSTALL-1 (`get.sh`, `--assistant`, opencode free models): half-written, uncommitted and blocked in its worktree.
- PLATFORM-2: nothing.
- OPENCODE-GUARD-3: blocked.
- `company code` wrapper.

**Roadmap:**
- V3: TruthGraph integration, a PM driver loop (`company tick`), and `company decision`.
- V4: cross-repo status and urgency queueing. Routines are built but never fired.
- V5: unprompted proposals, ADR-contradiction detection, scheduled advisors.

**Built but never used:**
- board (0)
- routines (0)
- route outcomes (0)
- non-native providers (0)
- goals: near zero (19 defines, 1 link, 1 assessment)

**Other:**
- AGENT-PERMISSIONS drift check in `doctor`.
- A "never push" scanner, or blocking plain `git push` in policy.
- ADR-002 queued items: gate-tier-inflation visibility, and a security-reviewer lessons skill.
- Per-role/per-task budget attribution.

**Built on another branch, not live:**
- `0da9bf9`: `tier2_retry` (opus on rebuild), cleanup of "landed" worktrees, and `staff` auto-spawning cleanup. It's on `fix/pm-cost-and-stale-worktrees` and `feat/gate-services`, but not in HEAD. The hardened branch rewrote only the gate-services half.
- The pen-test-* branches have unmerged commits (outside this stream).

## (b) Doc claims that are now false

- **README "Not built yet: Escalation CLI… nothing writes to it yet"** is false. `company escalate`/`resolve` exist (`cli.py:1915,1954`), with 519 raised and 454 resolved.
- **README "Not built yet: Tier-1 as true subagents"** is outdated. `company consult` exists and has run 16 times.
- **README Layout** is false: it says "13 roles" (there are 15: pen_test and video-editor are missing) and lists 3 hooks (6 files exist).
- **HARNESS-AGNOSTIC-MIGRATION status line "M5 not started"** is false. M5 items 1–5 are done: `consult` in `9564b80`, and run 1 passed on 2026-11-01. Only run 2 and the acceptance write-up remain.
- **HARNESS-AGNOSTIC-MIGRATION §1/§2 "agy not on PATH"** is outdated. agy 1.4.12 is at `~/.local/bin/agy`.
- **harness.yaml codex `blocking_pre_tool_hook: SUPPORTED  # needs trust; shim unverified live`** contradicts `guards_verified: "2026-10-31 …"` in the same entry.
- **harness.yaml claude `verified_with: "claude 2.1.316"`** is stale. 2.1.328 is installed, and `company harnesses` reports drift.
- **ADR-006 "Status: proposed — design only"** is false. It was implemented in `3952648` and is documented in the README.
- **ADR-002 "not acted on: settings.json scoping"** is false now. Workers launch with `--setting-sources project,local` and a per-launch sandbox `--settings`.
- **KNOWN_GAPS #1–#4 "Fix (not yet applied)"** headings contradict their own "Status: Fixed" lines. The code confirms they're fixed.
- **tasks/todo.md Phase 3 "Not yet done: no README entry for company goal"** is false (README has it, `3427fe1`). **Phase 5 "3 findings… not fixed"** is 2 of 3 fixed: `progress_pct` and uniform `--json` (cli-json-contract.md).
- **tasks/todo.md Phase 2 "Antigravity adapter — SKIPPED… blocked on JSON field names"** is superseded. `adapters/agy.py` exists, and agy is parked for sandbox reasons instead.
- **NORTH_STAR "advisors… run unprompted"** is false in practice. There's no trigger or schedule, and there have been no findings since 2026-10-29.
- **GOAL.md "Not vendor-exclusive"** is technically true, but every production worker run has been claude. codex has run twice (2026-10-19) plus one fixture run.
- **BYO-MODEL / migration doc** contradict each other on model vocabulary. BYO says staying in Claude names is "on purpose"; migration §3 plans abstract classes. Neither has been built.
