# Company OS — Conversation-History Tracker (Stream C: Claude Code session history)

Scope: plans, decisions and commitments made in Claude Code sessions (the "conversation history" stream),
with emphasis on items that may never have reached repo docs. Read-only investigation.

Sources (all under `~/.claude/projects/`):
- Main company-os sessions: `c8b6a95c` (2026-09-23 pentest), `593ee469` (2026-10-16→22, the big build), `8fc4c4ae` (2026-10-24→11-01), `6dfd7152` (2026-11-06→19), plus probes `54ee8488`/`516c4f98`.
- Cross-referenced from other project dirs (dev, trade-ai, resolve-os, ht-workspace) where the free-LLM / harness idea also came up.
- Repo ground-truth: `git -C /Users/User/dev/company-os log --all`, branch containment, working tree, `.company/escalations/`, `.company/worktrees/`.

Short session ids used below: **5936** = `593ee469`, **8fc4** = `8fc4c4ae`, **6dfd** = `6dfd7152`, **c8b6** = `c8b6a95c`.
"On main" was checked with `git merge-base --is-ancestor <sha> main`. Current checked-out branch = `feat/gate-services-hardened`.

---

## THE "FULL REDESIGN" — what Riyan is actually remembering

There is **no single "full redesign" session**. What Riyan remembers is the sum of **two overlapping redesign arcs**, both real:

1. **The agent-agnostic / BYO-model harness** (5936 + 8fc4, 2026-10-19 → 10-31). Turning company-os from a
   Claude-Code-exclusive tool into a backend-agnostic harness + orchestrator. This is **largely SHIPPED on main**.
2. **The "free / payless install" redesign** (6dfd, 2026-11-10). A one-line installer that asks *which* coding
   assistant you use, with a **free tier (opencode + key-free / free-Groq-70B models)** so a beginner with no paid
   Claude can use company-os. This is **approved but NOT shipped** — plan on main, implementation sits
   **uncommitted in a worktree**.

Sub-threads ("other stuff"): hooks/guard-parity across harnesses, model-by-workload automation, the capability/skills
registry redesign, and the master-prompt "Universal Autonomous AI OS" phase plan. Tables below.

---

## THEME A — Agent-agnostic / BYO-model harness

| Item | Discussed (date, sid, project) | Decision/commitment (quote) | Status | Evidence | Notes |
|---|---|---|---|---|---|
| Make company-os BYO-model, not Claude-exclusive | 10-19 5936 company-os | "make company-os as BYO - model rather than a claude-code exclusive one" | SHIPPED | `aa5a0eb` BYO-model harness seam; `tools/company/harness.py`, `config/harness.yaml`, `doc/BYO-MODEL.md` (all on main) | The seam: `default: claude`, per-role override, no worker.py edit to add a backend. |
| Normalized per-harness worker result (M1) | 10-19→31 8fc4 | master-prompt Phase 2 "universal execution core" | SHIPPED | `8e065ea` harness M1 (on main) | — |
| Guard parity across harnesses, no launch without guards (M2) | 10-31 8fc4 | — | SHIPPED | `3f64704` M2 (on main) | — |
| Harness registry: detect installed CLIs, verify capabilities, refuse unverified (M3) | 10-31 8fc4 | — | SHIPPED | `335fe6e`, `f33bcef`, `da7032c`; `company harnesses --smoke` (on main) | — |
| Second real harness: **Codex** | 10-19→22 5936/8fc4 | "go all in... phased and steady" | SHIPPED | `82f23a9`; `tools/company/adapters/codex_adapter.py`, `codex.py` (on main) | Validated live against a real cfo-advisor run. Refuses codex in repos shipping `.codex/` hooks. |
| **BYO-key model providers, gated by data classification (M4)** | 10-31 8fc4 | "it should use any free LLM api key i give" | SHIPPED | `32fd814`; `config/providers.yaml`, `tools/company/providers.py`, `doc/BYO-MODEL.md` (on main) | Free third-party providers capped at INTERNAL data classification. |
| **Antigravity (`agy`) harness** | 10-21 5936; 10-22 ("leave AGY, fix others"); 10-24 | "can company-os run on Antigravity cli - how do i set it up?" | PARTIAL / parked | `tools/company/adapters/agy.py` exists; `9e7e6be` "Park agy: its guard works, its sandbox doesn't contain the shell"; output adapter in `f33bcef` | Blocked: exact cost-field JSON never captured (Riyan on a different laptop); sandbox can't confine the shell. Riyan said "leave AGY" 10-22. Effectively **parked, not delivered.** |
| **opencode as a harness** | 10-31 8fc4; 11-10 6dfd | "why is opencode indexing?"; later chosen as free-tier default | PARTIAL | `config/harness.yaml` has an `opencode` block, but every risky capability = UNKNOWN; "No blocking pre-tool hook found on v2.2.2... can never be guards-shim" | Registered/verified-live but **not staffable for gated workers**. Its daemon snapshotted the whole home dir at ~45% CPU in testing. |
| Generic 3rd-backend template | 10-31 8fc4 | — | SHIPPED (as template) | `config/harness.yaml` commented `generic-example:` block | Deliberately commented, not guessed. |

