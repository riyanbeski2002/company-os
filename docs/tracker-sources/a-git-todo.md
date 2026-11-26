# company-os tracker, stream A: git history and in-repo task trackers

Snapshot taken 2026-11-19. Repo: /Users/User/dev/company-os (read-only).

## Ground truth used

- 172 commits across all refs (`git log --all`).
- `main` = a746ddc (10 Nov). `origin/main` = 82135e6. Local main is 1 ahead and 0 behind, so a746ddc is unpushed.
- Checked out, and so live for the `company` CLI: **feat/gate-services-hardened** = 82dc3ef, which is main plus 5227028, b2ba04c, 6dd0f00 and 82dc3ef.
- Patch-equivalence was checked with `git cherry -v main <branch>`.
- PRs #1–#8 are all MERGED. #1–#6 (23–24 Sep) are pen_test. #7 `infra-recovery` (merged 18 Oct) recovered 14 unpushed infra commits. #8 `video-and-capability-tools` (merged 18 Oct).
- Worktrees: the main checkout, plus 2 worktrees left in **another session's scratchpad** (`.../6dfd7152-.../scratchpad/wt-cost` on fix/pm-cost-and-stale-worktrees, `wt-gs` on feat/gate-services), plus 3 task worktrees under `.company/worktrees/` (INSTALL-1, PLATFORM-2, OPENCODE-GUARD-3, all at 82135e6).
- Event log: 689 events, the last at 2026-11-19T15:19Z. It holds 15 TASK_CREATED events.
- Uncommitted on the live branch: `tasks/lessons.md` (+4 lines), untracked `.company/escalations/ESC-015.md` and `docs/FIRST-PRINCIPLES-REVIEW.md`.

---

## Era 1: v2 base and self-onboarding (16–19 Aug 2026)

| Item | First seen (date, source) | Status | Evidence | Notes |
|---|---|---|---|---|
| Company OS v2: organisational layer over Claude Code | 16 Aug, git | SHIPPED | 0dfb3e8 | Root commit |
| Agent discoverability outside the repo; PM preflights with `company doctor`; `company onboard` | 16 Aug, git | SHIPPED | fa61016, 596f03a, f5ffd17 | |
| Frontend taste standard; workers blocked from reading secrets | 16 Aug, git | SHIPPED | 99f9aae, 722676e | |
| Capability Curator (cross-discipline) | 16 Aug, git | SHIPPED | 113cd24 | |
| Retrospective loop (lessons made durable) | 16 Aug, git | SHIPPED | 4ebb548 | |
| product-designer agent + ux-flow skill | 16 Aug, git | SHIPPED | b997633 | |
| Data classification for research queries | 16 Aug, git | SHIPPED | a7674b1 | |
| PM self-unblocking; how to launch each tier | 16 Aug, git | SHIPPED | 68db3f2, 0c25b89 | |
| Onboard company-os onto itself | 16 Aug, git | SHIPPED | 9d01a8c | |
| Gate actor bound to a trusted launch record (closes the self-certification bypass) | 17 Aug, git | SHIPPED | 7498e58 | |
| Risk table covers changes to itself | 17 Aug, git | SHIPPED | 04fe6b6 | |
| KNOWN_ISSUES #2 atomic claim; #3 no-verdict gate treated as a defect; runaway-process fix | 17 Aug, git | SHIPPED | bb3c688, 31c1462, 862f9de | |
| Read-only roles refused `company lesson --record` | 17 Aug, git | SHIPPED | a62f87f | |
| Options-first agents/skills; skills made real Skills (scripts, evals) | 17 Aug, git | SHIPPED | 87828ba, e6ac940, 78ec40c | |
| motion-vocabulary and scroll-animation skills | 17 Aug, git | SHIPPED | 3a6f24c, 24956d7 | |
| Evidence Rule rejects a no-op IMPLEMENTATION_READY; cross-session coordination; SendMessage/ListAgents org-wide; `session ping` | 17 Aug, git | SHIPPED | 1569ddf, 64f9203, ff41e28 | |
| doctor flags a local main behind upstream | 17 Aug, git | SHIPPED | f492cac | Extended 6 Nov (702960a) |
| fold()/escalations replay never crashes on malformed events | 17–19 Aug, git | SHIPPED | 4962afd, a8cbd6c | |
| finance-analyst + legal-analyst agents | 17 Aug, git | SHIPPED | 791f0d5 | todo.md Phase 5 notes they have never run a real task (0 events) |
| External repo sweep (20 + 24 repos, verified), animation/component sources, Dribbble reference-only | 17 Aug, git | SHIPPED | 0585266, f2fc35b, 268ae6e, 3ffe68c, 263abe8, 44cd5eb, bef9ae6 | Grouped |
| pathrules `[...]` bracket classes | 19 Aug, git | SHIPPED | 0501e0c | Literal-bracket follow-up in era 3 |
| Proprietary LICENSE; PII scrub; public reference-only repo | 19 Aug, git | SHIPPED | 56348f1, 35f2ccb | |

