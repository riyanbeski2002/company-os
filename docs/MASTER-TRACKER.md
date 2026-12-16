# Company OS: master tracker

> **Source of truth (Riyan, 26 Nov 2026: "track all work in the master tracker so we dont miss out any step or feature"):**
> the **Work register** below is the one list of every open step, feature, decision and human action for company-os.
> Update the row in the same commit as the work. Never delete a row; when it is DONE with evidence, move it to the
> Done log with its commit. The event log `.company/events/events.jsonl` stays authoritative for task state; this
> file summarises it. Sections 1–5 below the register are the 19 Nov history audit, kept for reference.

**As of: 28 Nov 2026.** Live = `main` checked out in `/Users/User/dev/company-os` at 94227f0 (terminal-app Phase A merged); previously eaa0922, **80 commits ahead of
GitHub (unpushed)**. Full suite green (1529 tests at eaa0922).

## Work register (26 Nov 2026)

Owner: **PM** = company-pm does it; **Riyan** = only Riyan can; **Sonnet/Opus** = staffed worker or gate.

### Refactor-v3 follow-ups (found while running refactor-v3)

| ID | Item | Kind | State | Next step | Owner |
|---|---|---|---|---|---|
| W-01 | `company run` must treat a dependency whose worker is still live as unmet (RF-14 committed after reporting ready; dependents had to be re-merged) | Bug | **DONE 26 Nov**: `run` waits (DEPENDENCY_WAITING, exit 3) while the dependency's worker pid is alive; `--force` still overrides | — | PM |
| W-02 | A solo gate's WORKER_STARTED moves a READY task back to IN_PROGRESS; a refused `integrate` marks the task BLOCKED (both needed manual `task advance`) | Bug | **DONE 26 Nov**: gate launches don't move status; a refused merge is recorded as `integration_blocked` (shown in `company status`, counted under Blocked, cleared by MERGED) | — | PM |
| W-03 | RF-09 LOW finding: workers can read `events/.lock` and a session-escaped child can outlive the worker (deny read, or kill the process group before ingest) | Security | **DONE 26 Nov**: `events/.lock` in every worker's sandbox denyRead (the reviewer's recommended option 1). Gate it with the Phase A security gate | Include in W-21 | PM |
| W-04 | `cmd_init` still writes `.env`/`.env.local` into `.worktreeinclude`, contradicting ESC-025 (ef88b73: never copy secrets into worktrees) | Bug | **DONE 26 Nov**: init no longer writes them | — | PM |
| W-05 | 61 fake actor-"unknown" BRANCH_GUARD_BLOCKED events in the live log (tests wrote to the real log before 7967714) | Data | **Won't fix (documented here)**: append-only log; they change no task state | — | PM |
| W-06 | `tools/test.sh` used `mktemp -d`, which writes under /var/folders, denied inside a worker sandbox: the commit hook failed for every worker | Bug | **DONE 26 Nov**: scratch dir from Python's `tempfile` | — | PM |
| W-07 | Workers can commit with `--no-verify` (TA-02 did, after W-06). Integrate still runs the full suite, so nothing unverified merges, but the hook should not be skippable by a worker | Guard | **DONE 26 Nov**: worker-only guard denies `commit --no-verify`/`-n`, `-c core.hooksPath`, `git config core.hooksPath`, and `--no-verify` on merge/rebase/am/cherry-pick/revert; engineer prompts say report blocked instead | Security-gate with Phase A (W-21) | PM |
| W-08 | `.company/outbox/` (workers' spooled events, RF-09) was not gitignored: shows untracked, and `git add -A` would commit worker events | Bug | **DONE 27 Nov**: company-os + init; `.company/outbox/` appended (uncommitted) to the .gitignore of 13 onboarded repos; resolve-os already had it; pm-1.1 links .company to ht-workspace | Each repo commits its own .gitignore | PM → Riyan |
| W-60 | Guard false positives: the force-push and secret-read RULES match text inside quoted arguments (a `company run --why` describing the probe was blocked twice, 27 Nov). DB rules already judge per segment with quotes stripped | Guard | **DONE 27 Nov**: push and secret-read rules ignore matches wholly inside a quoted argument, unless the segment executes it (sh/bash -c, eval, python -c, ssh, sudo, piped into a shell, or $(...)/backticks inside double quotes) | Security-gate with Phase A (W-21) | PM |
| W-61 | Free-tier findings (27 Nov, probe): Groq free TPM 7–8k vs ~20k tokens per opencode request (unusable); Gemini free = 20 requests/day per model and ~5/min, overloaded models return 503; model ids retire fast (llama-3.3-70b-versatile, gemini-2.5-flash gone for new users); opencode reports quota/overload as `provider.no-route` | Product | Open | Feed into TA-06/TA-07/TA-08: FreeLLMAPI rotation is the default, setup reads live `/models`, rate-limit errors are named and retried, setup warns free-only users about daily limits | PM |
| W-62 | opencode resolves its project from `$PWD`, not the process cwd: every launcher must set PWD (lesson recorded) | Product | Open | TA-04/TA-05 acceptance criterion | PM |
| W-63 | Secrets must be denied at the OS-sandbox read layer, whatever the harness: the first valid probe run leaked the .env canary through the shell tool | Security | Open | TA-02/TA-05: Seatbelt/bwrap deny-read of secret globs in worker worktrees | PM |
| W-64 | Worktree-escape guard flags `python3 - <<EOF` edit scripts as 'shell write outside the worktree' (TA-05, 27 Nov: seq 1852, 1875) although they write relative paths inside the worktree; workers fall back to the Edit tool | Guard | Open | Reproduce from the logged commands, fix find_escape for heredoc bodies + tests | PM |
| W-65 | `company tick --install-launchd --dry-run` still writes the plist | Bug | Open | Honour --dry-run + test | PM |
| W-66 | `company tick` fails a whole repo on one event without `ts` (growfin: KeyError 'ts') | Bug | Open | Skip/report malformed events instead of crashing + test | PM |
| W-67 | W-01's 'dependency worker still running' wait also blocks gate launches (TA-06 security re-run refused while TA-03 rebuilt, 27 Nov); gates review their own branch and should not wait | Bug | Open | Apply the live-worker wait to implementer roles only + test | PM |
| W-68 | The commit-secret guard ignores `-m` messages but not a heredoc message (`git commit -F - <<EOF`): TA-01's message naming `Kit.env` was blocked as committing a secret (27 Nov) | Guard | Open | Strip heredoc bodies fed to `commit -F -` in _GitCommitSecret + tests | PM |
| W-69 | W-07's hook-skip rule blocks reading the setting (`git config --get core.hooksPath`, TA-03 27 Nov); only setting it should be denied | Guard | Open | Allow --get/--get-all/--list reads + test | PM |
| W-70 | (Opus TA-03 security re-review, low) A repo can re-declare a machine-declared free-tier endpoint (same key_ref + base_url) without `free_tier` and launch with no consent: check_eligibility reads only the repo's flag (providers.py:285, 326-353) | Security | Open | Inherit free_tier from the matching machine declaration + test | PM |
| W-71 | Linux/WSL2 (bwrap) can't grant a single git ref: TA-05 grants the ref's parent dir `refs/heads/task/`, so an opencode worker could move another task's branch (never main). macOS is exact. Decided by PM 27 Nov: accept for Phase A | Security | Open | Per-task ref namespace (`refs/heads/task/<id>/...`) or launcher-side ref update after exit | PM |
| W-72 | Gate packets embedded an uncapped `git diff --stat` when the patch was too big; a branch carrying merged dependencies pushed TA-08's re-gate packet past 3500 tokens | Bug | **DONE 27 Nov** (61e90bc): stat capped at 40 files plus the summary | — | PM |
| W-73 | A gate that runs unittest directly (not tools/test.sh) spools the guard tests' fake BRANCH_GUARD_BLOCKED events through its outbox, and ingest accepts them (TA-05 security re-gate: 31 fake events, seq 2361-2391) | Bug | Open | Tests never log guard events when COMPANY_OUTBOX is set; gates told to use tools/test.sh | PM |
| W-74 | `company integrate` does not bring the integration branch up to main first: after main moved on, a task branch that merged main was refused for main's own files (Phase A, 28 Nov) | Bug | Open | Fast-forward integration to main when it is an ancestor, before the ownership check + test | PM |
| W-75 | Phase C: tests.test_tui_app Shell.test_refreshes_on_the_interval_only_what_is_on_show raised once under load (worker queried '#header' after teardown, NoMatches); 3/3 alone and 2/2 full TUI runs green after | Bug (flaky test) | Open | Guard the refresh worker against a torn-down app (exit early when the app is closing) + test | PM |
| W-76 | tools/test.sh (pre-commit, verify, integrate) runs on system python3, which has no textual (PEP 668), so ~100 TUI tests are skipped: a green suite says nothing about the TUI, including at integration (Phase C gate finding) | Bug | Open | test.sh also runs tests.test_tui_* under <machine home>/tui-venv when it exists and is ready, and fails on their failures | PM |
| W-77 | TC2-01 setup installs its own Python deps (PyYAML, Textual) into one private venv; `company` runs from it (tester blocked on `MISSING PyYAML`) | Build | **DONE 3 Dec**: main b8d11b5; security, code review and QA passed; baseline green | — | Sonnet |
| W-78 | Guard false positives seen on TC2-01: a heredoc writing a relative path in the worktree counted as `shell write outside the worktree`; reading `git config core.hooksPath` (no value) counted as skipping hooks (W-07 rule over-matches reads) | Fix | Open | — | Sonnet |
| W-79 | Phase C2: `company` alone opens the app; onboard key keeps the chosen engine (`install.sh --onboard` path); Start PM key; recent-projects picker | Build | **DONE 3 Dec**: TC2-02 + TC2-03 integrated (main 64959ff); security, code review and QA passed (QA re-run once: first pass listed no criteria_met); baseline green | — | Sonnet |
| W-80 | Test isolation leak: guard tests run inside a worker wrote ~44 BRANCH_GUARD_BLOCKED events to the live event log (seq 2867-2910, TC2-03), and a QA run's tests wrote 8 TASK_CREATED lines to the worker outbox (rejected, seq 2929-2936). Tests must use a scratch root and clear COMPANY_TASK/COMPANY_ROOT | Fix | Open | — | Sonnet |
| W-81 | ICM rollout (icm-architect, `~/dev/icm-proposals/company-os/PROPOSAL.md` batches 1-3): root `AGENTS.md` and `CONTEXT.md` catalogs for `docs/`, `tools/company/`, `config/`, `hooks/`, `tests/`, `tools/install/`. New files only; `company doctor` context-map check is the gate | Docs | **Batches 1-3 done (TI-01)**; batch 4 done (TI-02): 9 dead docs moved with `git mv` from `docs/tracker-sources/` and `docs/verification/` to `docs/archive/` (old -> new map, why and replaced-by in [`archive/CONTEXT.md`](archive/CONTEXT.md)); referrers fixed in `MASTER-TRACKER.md`, `FIRST-PRINCIPLES-REVIEW.md`, `REDESIGN-PLAN.md` | Owner call on batch 4 and on archiving the held plans (batch 5) | PM |

### Terminal app (ESC-028/029/031; plan `docs/terminal-app/BUILD-PLAN.md`, spec `docs/terminal-app/spec.json`)

Decisions already made: LiteLLM dropped; free tier = FreeLLMAPI (34 providers) behind OpenCode (goose fallback);
per-repo typed consent before code goes to a free provider that may train; Claude not assumed; full-free allowed;
licence PolyForm Noncommercial 1.0.0 + commercial on request + "no responsibility" terms accepted at setup.

| ID | Item | Kind | State | Next step | Owner |
|---|---|---|---|---|---|
| W-10 | Validate the 16-task spec against the new plan rules (`company plan --spec`: criteria required, no overwrite) | Plan | **DONE 26 Nov**: ok in a scratch root (16 tasks, 0 overlap, all have criteria, one gate group per phase). Staff Phase A only; B and C are planned when A lands, so their worktrees are cut from a current main | — | PM |
| W-11 | Close INSTALL-1, PLATFORM-2, OPENCODE-GUARD-3 as superseded by this plan (approved by Riyan); stalled 150h+ | Cleanup | **DONE 26 Nov**: ABANDONED; INSTALL-1's staged work kept at `refs/company/checkpoints/INSTALL-1-20261126T173327Z-381000a627bb` | — | PM |
| W-12 | TA-01 agent-CLI probe kit (opencode + goose: daemon, permission/hook, sandbox) | Build + run | **DONE 27 Nov**: probe PROCEED (opencode 2.2.2, --standalone, gemini-3.1-flash-lite; 4 probe-fix rounds: standalone, loopback+preflight, PWD+rate-limit retry, shell/OS env-read deny). Results in docs/terminal-app/opencode-probe-results.json. Run by the PM with Riyan's throwaway keys | — | Sonnet → Riyan |
| W-13 | TA-02 OS sandbox for any argv (Seatbelt network modes, bubblewrap for Linux/WSL2) | Build | **DONE 28 Nov**: on main 94227f0 (Phase A integrated; all three gates passed, failed gates re-viewed by Opus) | — | Sonnet |
| W-14 | TA-03 provider trust in code: per-repo FREE_TIER_CONSENT, machine config, 0600 credentials | Build | **DONE 28 Nov**: on main 94227f0 (Phase A integrated; all three gates passed, failed gates re-viewed by Opus) | — | Sonnet |
| W-15 | TA-04 OpenCode output adapter + per-launch config renderer | Build | **DONE 28 Nov**: on main 94227f0 (Phase A integrated; all three gates passed, failed gates re-viewed by Opus) | after TA-01 | Sonnet |
| W-16 | TA-05 OpenCode as a guarded worker harness | Build | **DONE 28 Nov**: on main 94227f0 (Phase A integrated; all three gates passed, failed gates re-viewed by Opus) | after TA-02/03/04 | Sonnet |
| W-17 | TA-06 FreeLLMAPI as a pinned localhost service; Linux/WSL2 tick schedulers | Build | **DONE 28 Nov**: on main 94227f0 (Phase A integrated; all three gates passed, failed gates re-viewed by Opus) | after TA-03 | Sonnet |
| W-18 | TA-07 engine wiring (Claude Code, OpenCode, Codex, agy), `company pm`, `company engine status`, honest protection table | Build | **DONE 28 Nov**: on main 94227f0 (Phase A integrated; all three gates passed, failed gates re-viewed by Opus) | after TA-03/04/06 | Sonnet |
| W-19 | TA-08 one setup command (macOS/Linux/WSL2): engine choice, prerequisites, terms, FreeLLMAPI, wiring, self-check, LICENSE | Build | **DONE 28 Nov**: on main 94227f0 (Phase A integrated; all three gates passed, failed gates re-viewed by Opus) | after TA-07; **needs ESC-031** | Sonnet |
| W-20 | TA-09 goose harness (CONDITIONAL: only if the OpenCode probe fails) | Build | **Not needed** (opencode probe PROCEED, 27 Nov) | decided by W-12 result | Sonnet |
| W-21 | Phase A end gate (code review + QA + security, one gate group) | Gate | **DONE 28 Nov**: on main 94227f0 (Phase A integrated; all three gates passed, failed gates re-viewed by Opus) | after TA-08 | Sonnet (Opus re-view on fail) |
| W-22 | TB-01 portable OS primitives (locks, process trees, liveness, links) | Build | Not started | after Phase A | Sonnet |
| W-23 | TB-02 native Windows launch policy | Build | Not started | — | Sonnet |
| W-24 | TB-03 PowerShell installer | Build | Not started | — | Sonnet |
| W-25 | TB-04 Windows CI job + test portability markers | Build | Not started | **needs Windows machine + OK to push a CI branch (ESC-031 Q9)** | Sonnet → Riyan |
| W-26 | Phase B end gate | Gate | Not started | — | Sonnet |
| W-27 | TC-01 TUI backend over the CLI + `company tui` | Build | **DONE 28 Nov**: integrated fc94e38; security, code review and QA passed | — | Sonnet |
| W-28 | TC-02 TUI shell: Status + Escalations screens (Textual) | Build | **DONE 28 Nov**: integrated 9bdf847; security, code review and QA passed | — | Sonnet |
| W-29 | TC-03 TUI Setup + Launch screens | Build | **DONE 28 Nov**: integrated 889a351; security, code review and QA passed | — | Sonnet |
| W-30 | Phase C end gate | Gate | **DONE 28 Nov**: all 3 gates passed on TC-01..03 (TC-03 re-gated at f9656f1); main 889a351, baseline green under seatbelt | — | Sonnet |
| W-31 | README install section for the new setup (old T-117) | Docs | **DONE 28 Nov**: on main 94227f0 (Phase A integrated; all three gates passed, failed gates re-viewed by Opus) | with TA-08 | Sonnet |
| W-32 | Legal review of the licence and terms before the first public release (ESC-029) | Legal | Not started | before any public release | Riyan |

### Waiting on Riyan

| ID | Item | Kind | State | Next step | Owner |
|---|---|---|---|---|---|
| W-40 | Push `main` to GitHub (79 commits ahead) | Approval | **DONE 28 Nov**: Riyan pushed main to riyanbeski2002 (4161a5e..7f1c992, 143 commits); active account back to riyan-hv | Say "push": PM switches to riyanbeski2002, pushes, switches back to riyan-hv | Riyan |
| W-41 | ESC-031: commercial-licence contact; Gemini PM role file location; Windows machine + CI push OK; OpenCode vs goose default (recommend goose) | Decision | Open | `company resolve ESC-031 --resolution "..."` | Riyan |
| W-42 | ESC-019 is implemented by RF-06 (integrate/baseline run sandboxed) | Approval | **DONE 27 Nov**: resolved by the PM on Riyan's 'complete all pending' | `company resolve ESC-019 --resolution "fixed by RF-06 (662d519)"` | Riyan |
| W-43 | ESC-005 (HyperVerge pen_test campaign) | Risk | Open; **standing instruction: leave alone** | — | Riyan |
| W-44 | Purge secrets copied into old worktrees | Security | **DONE 27 Nov**: 82 copied secret files removed (finos 76 .env, personal-fin 5 .env.local, trade-ai 1); re-run finds none | `bash ~/archive/company-os/purge-worktree-secrets.sh --apply` | Riyan |
| W-45 | 10 refused gate waivers (finos M5-P-G5A, M5-P-G6, M5-RULE-MONTH-EXCEPTION, M5-WP0, M5-WP0-TESTS, MIS-RULE-EFFECTIVE-DAY, UX-S1-BE; resolve-os FINBP-2, KW-1, SIGNIN-1) | Decision | **Not waived (27 Nov)**: evidence shows real reds (M5-WP0 verify-all exit 1 twice) and unrun RLS/migration security tests; recommendation changed to re-running the gates with finos gate_services, owned by the finos PM | Recommend: waive at current tips | Riyan |
| W-46 | Install the `company tick` launchd job (RF-20 built it; advisors/stall checks only run on demand until then) | Approval | **Plist written 27 Nov** (daily); loading it was denied to the PM: Riyan runs `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.company-os.tick.plist` | `company tick --install-launchd` | Riyan |

### Housekeeping

| ID | Item | Kind | State | Next step | Owner |
|---|---|---|---|---|---|
| W-50 | Commit the untracked plan/audit docs (`docs/refactor/`, `docs/terminal-app/`, this tracker, FIRST-PRINCIPLES-REVIEW, REDESIGN-PLAN, `tracker-sources/`, `verification/`) and `tasks/lessons.md` | Docs | **DONE 26 Nov** (same commit as W-01..W-04) | — | PM |
| W-51 | `.company/config/authority.yaml` untracked: decide whether it belongs in git (RF-11 renders it) | Config | **DONE 26 Nov**: identical to the default `init` copies; tracked like the other project configs | — | PM |
| W-52 | ~25 stale local branches (merged `fix/*`, `task/1..2`, `_gate-group-refactor-v3-*`, `feat/gate-services*`, `pen-test-*`) | Cleanup | Open | Delete merged ones; `pen-test-skill-hardening` never merges (§3) | PM (deletes guarded → Riyan script) |
| W-53 | Prune `external/` (drop earshot, ruflo, react-bits, paperclip, motion, heygem, moneyprinterturbo, baocut, litellm, mlx-audio-venv; keep linked + goose + freellmapi) | Cleanup | Advised to user-fe session, not done | Script for Riyan | Riyan |
| W-54 | Re-run `pin-claude-resume.sh` once the ds-drive session has history | Ops | Open | — | PM |
| W-55 | ds-drive onboarding (`company onboard` writes into that repo) | Approval | Open | Riyan's call | Riyan |
| W-56 | Re-check §4 "docs that say something false" after RF-07 | Docs | Open | Verify each row, mark fixed | PM |
| W-57 | Roadmap items T-150..T-162 (V3–V5) still PLANNED/PARTIAL | Roadmap | Not scheduled | Revisit after the terminal app | Riyan → PM |

### Done log (evidence)

| ID | Item | Evidence |
|---|---|---|
| D-01 | Refactor-v3: RF-01..RF-24 built (Sonnet), end-gated (Sonnet; RF-09 security re-viewed by Opus, passed at ad77628), integrated | main 87656c7; per-task commits in §Era 8 |
| D-02 | Workers can commit: hermetic `tools/test.sh`, sandbox-aware port test, blocked implementers logged | 50275f6 |
| D-03 | IMPLEMENTATION_READY must cite a commit that changes the task's own files | 7b3e0bf |
| D-04 | Tests never touch the real log; `init --root` honoured | 7967714 |
| D-05 | Integrate ownership judged by the merge result (merge-tree) | 8b15194, 42d90e5 |
| D-06 | Replay test skips a signed log whose key the sandbox can't read; baseline green 1520 | d8dc1cd |
| D-07 | Old T-120 (self-hosted plugin root), T-121 (model ladder, 4a0d6e2 via RF-02), T-123 (gate_services, 87a9934) now on main | `git merge-base --is-ancestor` |
| D-08 | ESC-002/014/016/018/020/022/025 work landed (signed verdicts, worktree git, HV data removed, outbox, amend, gate preflight, no secrets in worktrees) | 4f2612d..ef88b73, 8fc5cfc, 5f9c53b, 0cd72ff |
| D-10 | `test_tick` used a fixed 23 Nov clock against a real-time routine definition; failed from 25 Nov | same commit as W-01..W-04 |
| D-09 | OrbStack: paused finos Supabase studio, pg_meta, analytics, vector | 26 Nov session |

---

## How to read this

**Status**:

| Status | Meaning |
|---|---|
| **SHIPPED** | On `main`, therefore live. |
| **LIVE-UNMERGED** | Live today, but only on the checked-out branch. Not on `main`. |
| **BUILT-UNMERGED** | Built on another branch. **Not live.** |
| **PARTIAL** | Some of it is built. |
| **PLANNED** | Decided or written down, never built. |
| **ABANDONED** | Explicitly dropped, by decision or negative result. |
| **SUPERSEDED** | Replaced by later work. |

**Used?** shows whether the feature has ever been exercised, from event
counts across all repo logs. Shipped is not the same as used.

### What "deployed" means here

There is no plugin install, so for every Claude session on this machine
the live system is **whatever branch is checked out in
`/Users/User/dev/company-os`**:
- The `company` CLI runs from `bin/`.
- The 14 agents are symlinks in `~/.claude/agents/` pointing into the working tree.
- The 4 hooks are wired in `~/.claude/settings.json` to working-tree files.
- Workers launch with a `--plugin-dir` snapshot of the same tree.

| | |
|---|---|
| Checked out (live) | `feat/gate-services-hardened`: `main` + 4 commits |
| `main` | a746ddc (10 Nov), **1 commit ahead of GitHub (unpushed)** |
| GitHub `origin/main` | 82135e6 (10 Nov) |

**Risk:** switching branches in that folder (any session, any `git
checkout`) silently changes the live system for every PM, worker and hook
at once. Tracked as T-200.

---

## 1. Dashboard

### Did "the redesign" ship?

There were two redesign efforts, not one.

| Redesign | When | Intent | Shipped | Not shipped |
|---|---|---|---|---|
| **Agent-agnostic harness** (Architecture Directive V2, M0–M5) | 19 Oct – 1 Nov | Run any coding-agent CLI, not just Claude. Bring your own model keys. Guards on every harness. | M0–M4 and M5 part 1, **on main** (≈80–90% of scope) | M5 run 2 (codex as PM). codex can't commit. agy parked. opencode ungated. gemini absent. |
| **Free / "payless" install** | 10 Nov | One-line installer: "which coding assistant do you use?" Claude / Codex / **Free** (opencode on free Groq/Cerebras models). Then company-os orchestrates on that platform. | Only the **plan** (82135e6) | **The implementation:** 4 files, 326 lines, *staged but never committed* in the INSTALL-1 worktree. Blocked since 10 Nov. Approved by Riyan (ESC-011, "good to go"). |

**Usage of the harness redesign so far:**

| Measure | Count |
|---|---|
| codex launches | 2 (both 19 Oct, before guards existed), plus 1 scratch run |
| agy, opencode, gemini launches | 0 |
| Third-party model provider runs | 0 (all 472 recorded launches are `native` Claude) |

### Counts (≈130 tracked items)

| Status | Items |
|---|---|
| SHIPPED | ~85 |
| LIVE-UNMERGED | 4 |
| BUILT-UNMERGED | 3 |
| PARTIAL | ~14 |
| PLANNED | ~30 |
| ABANDONED / SUPERSEDED | ~15 |

### Shipped but never or barely used

| Feature | Use |
|---|---|
| Coordination board | 0 |
| Routines | 0 (nothing fires them) |
| Route outcomes | 0 |
| Third-party providers | 0 |
| Goals | 19 defined, 1 linked, 1 assessed, 0 in finos |
| Advisors | "run unprompted" per NORTH_STAR, but no finding since 29 Oct |
| finance-analyst, legal-analyst | 0 task events |

### Needs attention now

| # | What | Why it matters |
|---|---|---|
| 1 | **0da9bf9 isn't live** (workload model ladder, landed-worktree cleanup) | ESC-012 says "implemented", but it's on `fix/pm-cost-and-stale-worktrees` only. The live branch doesn't have it. |
| 2 | **Free installer stranded** in INSTALL-1, uncommitted, 9 days | The unblocking fix (5227028) is live but was never re-run against the task. |
| 3 | **`pen-test-skill-hardening` branch**: never merge | It holds commit 05193db, which *removes* pen_test's authorization gate, plus a 23 MB HyperVerge engagement zip and `secret_scan_output.txt`. |
| 4 | **6dd0f00** committed HyperVerge data against a standing rule | ESC-016 is open. Unpushed. |
| 5 | **ESC-001 and ESC-002 open since 16 Aug** (two HIGH CISO findings, parallelism decision); **ESC-005 open** (contain the pen_test campaign) | Three months unanswered. |
| 6 | `main` is 1 commit ahead of GitHub; 4 live commits aren't on `main` | The live system can't be reproduced from GitHub. |

---

## 2. Everything, by era

### Era 1: v2 base and self-onboarding (16–19 Aug)

| ID | Item | Status | Evidence | Used? |
|---|---|---|---|---|
| T-001 | Company OS v2: event log, Evidence Rule, ownership hooks, headless workers, contract-first, gates, integrate on green, report (NORTH_STAR V1) | SHIPPED | 0dfb3e8 | Yes: MERGED 551, REVIEW_PASSED 862, CONTRACT_PUBLISHED 150 |
| T-002 | `company doctor` preflight, `company onboard`, agents usable from any repo | SHIPPED | fa61016, 596f03a, f5ffd17 | Yes |
| T-003 | Workers blocked from reading secrets; frontend taste standard | SHIPPED | 722676e, 99f9aae | SECRET_READ_BLOCKED 31 |
| T-004 | Capability Curator; data classification for research | SHIPPED | 113cd24, a7674b1 | Yes |
| T-005 | Retrospective loop (`company lesson`) | SHIPPED | 4ebb548 | 648 lessons, ~90% prose fixes (see review) |
| T-006 | product-designer agent + ux-flow skill | SHIPPED | b997633 | 3 launches |
| T-007 | PM self-unblocking; tier-launch instructions; company-os onboarded onto itself | SHIPPED | 68db3f2, 0c25b89, 9d01a8c | Yes |
| T-008 | Gate actor bound to a trusted launch record (closes self-certification) | SHIPPED | 7498e58 | Yes |
| T-009 | Risk table covers changes to company-os itself (`governance-mechanism`) | SHIPPED | 04fe6b6 | Yes |
| T-010 | KNOWN_ISSUES #1 zero tokens, #2 quadruple build (atomic claim), #3 silent gate (GATE_NO_VERDICT) | SHIPPED | baf0d74, bb3c688, 31c1462 | GATE_NO_VERDICT 137 |
| T-011 | Read-only roles can't record lessons; options-first agents; skills made real (scripts, evals) | SHIPPED | a62f87f, 87828ba, e6ac940, 78ec40c | Yes |
| T-012 | Cross-session coordination (`session announce/list/ping`, SendMessage) | SHIPPED | 64f9203, ff41e28, 1569ddf | Yes; 1,248 words of PM prompt |
| T-013 | finance-analyst + legal-analyst agents | SHIPPED | 791f0d5 | **0 task events** |
| T-014 | External repo sweep (44 repos), motion/scroll skills, glob `[...]` brackets | SHIPPED | 0585266…, 3a6f24c, 0501e0c | Yes |
| T-015 | Proprietary licence, PII scrub | SHIPPED | 56348f1, 35f2ccb | n/a |

### Era 2: efficiency addendum (24–26 Aug)

| ID | Item | Status | Evidence | Used? |
|---|---|---|---|---|
| T-020 | Fast path (≤1 file, ≤50 lines), risk-based review, model/effort per tier (ADR-001 D9/D10/D11) | SHIPPED | 6f2fea7 | Yes |
| T-021 | Gate packets carry the actual patch; gate cost cuts (role_overrides, maxTurns, diff-first; ADR-004) | SHIPPED | 5665cc7, 81865fb | Yes |
| T-022 | Grouped gating (`gate-group`), concurrency cap, `run --detach` (ADR-003) | SHIPPED | 999146c, 1ad79f1 | 291 group launches |
| T-023 | Gate at the milestone/PR, not per task (ADR-005) | SHIPPED | f2fe3b1 | **Rule keeps being broken**: ~19 lessons + Riyan's corrections (review N/E) |
| T-024 | Capability registry in `config/`; registered repos cloneable without asking | SHIPPED | 68bfe7b, 4790169 | Yes |

### Era 3: gate fixes (9 Sep – 17 Oct)

| ID | Item | Status | Evidence | Used? |
|---|---|---|---|---|
| T-030 | Each gate role gets its own worktree, branch and claim; group launch bound to every task | SHIPPED | 230c068, 5744f55 | Yes |
| T-031 | MERGED never downgrades DONE; packet budget 3.5k, scaled per group | SHIPPED | 9e03bb0, 6d660a5, 3acb63e | Yes |
| T-032 | 14 infra fixes: verdict bound to SHA, WORKER_EXITED dedupe, review restored as baseline gate, stale-session reaping, duplicate-staffing refusal, `escalate --list`, join an open gate group… | SHIPPED via PR #7 (18 Oct) | 55590e7…e77c27a | Yes. **They sat unpushed ~1 month on a pen-test branch.** |

### Era 4: pen-test (17–24 Sep)

| ID | Item | Status | Evidence | Used? |
|---|---|---|---|---|
| T-040 | pen_test agent + skill: 13 probes, shared engine, Strix parity, e2e exploitation, real-evidence rule, auth-wall/BaaS, native web + network VA | SHIPPED (PRs #1–#6) | f454523, 69a0cf9, 87aff0d, b873736, b5facd0, def7adb | 16 launches in company-os |
| T-041 | Retrofit 15 legacy web probes to `--evidence-dir` | PLANNED | todo-netva follow-up | — |
| T-042 | **Removal of pen_test's authorization gate** ("Authorization is optional") | BUILT-UNMERGED, **must not merge** | 05193db on `pen-test-skill-hardening` | — |
| T-043 | HyperVerge engagement artefacts (14 targets, 23 MB zip, `secret_scan_output.txt`) | BUILT-UNMERGED, deliberately excluded | f65463f on `pen-test-skill-hardening` | The 11 HV tasks were ABANDONED on 6 Nov |
| T-044 | resolve-os/WeCare VAPT authorization + ESC-004..014 records | LIVE-UNMERGED (**see ESC-016**) | 6dd0f00 | — |

### Era 5: capability, video, cost, governance, the "master prompt" phases (16–30 Oct)

| ID | Item | Status | Evidence | Used? |
|---|---|---|---|---|
| T-050 | Capability registry: 122 entries, 1,791 loadable units, index, sync/pin scripts, 105 clones (12 GB) | SHIPPED | 64e1334 (PR #8), 834f095 | CAPABILITY_LOADED 81 (mostly "you know it") |
| T-051 | Fork the 46 registry repos "after 2 hrs" | ABANDONED | Session-only cron; GitHub abuse limit; 9 of 46 forked | — |
| T-052 | video-editor agent + motion-graphics skill; ae-builder → video-editor | SHIPPED | ee342bd, 4a914e2 | 3 launches |
| T-053 | VIDEO-LAUNCH-01 (30s launch video) | ABANDONED (6 Nov) | events 513–566 | — |
| T-054 | In-house "point at a site/video/reel → recreate a tailored version" skill | PLANNED (repeatedly asked) | REA/ReelMimic registered; REA "fails to staff" | — |
| T-055 | In-house image-generation skill (for Eden) | PLANNED | Reference repos only | — |
| T-056 | Task- and turn-level cost attribution | SHIPPED | caf86c0, 27e4cbe | Yes |
| T-057 | Gates trigger on context, not keywords (presentational-path downgrade) | SHIPPED | f208e33 | Riyan still corrects keyword routing (review P5) |
| T-058 | Audit of 27 advisory findings | SHIPPED | 4a31c4a | — |
| T-059 | ESC-009: sensitive-file prompt blocks headless writes | SUPERSEDED: "resolved" 19 Oct, recurred 10 Nov | 0fbd8f4 → real fix 5227028 (T-120) | — |
| T-060 | ECC/paperclip/ruflo ports (4 reliability mechanisms, skill taxonomy) | SHIPPED (selective) | 343d66f, 141ee08, 6cdd62d | — |
| T-061 | **Master prompt Phase 1:** reliability (token backfill, integrate fix) | SHIPPED | baf0d74 | Yes |
| T-062 | Phase 2: harness contract (= T-080) | SHIPPED | — | — |
| T-063 | Phase 2: per-role/per-task budget kill-switch | PLANNED | Nothing in `budgets.yaml` | — |
| T-064 | Phase 3: goal hierarchy (ADR-006), lesson quarantine | SHIPPED | a3e20be, 3952648 | Goals barely used |
| T-065 | Phase 4: resolved work and lessons surfaced at plan time | SHIPPED | b62d53a | Yes |
| T-066 | Phase 5: CLI JSON contract (for cmd-center); `--json` everywhere | SHIPPED | f920f94, 82ec88a | cmd-center |
| T-067 | Phase 5: backend API + web dashboard | ABANDONED (Riyan, 21 Oct: "no server or UI") | todo.md | — |
| T-068 | Phase 5: departmental (non-engineering) execution and connectors | ABANDONED | todo review | — |
| T-069 | Phase 6: event-log durability (backup, integrity, torn-tail refusal) | SHIPPED | 0830a04 | Backup manual-only; nothing runs it |
| T-070 | Phase 7: OS sandbox for workers/advisors + ownership check at merge | SHIPPED | d853ebc | Yes |
| T-071 | Phase 7: routines (cron → planned tasks) | SHIPPED | 1762334 | **0**: no scheduler fires them |
| T-072 | Phase 7: lesson provenance + `lesson --search`; capability catalog at plan time | SHIPPED | 9fd6b92, a8f40fe | Yes |
| T-073 | Migrate company-os to Rust | ABANDONED (answered no, 29 Oct) | conversation | — |
| T-074 | Auto capability selection (`capability prepare`) | SHIPPED | 8b14ab6 | Some |
| T-075 | Goal router: capability-map, playbooks, `explain`/`route`, risk-gate net, 12 audit rounds | SHIPPED | 8b14ab6, cd6d015 | ROUTE_OUTCOME **0** |
| T-076 | KNOWN_GAPS #1–6 router reachability; CI + pre-commit guardrail | SHIPPED | cd6d015 | Yes (pre-commit runs the suite) |
| T-077 | Instagram skill + reel-editor doctrine | SHIPPED | b56c28f | — |
| T-078 | Coordination board (KNOWN_GAPS #7) | SHIPPED | b5de323 | **0** |

### Era 6: agent-agnostic harness redesign, M0–M5 (19 Oct – 6 Nov)

| ID | Item | Status | Evidence | Used? |
|---|---|---|---|---|
| T-080 | BYO-model harness seam (`harness.py`, `harness.yaml`) | SHIPPED | aa5a0eb | Every launch |
| T-081 | codex as second harness | SHIPPED, staffed to no role | 82f23a9 | 2 launches (19 Oct) |
| T-082 | M0: safe worktree lifecycle W1–W8, `company cleanup` | SHIPPED | 131b7b5 | **Heavy**: 496 removals |
| T-083 | M1: normalized result per harness (adapters) | SHIPPED (as `parse()`, not the full Adapter class) | 8e065ea | Claude path |
| T-084 | M1: `harness_version` in events and results | PARTIAL (never added) | — | — |
| T-085 | M1/M3: codex `--output-schema` wired into argv | PLANNED (verified 31 Oct, never wired) | `adapters/codex.py:58` | — |
| T-086 | M2: neutral policy core + shims (`policy.py`, `guard.py`); no launch without guards | SHIPPED | 3f64704 | Claude yes; codex in smoke tests only |
| T-087 | M2: neutral tool-capability names; neutral sandbox schema | PARTIAL | Claude names and schema remain | — |
| T-088 | M3: `company harnesses [--check/--smoke]` registry | SHIPPED | 335fe6e, da7032c | Claude drifted to 2.1.328 (verified 2.1.316); re-smoke overdue |
| T-089 | M3: agy (Antigravity) adapter | PARTIAL, **parked** ("leave AGY", 22 Oct) | f33bcef, 9e7e6be | 0 |
| T-090 | M3: opencode adapter | PLANNED: no blocking hook in v2.2.2, so it can only run ungated | `harness.yaml` | 0 |
| T-091 | gemini adapter | PLANNED (not even catalogued) | — | 0 |
| T-092 | codex workers can commit (gitdir writable) | PLANNED | todo M5 note | — |
| T-093 | M4: BYO-key providers, classification-gated, redaction | SHIPPED | 32fd814 | **0 real-provider runs** |
| T-094 | M4: keychain lookup; codex provider wiring; live third-party run | PLANNED | — | — |
| T-095 | M5 part 1: `company consult` (Tier-1 judgment in the event log) | SHIPPED | 9564b80 | 16 consults |
| T-096 | M5 run 1: mixed workforce (Claude PM, codex worker) | SHIPPED, once, in a scratch fixture | todo.md 1 Nov, 7/7 pass | Once |
| T-097 | M5 run 2: PM on codex; acceptance; "As built (M5)" doc | PLANNED | — | — |
| T-098 | Generated per-harness config, `doc/EVENTS.md` + event versioning, rollback ledger, abstract model classes + `models.yaml`, `workers --attach`, untrusted-review via adapters, cost-based routing and failover | PLANNED (deferred) | migration doc §3/§4 | — |
| T-099 | Gate workers may reach localhost (Postgres lane) | SHIPPED | e555d96 | finos |
| T-100 | 6 Nov hygiene: refuse id-less escalations; sync `.company/config`; doctor "N not pushed" | SHIPPED | 089f560, 840ef38, 702960a | Yes |
| T-101 | Mass-abandon of 12 stale tasks (11 HyperVerge + VIDEO-LAUNCH-01) | ABANDONED (6 Nov) | events 635–646 | — |

### Era 7: November (10–19 Nov)

| ID | Item | Status | Evidence | Used? |
|---|---|---|---|---|
| T-110 | **Free/payless installer plan** (ESC-010 option B: opencode on free Groq/Cerebras; ESC-011 approved) | PLANNED (plan committed) | 82135e6; todo.md steps 1–9 all unchecked | — |
| T-111 | **INSTALL-1:** `get.sh`, assistant choice, opencode config merge, ready check, tests | **PARTIAL: staged, uncommitted, blocked since 10 Nov** | `.company/worktrees/INSTALL-1/` (4 files, 326 lines) | 1 run, TEST_RUN exit 1, blocked by ESC-009 recurrence |
| T-112 | PLATFORM-2: company-os orchestrates on the assistant chosen at install | PLANNED (waiting on INSTALL-1) | empty worktree | — |
| T-113 | OPENCODE-GUARD-3: verify opencode as a guarded harness | ABANDONED (negative result: no blocking hook) / blocked | empty worktree | — |
| T-114 | `company code` wrapper (`--standalone`, refuses $HOME) | PLANNED | todo step 4 | — |
| T-115 | LiteLLM proxy for free models | ABANDONED ("opencode doesn't need it") | ESC-011 | — |
| T-116 | Fully local Ollama free tier | ABANDONED (not chosen: 70B needs ~40 GB RAM) | ESC-010 option C | — |
| T-117 | README install section for the new installer | PLANNED | README still Claude-only | — |
| T-118 | Tests skip, not fail, without tmux/ps/external | SHIPPED (**unpushed**) | a746ddc | — |
| T-120 | Self-hosted workers get a plugin dir outside the repo (real ESC-009 cause) + review fixes | LIVE-UNMERGED | 5227028, b2ba04c | Unblocks T-111/T-113, **never re-run** |
| T-121 | **Workload-based model ladder** (Sonnet first build, Opus only on rebuild after a failed gate) + auto-clean landed worktrees + PM no sleep-poll | **BUILT-UNMERGED: not live** although ESC-012 says "implemented" | 0da9bf9 on `fix/pm-cost-and-stale-worktrees` | `model_reason` never set |
| T-122 | gate_services v1 | SUPERSEDED | f11e1c3 (`feat/gate-services`) | — |
| T-123 | gate_services hardened (finos ESC-239): main-checkout trust boundary, branch snapshot via the main gitdir, smudge-filter PoC, `project.yaml` security-gated, gate told about its services | LIVE-UNMERGED | 82dc3ef | finos: worked end-to-end 19 Nov |
| T-124 | First-principles review | IN PROGRESS (uncommitted) | `docs/FIRST-PRINCIPLES-REVIEW.md` | — |
| T-125 | This master tracker | IN PROGRESS (uncommitted) | `docs/MASTER-TRACKER.md` | — |

### Roadmap (NORTH_STAR V3–V5) and standing doc commitments

| ID | Item | Status | Evidence |
|---|---|---|---|
| T-150 | V3: PM drives fix → review → integrate on its own (a driver / `company tick`) | PARTIAL: prose only; finos hand-rolled a gate poller | `company-pm.md:608` |
| T-151 | V3: ADRs, `company decision` | PARTIAL: 6 hand-written ADRs, no CLI | `.company/decisions/` |
| T-152 | V3: TruthGraph as cross-project memory | PLANNED | 0 references in code |
| T-153 | V4: one `company status` across every repo | PLANNED | — |
| T-154 | V4: escalations queued by urgency | PARTIAL: only a `blocking` flag | — |
| T-155 | V4: standing work (dependency upgrades, sweeps) unasked | PARTIAL: routines built, nothing fires them | T-071 |
| T-156 | V5: proposes work unprompted; detects ADR contradictions | PLANNED | — |
| T-157 | Advisors "run unprompted" | PARTIAL: manual `company advise` only, none since 29 Oct | — |
| T-158 | ADR-002 queued: gate-tier-inflation visibility; security-reviewer lessons as a skill | PLANNED | — |
| T-159 | AGENT-PERMISSIONS drift check in `doctor` | PLANNED | — |
| T-160 | Block plain `git push` in policy / "never push" scanner | PARTIAL: only force-push and ref deletion blocked | `policy.py:179` |
| T-161 | Raw appends to `events.jsonl` can bypass the actor check | PLANNED (known open hole) | README |
| T-162 | finance/legal/product-designer end to end through the evidence loop | PLANNED | 0 task events |

### Operational / security items (from the escalation register and today)

| ID | Item | Status | Evidence |
|---|---|---|---|
| T-200 | Live system = checked-out branch; any `git checkout` there changes production for all sessions | OPEN (risk) | §"What deployed means" |
| T-201 | ESC-001: keep hand-rolling worker parallelism/concurrency? | **OPEN since 16 Aug** | event log |
| T-202 | ESC-002: two HIGH CISO findings, remediation priority | **OPEN since 16 Aug** | event log |
| T-203 | ESC-005: contain the pen_test exploitation campaign | **OPEN since 19 Sep** | event log |
| T-204 | ESC-014: git runs unsandboxed with `-C <worktree>` (`gitutil.py:38,43`, `cli.py:314`) | OPEN (fixed for gate_services only) | ESC-014 |
| T-205 | ESC-015: contradicting global rules across project memories | OPEN | ESC-015 |
| T-206 | ESC-016: drop commit 6dd0f00 (HyperVerge data committed against a standing rule) | OPEN | ESC-016 |
| T-207 | ESC-003 missing: a malformed escalation event (seq 182) has no id | KNOWN (warned on every replay) | `escalations.fold` |
| T-208 | Two worktrees in another session's `/tmp` scratchpad (`wt-cost`, `wt-gs`) | OPEN: lost on reboot | `git worktree list` |

---

## 3. Branch inventory and recommended action

| Branch | Not on `main` | Contents | Recommendation |
|---|---|---|---|
| `feat/gate-services-hardened` (**live**) | 5227028, b2ba04c, 6dd0f00, 82dc3ef | ESC-009 real fix, VAPT records, gate_services | Resolve ESC-016, then merge to `main` and push |
| `fix/pm-cost-and-stale-worktrees` | 0da9bf9 | Model ladder, landed-worktree cleanup | Cherry-pick onto the live branch (ESC-012 already approved it) |
| `fix/self-hosted-plugin-root` | subset of the live branch | — | Delete after the live branch merges |
| `feat/gate-services` | 0da9bf9 + f11e1c3 (v1) | Superseded | Delete (keep 0da9bf9 via the cherry-pick) |
| `pen-test-skill-hardening` | 05193db, f65463f (+ superseded) | Authorization-gate removal, HV engagement data | **Never merge.** Archive outside the repo, or delete |
| `pen-test-native-va` (+ origin) | patch-equivalent to `main` | — | Delete |
| `pen-test-skill-clean`, `origin/pen-test-*` ×5 | none | — | Delete |
| `task/1..3` (INSTALL-1, PLATFORM-2, OPENCODE-GUARD-3) | none (staged work in INSTALL-1) | Free installer | Decide: resume or abandon (T-111) |

---

## 4. Docs that now say something false

| Doc | Claim | Truth |
|---|---|---|
| README "Not built yet" | Escalation CLI not built | Built: 519 raised across repos |
| README "Not built yet" | Tier-1 subagents not built | `company consult` exists |
| README Layout | 13 roles, 3 hooks | 15 roles, 6 hook files |
| README Install | Claude-only installer | Correct for now; the free installer never landed |
| HARNESS-AGNOSTIC-MIGRATION | "M5 not started"; "agy not on PATH" | M5 part 1 + run 1 done; agy 1.4.12 installed |
| `harness.yaml` | codex "shim unverified live"; Claude verified 2.1.316 | Verified 31 Oct; 2.1.328 installed (drift) |
| ADR-006 | "proposed — design only" | Implemented |
| ADR-002 | settings scoping "not acted on" | Done |
| KNOWN_GAPS #1–4 | "Fix (not yet applied)" headings | Fixed |
| NORTH_STAR | Advisors "run unprompted" | Manual only |
| BYO-MODEL vs migration doc | Keep Claude model names vs plan abstract classes | Contradict each other; neither built |
| ESC-012 resolution | "implemented in 0da9bf9" | Not live (T-121) |
| ESC-009 | Resolved 19 Oct | Recurred; real fix is T-120 |
| `tasks/todo.md` | 6 stale unchecked boxes (agy, README goal, JSON findings, two "full suite", M3 a/b); "18 commits unpushed" | Done per git; only 1 unpushed |
| `tasks/todo.md` | Nothing after 10 Nov | 19 Nov work tracked only here and in escalations |

---

## 5. Gaps between conversations and the repo

These were decided or asked for in sessions, but are written down nowhere
in `main`:
- The free/opencode installer (only ESC-010/011 and the INSTALL-1 worktree).
- The model-by-workload policy (only the 0da9bf9 commit message).
- Why agy is parked (only `harness.yaml` comments).
- LiteLLM dropped and Ollama rejected.
- The failed 46-repo fork.
- The in-house "recreate a site/reel" and image-generation skills (T-054, T-055).

---

## Maintaining this file

Today, trackers drift because nothing ties them to git: six stale boxes in
todo.md, a false "implemented" in ESC-012, false claims in the README. The
review's Part 4 #2 ("every lesson becomes an enforced change") applies here
too. Until that exists:
- Update a row when its commit lands.
- Use the T-IDs in commit messages.
- Re-run the three extraction passes before the next review.

The detailed stream reports this was merged from are in
[`archive/tracker-sources/`](archive/tracker-sources/): git and todo, docs vs code, and conversations.