---

## THEME B — Free / payless CLI coding (the 2026-11-10 "install redesign")

| Item | Discussed (date, sid, project) | Decision/commitment (quote) | Status | Evidence | Notes |
|---|---|---|---|---|---|
| One-line installer that asks **which coding assistant** (Claude / Codex / Free) | 11-10 6dfd | "compmay os should be something we can install in CLI and it should ask - which coding assistant you are going to use" | PARTIAL (approved, uncommitted) | Plan commit `82135e6` on main + `task/1/2/3` branches (0 commits ahead of main). Implementation **staged but never committed** in `.company/worktrees/INSTALL-1/`: `get.sh`, `tools/install/merge_opencode_config.py`, `tools/install/ready_check.sh`, `tests/test_install_helpers.py` | README "Install" still documents only the old Claude-only `./install.sh`. |
| **Free tier = opencode** with key-free + optional free-Groq-70B models | 11-10 6dfd | "free tier should default pick opencode"; chose option **B**; "some may not have a paid claude at all" | PARTIAL / approved | ESC-011 resolved ("good to go", Riyan 11-10); `merge_opencode_config.py` (staged) writes a managed `opencode/` or `groq/` default model | The working code exists only in the INSTALL-1 worktree, unmerged 9 days later. |
| LiteLLM proxy routing to free Groq/Cerebras 70B | 11-10 6dfd (ESC-010 option A); also 10-24 trade-ai "litellm... 7B tokens for free" | ESC-010 A was "recommended" but Riyan picked B | ABANDONED | ESC-011 title: "LiteLLM dropped because opencode doesn't need it" | Explicitly dropped. |
| Fully-local Ollama option (no signup) | 11-10 6dfd | ESC-010 option C | PLANNED (not chosen) | ESC-010.md option C | Rejected for beginners (70B needs ~40GB RAM). |
| "after that company-os becomes **harness + orchestrator** based on the platform they pick" | 11-10 6dfd | direct quote | PARTIAL | Depends on the unmerged installer; harness seam itself is shipped (Theme A) | The orchestrator half exists; the "pick platform at install" half is the uncommitted worktree. |
| Use free-LLM repos (freellmapi / "7B tokens free", litellm) so Claude sessions aren't exhausted | 10-16 5936 ("freellmapi... use along with litellm"); 10-24 trade-ai | "use this along with litellm repo for all tasks so we dont exhaust out our claude session" | SUPERSEDED | Folded into `providers.yaml` BYO-key (Theme A M4); the free-repo-as-router idea was superseded by opencode/providers | Much of this thread lived in trade-ai, not company-os. |

---

## THEME C — Hooks / guards

| Item | Discussed | Decision/commitment | Status | Evidence | Notes |
|---|---|---|---|---|---|
| PreToolUse ownership + branch-protect guard hooks | throughout 5936/8fc4 | pre-existing contract | SHIPPED | `hooks/protect_branches.py`; `blocking_pre_tool_hook: SUPPORTED` for claude in harness.yaml | Core safety layer; installed user-scope by `install.sh`. |
| Guard-shim parity so non-Claude harnesses get the same guards | 10-31 8fc4 | "Guard parity across harnesses; no launch without guards" | SHIPPED (claude, codex) / PARTIAL (agy) / BLOCKED (opencode) | `3f64704`; codex guards pass; agy guard works but sandbox doesn't contain shell (`9e7e6be`); opencode has no blocking pre-tool hook | opencode can only ever run as `external` (ungated), per harness.yaml. |
| git **pre-commit hook + CI** workflow | 10-30 8fc4 | — | SHIPPED | `cd6d015`; `.github/workflows/tests.yml`; `core.hooksPath tools/git-hooks` | Pre-commit runs full suite (~2 min). |
| Refuse codex in repos shipping `.codex/` hooks (hook-trust) | 10-31 8fc4 | — | SHIPPED | `da7032c` | — |
| Dedicated **opencode guard shim** (OPENCODE-GUARD worktree) | 11-10 6dfd | investigate whether a blocking hook exists | ABANDONED (negative result) | `.company/worktrees/OPENCODE-GUARD-3/`; harness.yaml note "v1's tool.execute.before is absent from the binary" | Concluded no blocking pre-tool hook on v2.2.2 → shim impossible. |

---

## THEME D — Automation