## Era 2: efficiency (cost) addendum (24–26 Aug)

| Item | First seen | Status | Evidence | Notes |
|---|---|---|---|---|
| Efficiency addendum v1: fast-path default, risk-based review, tier model/effort policy | 24 Aug, git | SHIPPED | 6f2fea7 | D9/D10/D11; the CTO finding that these "exist only as commit prose" was resolved 19 Oct (events seq 602) |
| CFO/CTO audit response: self-inflicted gate gap closed, redundant gate-launch cost cut | 24 Aug, git | SHIPPED | 95977b8 | |
| Gate packets carry the actual patch | 24 Aug, git | SHIPPED | 5665cc7 | |
| Grouped gating (one launch per shared core) plus concurrency cap and `--detach` | 24 Aug, git | SHIPPED | 999146c, 1ad79f1 | |
| Capability registry promoted to `config/` | 24 Aug, git | SHIPPED | 68bfe7b | |
| No-ask permission to clone a registered repo | 24 Aug, git | SHIPPED | 4790169 | |
| Gate cost cut: role_overrides, tighter maxTurns, diff-first (ADR-004) | 25 Aug, git | SHIPPED | 81865fb | |
| Gate at the milestone/PR boundary (ADR-005) | 25 Aug, git | SHIPPED | f2fe3b1 | |
| Emergency handoff after a laptop force-reboot | 26 Aug, git | SHIPPED | 7e95154 | Docs only |

## Era 3: gate fixes (9 Sep to 17 Oct)