| Item | Discussed | Decision/commitment | Status | Evidence | Notes |
|---|---|---|---|---|---|
| **Model-by-workload auto-staffing** (sonnet-first, opus on rebuild) + auto-clean landed worktrees | 11-19 6dfd | "staffed workers to choose models wisely based on the workload"; "regular build... first builds it with sonnet... plan is made in opus" | **LIVE-UNMERGED** | `0da9bf9` (author Riyan, 11-19) on `feat/gate-services` & `fix/pm-cost-and-stale-worktrees`, **NOT on main**; `staffing.yaml` `tier2_retry` row | This is the newest redesign piece; lives only on branches. |
| Resting-task / hang watchdog | 10-19→22 | master-prompt Phase 1 reliability | SHIPPED | `aa5a0eb` "resting-task watchdog" (on main) | — |
| Scheduled **auto-fork of 46 repos after 2 hrs** (CronCreate one-shot) | 10-16 5936 | "make sure to fork them after 2 hrs" | ABANDONED / UNKNOWN | one-shot cron `16 12 16 10 *`, session-only; GitHub fork abuse-limit never cleared; repos cloned-from-upstream, not forked | Job dies with the session; no evidence forks ever completed. `forked_to:` fallback to `source:`. |
| Auto-backup of the event log | 10-31 8fc4 | — | PLANNED (deliberately deferred) | todo.md Phase 6: "Auto-backup deliberately left manual-only" | Manual `company` backup only. |
| Auto-clone relevant skills/repos per project without being told | 10-24 8fc4 | "company-os should automatically... clone relevant skills and repos on project level and use them" | PARTIAL | `tools/capability.py prepare()/prepare_unit()`; `company capability prepare/route`; clones missing ≤3 T0–T3 skills, never T4 | Auto-selection exists; full "decide and clone on its own" is bounded/gated, not fully autonomous. |

---

## THEME E — Capability / external-skills redesign (the earlier "redesign")

| Item | Discussed | Decision/commitment | Status | Evidence | Notes |
|---|---|---|---|---|---|
| Wire in ~50 shared GitHub repos as loadable skills (not just referenced) | 10-16 5936 | "wire in everything and let every skill and agent know they exist"; "every skill and script in /external should be loadable - not just referenced" | SHIPPED | `config/capability-registry.yaml` (~120 entries), `config/capability-index.yaml` (~1,791 units), `tools/sync_external_capabilities.py`, `tools/build_capability_index.py`, `tools/capability.py` | 1200+→1791 loadable units. |
| Fork repos to riyanbeski2002 (so a clone gets them) | 10-16 5936 | "fork them - they are all public repo" | PARTIAL / SUPERSEDED | 9 of 46 forked before GitHub abuse-limit; rest clone-from-upstream; registry `pinned_commit` SHAs | Fork plan superseded by pinned upstream clones + sync script shipped to others. |
| Goal router: turn any goal into a gated route (capability-map + playbooks) | 10-29→30 8fc4 | "company-os still acts like an evidence system, rather than a super-orchestration layer" | SHIPPED | `cd6d015`; `config/capability-map.yaml`, `config/playbooks.yaml`, `tools/capability_router.py`, `ROUTE_OUTCOME` event | Closed video-editor/REA/legal reachability gaps. |
| Nested skill structure (category → sub → standalone) | 10-21 5936 | "use a proper nested skill structure... so when we say design we know all skills available in one place" | SHIPPED (structural) | capability-map `provides` tags + `skills/<id>__<name>` symlinks | — |
| Port best agents/skills from paperclip, ECC, ruflo | 10-19→21 5936 | "agents and skills from paperclip, ECC and ruflo to be ported" | PARTIAL | REA run on paperclip; 4 ECC/paperclip reliability mechanisms ported (`6cdd62d`) | Selective port, not wholesale. |
| In-house "point at a site/video/reel/app → recreate a tailored (not photocopy) version" skill | 10-16/10-17 5936 | "i should be able to point to a website, a section, a video, a reel, an app and instantly... recreate our own tailored version without looking like a photocopy" | PLANNED | No dedicated skill; REA + ReelMimic registered but REA "repeatedly fails to staff and execute" (10-29) | Recurring ask, never became a first-class skill. |
| In-house image-generation skill (so Eden doesn't need nano-banana/ChatGPT) | 10-16 5936 | "so that for projects like eden, we dont depend on nano banana or chatgpt for images" | PLANNED/UNKNOWN | 5 basic image repos registered reference-only | No evidence a built-on-top in-house skill shipped. |

---

## THEME F — Master-prompt "Universal Autonomous AI Operating System" (phases 0–6)

| Item | Discussed | Decision/commitment | Status | Evidence | Notes |
|---|---|---|---|---|---|
| Phase 1 reliability foundation | 10-22 8fc4 | "go all in - but in phased and steady manner... use opus 5.5" | SHIPPED (scoped) | todo.md Phase 1 all `[x]`; `tools/company/backfill.py`, 27 tests | 2 of 3 "known issues" were already fixed. |
| Phase 2 universal execution core | — | — | SHIPPED (= Theme A harness) | — | — |
| Phase 3 organizational OS (goal hierarchy) | — | — | SHIPPED (core) | `ADR-006`, `tools/company/goals.py`, `company goal` | README entry for `company goal` "not yet done" (todo.md). |
| Phase 4 intelligence/skills/memory | — | — | SHIPPED (scoped) | `find_duplicate_staffing()` fix | Most found already-real. |
| Phase 5 control plane: backend API + web dashboard | 10-21 8fc4 | Riyan decision 10-21: "keep GOAL.md as-is. No server or UI" | ABANDONED | todo.md Phase 5; `doc/integrations/cli-json-contract.md` shipped instead | Architectural conflict found; server/UI dropped. |
| Phase 6 production hardening | — | — | SHIPPED (scoped) | 31 new tests incl. SIGKILL-mid-append crash test | — |
| Migrate company-os to Rust | 10-29 8fc4 | "company-os is mostly python right? can we migrate to rust?" | ABANDONED | Answered no — stay stdlib Python (orchestration/glue, not CPU-bound) | — |

---

## (a) The redesign: full intended scope and what share was built

Intended scope (as Riyan voiced it across Oct 19 – Nov 19):
1. Backend-agnostic harness (any coding-agent CLI, not just Claude). **BUILT.**
2. BYO / free model keys, data-classification-gated. **BUILT (M4).**
3. Second+ real harnesses: Codex **BUILT**; Antigravity **parked**; opencode **registered but ungated**.
4. Guard/hook parity so every harness is safe. **BUILT for Claude+Codex; impossible for opencode; agy parked.**
5. One-line installer that asks which assistant, with a **free tier for people with no paid Claude**. **APPROVED, NOT MERGED — code sits uncommitted in a worktree.**
6. "company-os becomes harness + orchestrator on whatever platform you pick." Orchestrator **BUILT**; the install-time platform pick is the **unmerged** half.
7. Automation: model-by-workload staffing (**on a branch, unmerged**), watchdog (**built**), auto-fork (**abandoned**), auto-backup (**deferred manual**).
8. Capability/skills registry + goal router. **BUILT.**
9. Master-prompt phases 1–6. **Built/scoped; Phase 5 server/UI and Rust abandoned by Riyan.**

Rough share built: the **harness + capability + orchestrator core is ~80–90% shipped on main.** The piece Riyan
is most likely thinking of as "never deployed" — the **free / payless one-line installer with assistant choice** —
is the clearest gap: **planned, approved ("good to go"), and left uncommitted in `.company/worktrees/INSTALL-1/`.**
The **model-by-workload** automation (newest, 11-19) is also real but **only on branches, not main.**

## (b) Commitments made to Riyan that were never delivered

1. **Free-tier opencode installer** — Riyan approved it "good to go" (11-10, ESC-011). 9 days later the implementation
   is still staged-uncommitted in a worktree; README documents only the old Claude-only installer. **Biggest gap.**
2. **Antigravity (`agy`) harness** — researched and half-built after "how do i set it up?"; parked on a sandbox
   limitation and a missing cost field. Never finished (though Riyan did say "leave AGY" on 10-22).
3. **Auto-fork the 46 repos "after 2 hrs"** (10-16) — scheduled as a session-only cron that cannot outlive the
   session; no evidence the forks ever completed. Repos remain upstream clones.
4. **README/docs entry for `company goal`** — todo.md flags it "Not yet done."
5. **In-house "recreate any site/video/reel tailored, not a photocopy" skill** (REA/ReelMimic) and the **in-house
   image-generation skill for Eden** — repeatedly requested, never became first-class; REA kept failing to staff.
6. **Model-by-workload staffing** — built 11-19 but left on `feat/gate-services`/`fix/pm-cost`, not merged to main.

## (c) Items discussed that appear nowhere in repo docs (main)

- The **free / opencode / assistant-choice installer**: lives only in `ESC-010`/`ESC-011` and the INSTALL-1 worktree.
  README's "Install" section is unchanged (Claude-only). Not in any committed doc on main.
- **Model-by-workload / sonnet-first-then-opus-on-rebuild** policy: only in the `0da9bf9` commit message and
  `staffing.yaml` on branches; not in a narrative doc on main.
- **Antigravity parking rationale**: only in `harness.yaml` comments and `tasks/lessons.md`, not a standalone doc.
- **The 2-hr auto-fork cron** and its failure: only in conversation + registry `forked_to:` fallbacks.
- **LiteLLM-dropped / Ollama-rejected** decisions: only in ESC-010/011, not surfaced in README or BYO-MODEL.md.