| Item | First seen | Status | Evidence | Notes |
|---|---|---|---|---|
| Gate roles get their own worktree/branch/claim; group launch bound to every task; regression tests | 9 Sep, git | SHIPPED | 230c068, 5744f55, 8c0a91b | |
| MERGED moves status, never downgrades DONE; a refused close is not a blocker | 9 Sep, git | SHIPPED | 9e03bb0, e4b7b5d | |
| Packet budget scales per group; budget 3500, loan repaid | 10 Sep, git | SHIPPED | 6d660a5, 3acb63e | |
| 14 infra commits: GATE_NO_VERDICT clears on resolve, literal-bracket globs, verdict bound to SHA, terminal-status rule, stale-session reaping, WORKER_EXITED dedupe, review restored as baseline gate, PM model doc, 3 vetted UX skills, stale-by-age, default-group gate launches + duplicate-staffing refusal, `escalate --list`, ESC-026 handoff threading + role turn budgets, join an open gate_group | 12–17 Sep on pen-test-skill-hardening | SHIPPED (via PR #7, 17–18 Oct, re-SHA'd) | Originals c1e3345..5a3901e. Main copies 55590e7, 27a5263, 62c196f, 11e987e, 543748c, 62ad361, 359fe22, e78c51c, bbb5dc8, 15e59f5, 8c41672, 2b87366, a56f118, e77c27a | `git cherry` shows all 14 as patch-equivalent. They sat unpushed for about a month |
| TOKEN_BUDGET loans for resolve-os TASK-243/255/259, raised and repaid | 28 Sep on pen-test-native-va | SHIPPED (re-SHA'd) | 92d89e2, 610b756 → 02670ac | Main packet.py holds both repayment comments |

## Era 4: pen-test (17 Sep to 24 Sep)

| Item | First seen | Status | Evidence | Notes |
|---|---|---|---|---|
| pen_test agent + skill v1 (owned methodology, 5 native probes) | 17 Sep, pen-test-skill-hardening | SUPERSEDED | b4194d4 | Replaced by the clean re-cut in PR #1 (f454523), which was built on 3acb63e |
| **Removal of pen_test's authorization gate** ("Authorization is optional") | 18 Sep, pen-test-skill-hardening | BUILT-UNMERGED (in effect rejected) | 05193db | Main still has the authorization check and points at `config/authorized-targets.yaml`. Do not merge |
| HyperVerge engagement: 14 infra targets, ESC-004..008, SCAN/PENTEST tasks, project JSONs, authorized-targets, 23 MB `skills/pen_test.zip`, `secret_scan_output.txt` | 19–22 Sep, pen-test-skill-hardening | BUILT-UNMERGED (deliberately excluded) | f65463f | todo.md "Operating notes" says to ignore hyperverge and keep ESC-004..008 unstaged. All 11 HV tasks were ABANDONED on 6 Nov (events 635–646) |
| Hardened pen_test: 13 probes, shared engine, full KB, engine catalog | 23 Sep, git | SHIPPED | f454523 (PR #1). The branch version f80aa43 is SUPERSEDED | |
| Strix parity + repeater, workflows, finding-validation | 23 Sep | SHIPPED | 69a0cf9 (PR #2) | |
| End-to-end exploitation as the evidence standard | 23 Sep | SHIPPED | 87aff0d (PR #3) | |
| Evidence must be real source data | 23 Sep | SHIPPED | b873736 (PR #4) | |
| Auth-wall attacks, backend discovery, Vercel/Next/BaaS playbook | 23 Sep | SHIPPED | b5facd0, 07bcbe9 (PR #5) | |
| Native probes for 5 web classes, network/infra VA (tls_probe, service_probe, `infra` workflow, network_va.md), mandatory evidence | 24 Sep, todo-netva.md | SHIPPED | def7adb (PR #6) | All 10 todo-netva items are checked, with a review. Follow-up still open: retrofit the 15 legacy web probes to `--evidence-dir` |
| resolve-os/WeCare VAPT authorization (18 Nov) + ESC-004..014 records | 19 Nov, git | LIVE-UNMERGED | 6dd0f00 | This commits ESC-004..008, which todo.md said would stay unstaged |

## Era 5: capability registry, video, cost and governance (16 Oct to 25 Oct)

| Item | First seen | Status | Evidence | Notes |
|---|---|---|---|---|
| Capability registry: fork/clone infra, loadable skill catalog, image-gen stack | 16 Oct, pen-test-native-va | SHIPPED | fbcd39a → 64e1334 (PR #8) | Same diffstat |
| video-editor agent + motion-graphics-video skill + launch-video lessons | 17 Oct, pen-test-native-va | SHIPPED | cc20a6a → ee342bd (PR #8) | |
| Curator registry update, worktree read-access fix, vendored motion skills | 18 Oct | SHIPPED | 8ff43e0 | |
| VIDEO-LAUNCH-01 (30s launch video), task in company-os's own event log | 17 Oct, events seq 513 | ABANDONED | Events 531 (blocked on sensitive-file writes), 566 (escalation, ESC-009) | ABANDONED 6 Nov |
| BYO-model harness seam; resting-task watchdog; agent-permissions doc | 19 Oct | SHIPPED | aa5a0eb | |
| Codex as second harness; self-service skill authoring; team bundles; untrusted-review isolation (image build-tested) | 19 Oct | SHIPPED | 82f23a9, 7367487 | |
| Pin 76 cloned registry entries to SHAs | 19 Oct | SHIPPED | 834f095 | |
| 5-week-dormant review-gate drift + codex bug | 19 Oct | SHIPPED | 4110ab9 | |
| Audit of 27 open advisory findings (2 fixed, 20 closed) | 19 Oct, events 587–612 | SHIPPED | 4a31c4a | |
| ESC-009 resolved: root cause was workspace trust | 19 Oct | SUPERSEDED | 0fbd8f4 | It recurred 10 Nov. The real cause (plugin dir inside the repo) is fixed in 5227028, which is LIVE-UNMERGED |
| Task- and turn-level cost attribution; runs with tokens but no cost surfaced | 19 Oct | SHIPPED | caf86c0, 27e4cbe | |
| Gates trigger on context (presentational-path downgrade) | 19 Oct | SHIPPED | f208e33 | |
| Skill taxonomy, paperclip/ruflo registered, ECC qa edge cases, 4 ECC orchestration mechanisms + gate-bypass fix | 21 Oct | SHIPPED | 343d66f, 141ee08, 6cdd62d | |
| **todo.md Phase 1** Reliability: token backfill + integrate NameError | 21 Oct, todo.md | SHIPPED | baf0d74 | All [x] items verified on main |
| Phase 2 harness contract formalised | 21 Oct, todo.md | SHIPPED | baf0d74..f920f94 range (test_harness) | |
| Phase 2: Antigravity (agy) adapter | 21 Oct, todo.md [ ] | SUPERSEDED | f33bcef (agy-json adapter), 9e7e6be ("Park agy") | The unchecked box is stale. Later built, then parked |
| Phase 2: per-role/per-task budget kill-switch | 21 Oct, todo.md [ ] | PLANNED (deferred) | No per-role keys in config/budgets.yaml | Cost attribution (caf86c0) exists. The kill-switch does not |
| Phase 3: ADR-006 goal hierarchy + test-lesson quarantine (278 entries) | 21 Oct, todo.md | SHIPPED | a3e20be, 3952648, 9bfc33f. Events 621–624 (G-001..G-003 defined) | |
| Phase 3: README for `company goal` / `quarantine-lessons` | 21 Oct, todo.md [ ] | SHIPPED (box stale) | 3427fe1 | |
| Phase 4: resolved work and lessons surfaced at plan time | 21 Oct, todo.md | SHIPPED | b62d53a | |
| Phase 5: CLI JSON contract doc | 21 Oct, todo.md | SHIPPED | f920f94 | |
| Phase 5: 3 CLI-JSON findings (ranking lost, progress as string, `--json` inconsistency) | 21 Oct, todo.md [ ] | SHIPPED (box stale) | 82ec88a "BREAKING: ranked lists; +progress_pct; +--json everywhere" | |
| Phase 5: departmental non-engineering execution and connectors | 21 Oct, todo.md [ ] | ABANDONED (deliberately not done) | — | An explicit decision in the todo review |
| Phase 6: event-log durability (backup, integrity, torn-tail refusal) | 22 Oct, todo.md | SHIPPED | 0830a04 | |
| Phase 7: OS sandbox for workers/advisors + owned_globs at merge | 22 Oct, todo.md | SHIPPED | d853ebc | Open known-unknown: `git update-ref` from a worktree |
| Phase 7: routines as events (cron) | 22 Oct, todo.md | SHIPPED | 1762334 | No real routine defined yet |
| Phase 7: lesson `source_ref` provenance + `lesson --search` | 22 Oct, todo.md | SHIPPED | 9fd6b92 | |
| Phase 7: capability catalog surfaced at plan time + CAPABILITY_LOADED | 22 Oct, todo.md | SHIPPED | a8f40fe | |
| git-tracking advice follow-up | 22 Oct | SHIPPED | 12869d1 | |
| Auto capability selection A–D (sync skip, `capability prepare`, CLI, PM wiring) | 24 Oct, todo.md | SHIPPED | 8b14ab6 | |
| Auto capability selection E: full suite | 24 Oct, todo.md [ ] | SHIPPED (box stale) | 8b14ab6's message: "full suite 884, green" | Its review says "in progress" |
| Goal router 1–6 (capability-map, playbooks, router, `explain`, PM intake, tests) | 24 Oct, todo.md | SHIPPED | 8b14ab6 | |
| Goal router 7: full suite | 24 Oct, todo.md [ ] | SHIPPED (box stale) | 8b14ab6 (884 green) | |
| Router fixes + 3 native skills (motion-as-code, opportunity-research-loop, trading-research-loop) + re-audit | 24 Oct, todo.md | SHIPPED | 8b14ab6 (doc/CAPABILITY-ROUTER-FIXES.md) | |
| Router pushed to 9.5 (composes_with, signals, personalization gap) | 24 Oct, todo.md | SHIPPED | 8b14ab6 | |
| Router reachability gaps (video-editor/REA/legal), route-outcome feedback, CI/pre-commit guardrail | 30 Oct, git | SHIPPED | cd6d015 | Not in todo.md |
| Instagram agent skill + reel-editor doctrine | 25 Oct, git | SHIPPED | b56c28f | Not in todo.md |
| Coordination board for concurrent subagents (KNOWN_GAPS #7) | 30 Oct, git | SHIPPED | b5de323 | Not in todo.md |

## Era 6: harness-agnostic M0–M5 (30 Oct to 6 Nov)

| Item | First seen | Status | Evidence | Notes |
|---|---|---|---|---|
| M0 safe worktree lifecycle (7/7) | 30 Oct, todo.md | SHIPPED | 131b7b5 | |
| M1 one normalized result per harness (6/6) | 30 Oct, todo.md | SHIPPED | 8e065ea | |
| M2 guard parity, no launch without guards (6/6) | 30 Oct, todo.md | SHIPPED | 3f64704 (+ live smoke in f33bcef) | |
| M3 harness registry/catalogue, agy adapter, codex live-verified (5/5) | 31 Oct, todo.md | SHIPPED | 335fe6e, f33bcef | codex `--output-schema` verified but not wired into argv |
| Live-batch gap fixes 1–6 (codex `.codex` refusal, `harnesses --smoke`, park agy) | 31 Oct, todo.md | SHIPPED | da7032c, 9e7e6be | |
| Found, not fixed: (a) hooks fire twice, (b) structured_output null | 31 Oct, todo.md | SHIPPED (later) | 4a0265b "fire each guard once, return structured_output" | The todo text still says "not fixed" |
| M4 BYO keys, gated by classification (8/8) | 31 Oct, todo.md | SHIPPED | 32fd814 | |
| M5 1–4: `company consult`, PM routes through `company`, neutral brief, tests | 31 Oct, todo.md | SHIPPED | 9564b80 | |
| M5 5: live run 1 (PM claude, backend codex) | 1 Nov, todo.md | SHIPPED (run done, 7/7 pass) | Scratchpad script. No commit | Evidence lives only in todo.md |
| M5 6: live run 2 with PM = codex | 31 Oct, todo.md [ ] | PLANNED | — | FIRST-PRINCIPLES-REVIEW (untracked) recommends freezing harness-agnostic work |
| M5 7: acceptance from events/state | todo.md [ ] | PARTIAL | Run 1 passed all 7 checks; run 2 not run | |
| M5 8: docs "As built (M5)" | todo.md [ ] | PLANNED | docs/HARNESS-AGNOSTIC-MIGRATION.md:13 still says "M5 not started" | |
| codex workers can't commit (gitdir outside writable root) | 1 Nov, todo.md "(open)" | PLANNED | No writable-root fix in harness.yaml/harness.py | |
| ae-builder → video-editor (4/4) | 1 Nov, todo.md | SHIPPED | 4a914e2 (6 Nov) | |
| Gate workers may reach localhost (Postgres lane) | 6 Nov, git | SHIPPED | e555d96 | Cites "ESC-013", but company-os's own ESC-013 is a different escalation (gate_services, 19 Nov). This one belongs to another repo |
| Refuse id-less escalations; sync self-hosted `.company/config`; doctor "N not pushed" | 6 Nov, git | SHIPPED | 089f560, 840ef38, 702960a | |
| Mass-abandon of 12 stale tasks (11 HyperVerge + VIDEO-LAUNCH-01) | 6 Nov, events 635–646 | ABANDONED | `.company/tasks/*.json` | |

## Era 7: November (10–19 Nov)

| Item | First seen | Status | Evidence | Notes |
|---|---|---|---|---|
| One-line installer plan (ESC-010 = B opencode free tier, ESC-011 approved) | 10 Nov, todo.md + events 648–651 | PLANNED (plan committed) | 82135e6 (= origin/main) | All 9 todo steps are unchecked |
| INSTALL-1: one-line installer with assistant choice | 10 Nov, events 652 | PARTIAL (BLOCKED) | Worktree `.company/worktrees/INSTALL-1` has **staged, uncommitted** get.sh, tools/install/merge_opencode_config.py, ready_check.sh, tests/test_install_helpers.py. Event 673 | Blocked by the ESC-009 recurrence (sensitive-file refusal). The unblocking fix 5227028 is LIVE-UNMERGED. Never re-run |
| PLATFORM-2: Company OS runs as orchestrator on the chosen platform | 10 Nov, events 655 | PLANNED (WAITING on INSTALL-1) | Event 672; worktree is clean | |
| OPENCODE-GUARD-3: live-verify opencode 2.2.2 as a guarded harness | 10 Nov, events 658 | PLANNED (BLOCKED) | Event 674; worktree is clean | Needs live checks Riyan runs. The sandbox cannot bind ports |
| Tests skip, not fail, when tmux/ps/external are unavailable | 10 Nov, git | SHIPPED (unpushed) | a746ddc | Main is 1 ahead of origin |
| Self-hosted workers get a plugin dir outside the repo (real ESC-009 cause) + review fixes | 10 Nov, git | LIVE-UNMERGED | 5227028, b2ba04c (fix/self-hosted-plugin-root, also in the hardened branch) | Unblocks INSTALL-1/OPENCODE-GUARD-3. Code and security consults ran 10 Nov (events 676–679) |
| Workload-based worker model (tier2_retry opus on rebuild) + auto-clean landed worktrees + PM no sleep-poll | 19 Nov, ESC-012 | BUILT-UNMERGED | 0da9bf9 (fix/pm-cost-and-stale-worktrees; also inside feat/gate-services) | **Not in the live branch.** ESC-012's resolution says "implemented in 0da9bf9", yet it is not running |
| gate_services v1 (start a gate's DB outside the sandbox, finos ESC-239) | 19 Nov, git | SUPERSEDED | f11e1c3 (feat/gate-services) | Replaced by 82dc3ef |
| gate_services hardened (main-checkout trust boundary, snapshot via main gitdir, smudge-filter PoC, project.yaml gated) | 19 Nov, ESC-013 | LIVE-UNMERGED | 82dc3ef | ESC-013 resolved ("commit everything") |
| ESC-014: a worktree `.git` can repoint a gitdir with diff.external/textconv/fsmonitor (porcelain diff) | 19 Nov, events 687 | UNKNOWN (likely partly addressed by 82dc3ef for gate_services only) | `.company/escalations/ESC-014.md` | Broader class, not confirmed fixed elsewhere |
| ESC-015: global rules contradict across project memories | 19 Nov, events 689 | PLANNED (open, untracked file) | `.company/escalations/ESC-015.md` (untracked) | From docs/FIRST-PRINCIPLES-REVIEW.md (untracked) |
| First-principles review doc | 19 Nov, working tree | UNKNOWN (uncommitted) | docs/FIRST-PRINCIPLES-REVIEW.md, untracked | |

---

## (a) Work that exists only on unmerged branches

| Branch | Commits not on main | Contents | Verdict |
|---|---|---|---|
| feat/gate-services-hardened (checked out, live) | 5227028, b2ba04c, 6dd0f00, 82dc3ef | Self-hosted plugin-dir snapshot (ESC-009 root cause) + review fixes; resolve-os/WeCare VAPT authorization + ESC-004..014 records; hardened gate_services | LIVE-UNMERGED. Merge candidate; needs a decision on committing ESC-004..008 |
| fix/self-hosted-plugin-root | 5227028, b2ba04c, 6dd0f00 | A strict subset of the hardened branch | Redundant; delete once hardened merges |
| fix/pm-cost-and-stale-worktrees | 0da9bf9 | tier2_retry model ladder, `worktrees._assess` "landed" removable, detached `company cleanup` from `cmd_staff`, PM no-sleep-poll guidance | BUILT-UNMERGED. **Missing from the live branch.** Needs a merge or cherry-pick |
| feat/gate-services | 0da9bf9, f11e1c3 | 0da9bf9 + gate_services v1 | SUPERSEDED (v1 replaced by 82dc3ef; 0da9bf9 is still separately needed) |
| pen-test-skill-hardening | b4194d4, 05193db, f65463f, f80aa43 (14 infra commits equivalent to main) | pen_test v1 (superseded); **authorization-gate removal**; HyperVerge engagement artefacts incl. 23 MB zip + secret_scan_output.txt; pre-PR hardening (superseded by PR #1) | Do not merge. Archive or delete. The gate removal and the engagement data are hazards |
| pen-test-native-va (local + origin) | 92d89e2, 610b756, fbcd39a, cc20a6a | All landed on main under new SHAs (02670ac, 64e1334, ee342bd) | SUPERSEDED; safe to delete |
| pen-test-skill-clean (local at 07bcbe9) and origin/pen-test-* (5 branches) | none | Merged via PRs #1–#5 | Stale refs; safe to delete |
| task/1-one-line-installer-with-assistan, task/2-…, task/3-… | none (all at 82135e6) | INSTALL-1 has staged, uncommitted work in its worktree | Live task worktrees |

Stray worktrees: `wt-cost` and `wt-gs` live in another Claude session's /private/tmp scratchpad. A reboot or tmp cleanup would leave them as prunable git worktree entries.

## (b) todo.md items still open (genuinely)

1. Phase 2: per-role/per-task budget kill-switch (deferred).
2. Phase 5: departmental non-engineering execution and connectors (deliberately not done).
3. M5 #6: live run 2 with PM = codex.
4. M5 #7: acceptance for run 2. Run 1 passed.
5. M5 #8: migration doc "As built (M5)". The doc still says "M5 not started".
6. M5 note: codex workers cannot commit (gitdir outside the writable root).
7. M3: codex `--output-schema` not wired into argv.
8. Phase 7: whether `git update-ref` on another branch from a worktree is possible (known-unknown).
9. Installer steps 1–9 (get.sh, assistant choice, opencode free path, daemon re-verify, ready check, codex path, tests, README, gates). Partial uncommitted code exists in the INSTALL-1 worktree. Step 1 also requires main to be pushed (the plan said 18 commits; now it is 1).
10. todo-netva follow-up: retrofit the 15 legacy web probes to `--evidence-dir`.
11. ae-builder: gravity-influence inconsistency (33.3/33.3 vs 28.8/37.8), noted and not resolved.

Checkboxes that are stale (unchecked, but done per git): Phase 2 agy adapter (built in f33bcef, then parked in 9e7e6be), Phase 3 README (3427fe1), Phase 5 three JSON findings (82ec88a), auto-capability E and goal-router 7 "full suite" (8b14ab6, 884 green), and M3 "found, not fixed" (a)/(b) (4a0265b).

## (c) Inconsistencies between trackers and git

1. **0da9bf9 is described as implemented but is not live.** ESC-012's resolution (event 685) says "Implemented as tier2_retry in 0da9bf9". The checked-out feat/gate-services-hardened branch was built from main without it, so the live CLI has no tier2_retry and no automatic cleanup of landed worktrees.
2. **ESC-004..008 committed against a standing instruction.** todo.md "Operating notes" says ESC-004..008 and authorized-targets stay unstaged ("ignore anything related to hyperverge"). 6dd0f00 (live branch) commits ESC-004..014 and edits authorized-targets.yaml.
3. **ESC-013 name collision.** e555d96 (6 Nov) and the todo.md M3 live batch cite "ESC-013" for the localhost/sandbox change. company-os's own ESC-013 (19 Nov) is "Commit gate_services". The earlier reference is to another repo's escalation and is ambiguous in this log.
4. **ESC-009 marked resolved too early.** Resolved 19 Oct (0fbd8f4, "workspace trust"). It recurred 10 Nov and blocked INSTALL-1/OPENCODE-GUARD-3. The real fix (5227028) is not on main, and the ESC-009 record was not reopened in events.
5. **M5 status conflicts.** todo.md records M5 build plus live run 1 as passing (1 Nov). docs/HARNESS-AGNOSTIC-MIGRATION.md:13 still says "M5 not started". FIRST-PRINCIPLES-REVIEW (untracked) recommends freezing it.
6. **Stale "pushed" claims.** The Phase 6/7 reviews say commits are "not yet pushed". The installer plan says "18 local commits" need pushing. In fact origin/main = 82135e6 and only a746ddc is unpushed, so these notes are out of date.
7. **Stale checkboxes.** Six unchecked boxes were done by later commits (listed under (b)). The auto-capability review still says "in progress".
8. **Work that is in git but in no tracker:** cd6d015 (router reachability + CI guardrail), b56c28f (Instagram skill), b5de323 (coordination board), 089f560/840ef38/702960a (6 Nov hygiene), e555d96, a746ddc, and everything on 19 Nov (gate_services, model ladder) apart from escalations. todo.md has no entries after the 10 Nov installer plan.
9. **Deleted gate on an unmerged branch.** 05193db ("pen_test gate remove", which sets "Authorization is optional") sits on pen-test-skill-hardening. Main kept an authorization check, so trackers and main agree, but the branch is a merge hazard and is not recorded anywhere as rejected.
10. **Tasks the task view leaves stuck.** INSTALL-1 (BLOCKED) holds staged-but-uncommitted files in its worktree. The safe-worktree lifecycle (M0) protects them, but no event records that partial work exists beyond the event-673 reason text.
11. **Uncommitted tracker change.** tasks/lessons.md is modified (+4 lines) and uncommitted on the live branch.
