# terminal-app: build plan

*23 Nov 2026 (revised the same day with Riyan's answers to ESC-027 Q1–Q6 and the ESC-029 licence decision). Planner: Opus. Builders: Sonnet Tier-2 workers. One gate round (Sonnet) per phase. Failed tasks get an Opus re-review.*
*Spec: [`spec.json`](spec.json). 16 tasks:*
- *Phase A: 9 tasks, TA-01..08 plus the conditional TA-09.*
- *Phase B: 4 tasks, TB-01..04.*
- *Phase C: 3 tasks, TC-01..03.*

*Field names match `docs/refactor/spec.json` exactly. I checked overlap pairwise with `staffing._glob_intersections`: tasks with no dependency path between them have disjoint `owned_globs` (0 overlaps). The largest task is about 1,920 tokens, against the 3,500 budget. `company plan --spec` has **not** been run (out of scope for this planner). The PM runs it first and must see `ok: true`.*
*Source decisions:*
- *ESC-027 (Riyan, 2026-11-23): all three phases, with A first, starting after refactor-v3 merges.*
- *Riyan's answers of 23 Nov, folded in below.*
- *ESC-029: PolyForm Noncommercial 1.0.0, with a commercial licence on request.*

## Riyan's decisions (23 Nov) and where they land

| # | Decision | Effect on the plan |
|---|---|---|
| Q1 | Drop LiteLLM. | D1; no task touches it. |
| Q2 | No fixed classification ceiling for free models. A repo's code may go to free models only after the user types `yes` **for that repo**, recorded as an event. Without that, the free engine refuses. | D3; TA-03 reworked (FREE_TIER_CONSENT, `company consent free-tier`, `check_eligibility`). TA-05, TA-07 and TC-03 use eligibility instead of classification for free providers. |
| Q3 | No Claude Code fallback: not everyone has a subscription. The fallback must be an open-source, bring-your-own-key agent CLI. | D2a; **goose** chosen. TA-01 also probes goose. TA-09 is conditional, staffed only if the opencode probe fails. |
| Q4 | Free models are allowed for every role at the user's choice, security-reviewer included. | No criterion forbids it, and TA-03 tests that routing security-reviewer to a free provider validates. |
| Q5 | Phase C starts after A and B have each delivered one real outcome. | C's start condition below. |
| Q6 | INSTALL-1, PLATFORM-2 and OPENCODE-GUARD-3 are closed as superseded. | A PM step before A starts. |
| New | Free use is non-commercial, with no warranty and no liability for agents' mistakes, and the free providers' own terms apply. The user accepts with a typed yes, recorded. | D10; TA-08's terms step. |
| ESC-029 | LICENSE becomes PolyForm Noncommercial 1.0.0 verbatim, plus a commercial-licence contact note. A legal-analyst review happens before the first public release. | D10; TA-08 owns `LICENSE`; a human checkpoint before release. |

## Goal

Turn Company OS into a terminal application someone else can install:

- **A.** One setup command on macOS, Linux and WSL2. It asks which engine to use, then installs and configures it.
  - Default: OpenCode on free models through FreeLLMAPI.
  - Alternatives: OpenCode with your own paid key (BYOK), Claude Code, Codex, or Gemini (agy).
  - The free engine's agent must be a *guarded* worker. That is OpenCode if its probe passes, otherwise goose (TA-09).
- **B.** Native Windows without WSL: a PowerShell installer, and the Unix-only pieces replaced. Native Windows gets **no company-os worker sandbox**. That is stated plainly, and launches are gated on it.
- **C.** An interactive Textual TUI over the CLI: setup, status, escalations, launching work.

These invariants don't change:
- events are truth
- no self-certification
- evidence before DONE
- add-only risk gates
- enforced ownership

Nothing lowers a gate to make a free model or a Windows machine "work". Missing protection means a refusal, or an explicit, recorded acknowledgement that is shown everywhere.

## Superseded tasks (closed, Q6)

The PM records closure of INSTALL-1, PLATFORM-2 and OPENCODE-GUARD-3 before staffing A, then removes their worktrees safely (`company cleanup`).

| Old task | What carries over |
|---|---|
| INSTALL-1 | Its uncommitted `get.sh` design is reused in TA-08. `merge_opencode_config.py` is dropped: we never edit `~/.config/opencode`. `ready_check.sh` is rejected, because it runs a bare `opencode run`, which is the daemon bug. |
| PLATFORM-2 | Its intent (personas per platform, `company pm`, refusing unguarded launches) is now TA-07. |
| OPENCODE-GUARD-3 | Now TA-01 (the probe kit, which Riyan runs), TA-04 and TA-05, with TA-09 as the fallback. |

## Design decisions

### D1. No LiteLLM (confirmed, Q1).

FreeLLMAPI already serves every wire format the engines speak, and it routes and fails over by itself:
- `/v1/chat/completions`
- `/v1/messages`
- `/v1/responses`
- `/v1beta`

LiteLLM's distinct value (virtual keys, budgets, spend logs) needs its Postgres-backed proxy and matters only for paid keys. It stays registered (`berriai-litellm`) for a possible later BYOK hard budget cap. No task in this build touches it.

### D2. OpenCode becomes a worker through a new guard mode, `rendered`, plus a company-os OS sandbox.

No blocking pre-tool hook exists on opencode 2.2.2, so the design builds H3's two layers another way:

- **Per-tool layer.** OpenCode's own `permission` config is rendered per launch (TA-04):
  - edits allowed only for `owned_globs`, with forbidden globs denied even when owned;
  - reads denied for `hooks/policy.py`'s secret patterns;
  - bash denies taken from RF-11's authority table, with the "ask" tier turned into deny for headless workers;
  - `external_directory` denied.
- **Shell layer.** company-os wraps the CLI process in an OS sandbox (TA-02, building on RF-06's `sandboxrun`): Seatbelt on macOS and bubblewrap on Linux/WSL2.
  - Writes are allowed only to the worktree, git metadata, the RF-09 outbox, a per-launch dir and tmp.
  - `.git/hooks` and `.git/config` are deny-write.
  - Secrets and credential dirs are deny-read.
  - On macOS the network is confined to the FreeLLMAPI port.
- **Daemon.** Each launch gets its own `XDG_*` dirs, with cwd at the worktree. Leftover opencode processes whose cwd is in the worktree or launch dir are reaped. On Linux, bwrap's `--die-with-parent` and PID namespace do this anyway.
- **Audit.** OpenCode's denials don't pass through `policy.py`. The adapter parses them, and the launcher appends the existing OWNERSHIP_BLOCKED, SECRET_READ_BLOCKED and BRANCH_GUARD_BLOCKED events (`source: opencode-permission`).
- **Verification.** `rendered` needs `guards_verified`, which Riyan records only after `company harnesses --smoke opencode` passes, exactly like `shim`.

What `rendered` does **not** give:
- `policy.py`'s per-call rules aren't evaluated, only the rendered subset.
- On Linux/WSL2 the network isn't confined to one port.

Both are stated in ENGINES.md and §4.6.

All of this hinges on facts nobody has observed yet, so TA-01 is a probe Riyan runs, and TA-04 has a STOP rule.

### D2a. The fallback is goose (Q3), planned as conditional task TA-09.

Riyan wants a fallback that needs no paid subscription: an open-source agent CLI that works with bring-your-own keys. The candidates were `aaif-goose/goose` (registered) and aider. **Goose is the choice:**

1. **It is already registered** (`external/aaif-goose-goose`, Apache-2.0, pinned 44c2ed5). That means no new third-party approval.
2. **It is an autonomous agent.** It runs shell commands itself, so it can run the test suite and record `company event` evidence under the same worker contract as every other harness.
   - aider is a pair-programmer: it edits only files added to its chat and doesn't drive the shell autonomously. It would need a different worker contract, with company-os running verification and recording evidence on its behalf.
3. **It has a Claude-style blocking `PreToolUse` command hook.** I read the local source: `crates/goose/src/hooks/mod.rs` documents plugin `hooks/hooks.json`, `type: "command"`, a JSON payload on stdin, allow/deny, and block-on-failure.
   - So goose takes the **proven `guards: shim` route** codex uses: `hooks/guard.py goose` runs `policy.py` per call, plus the company-os OS sandbox for the shell.
   - That is arguably a stronger guard than OpenCode's rendered subset. Noted for Riyan, but the default stays OpenCode per ESC-027.
4. **It speaks OpenAI-compatible providers, so FreeLLMAPI works.** It ships a single binary, including for Windows. Telemetry (PostHog) is switched off with `GOOSE_TELEMETRY_OFF=1`.

**How the fallback is staged:**
- **TA-01 probes goose in the same Riyan run** (G1–G7). If opencode fails, the fallback's facts are already known, with no second human round-trip.
- **TA-09 is in the spec but staffed only if `opencode-probe-results.json` fails the PROCEED rule.**
  - It owns `hooks/guard.py` (a goose mode), `adapters/goose.py`, `goose_config.py` (a per-launch config plus an enabled plugin whose hook runs `guard.py goose`), and tests under `tests/goose_fallback/`.
  - It has its own STOP rule on `goose-probe-results.json`.

**If the fallback fires, the PM runs these steps with `company amend` (RF-12), in this order:**
1. Cancel TA-04.
2. TA-05: `depends_on` becomes TA-02, TA-03 and TA-09. Its criteria are re-pointed to a `goose` harness entry:
   - `command` and `output` as G2/G5 recorded;
   - `guards: shim`, `outer_sandbox: true`, `native_trust: none`;
   - `goose_config.render_launch` / `env_for_launch` instead of `opencode_config`;
   - `'goose-stream-json'` registered instead of `'opencode-jsonl'`;
   - the denial-events step replaced by guard.py's own logging (the shim already logs);
   - the smoke becomes `company harnesses --smoke goose`.
3. TA-07: `depends_on` TA-03, TA-06 and TA-09. `engines/opencode.py` becomes `engines/goose.py`. The PM config is a goose config whose PM plugin runs `guard.py goose` in PM mode.
4. TA-08: the menu's free and byok entries name goose.
5. TB-04: add `tests/goose_fallback/**` to its globs, so it can mark those tests too.

If the goose probe also fails, the free default pauses. The PM escalates with both results files; no unguarded launch is ever made.

### D3. Free-tier use is gated by per-repo consent, enforced in code (Q2, TA-03).

- **A `free_tier: true` provider:**
  - must be `trust: third_party`;
  - must **not** set `max_classification` (a ceiling would contradict the consent model, so validate refuses it);
  - may serve **every role**, security-reviewer included (Q4).
- **Consent:**
  - `company consent free-tier [--provider P] [--revoke]` shows the free-tier notice, the repo and the provider. It appends **FREE_TIER_CONSENT** {provider, granted, notice_sha256} only after the user types exactly `yes`; no flag skips the typing.
  - The verb is refused inside a worker. The event is added to `gatesig.PM_EVENTS` and signed with `pm_signer`, like `company resolve`. An unsigned or hand-appended line doesn't count (`trusted_events`).
  - A worker can't spool one either: it isn't in RF-09's `WORKER_EVENTS` allowlist.
- **Gate:** `providers.check_eligibility` replaces direct classification checks for launch decisions, for workers (TA-05) and for `company pm` (TA-07).
  - A free_tier provider needs the newest signed consent for that provider to be granted, and to match the current notice's sha256. A changed notice needs fresh consent.
  - Other providers keep the classification check.
  - There is no fallback to another provider.
- **The FreeLLMAPI gateway can't be laundered:** a loopback provider on the port registered on this machine must declare `free_tier: true`.
- **"native" must really mean first-party** (`native_problems`):
  - OpenCode and goose have no first-party login (`native_trust: none`).
  - A repo's `.claude/settings*.json` setting `ANTHROPIC_BASE_URL` refuses the launch, and the claude harness strips that variable.
  - Codex is refused when `OPENAI_BASE_URL` is set, or `~/.codex/config.toml` sets a non-OpenAI `model_provider`.
- **We never touch the user's global CLI configs.** The installer never runs FreeLLMAPI's `setup-claude`, `setup-codex` or `setup-opencode`.
- **Keys:**
  - The unified key lives in `~/.company/credentials.env` (0600, refused if group- or world-readable). It reaches a worker only through the harness's provider env var, and it is redacted from output.
  - Per-provider free keys stay in FreeLLMAPI's encrypted database.

### D4. FreeLLMAPI runs as a pinned, localhost-only local service (TA-06).

- It is installed from source at the registry's `pinned_commit` (53f01e8): no `curl | bash`, no Docker.
- `HOST=127.0.0.1` is set explicitly. The source-run default is `::`, which is network-exposed. An existing `.env` with any other HOST is refused.
- It runs under launchd on macOS, or a systemd user service on Linux. WSL2 without systemd gets the foreground command printed.
- The installer runs the service activation only after a y/N.
- Node must be `>=20.18 <25`.

### D5. Prerequisites: Python 3.11+, PyYAML, git, plus per-engine extras.

- **Python 3.11** because of `tomllib`.
- **PyYAML** gets an exact fix per OS. No vendoring and no venv: vendoring touches about 20 import sites, and a venv would mean rewriting every `python3` reference.
- **Linux/WSL2:** bubblewrap, and socat for Claude Code.
- **WSL2:** a warning for repos under `/mnt/<drive>/`.

### D6. A thin `install.sh` (and `install.ps1`) over a testable `tools/install/setup.py`.

- All logic is in Python, with injectable `run=` calls and temp-HOME tests.
- Every prompt has a flag; `--dry-run` writes nothing.
- Today's behaviour is kept: the PATH line, the Claude wiring (moved into `engines/claude.py` with identical effect), and the self-test suite by default.
- The free-tier notice is shown at install **for information**. Consent is per repo (D3).

### D7. Native Windows has no worker sandbox, said plainly and gated (TB-02).

Options considered:
- **Windows Sandbox:** a full VM, missing on Home editions.
- **AppContainer / restricted tokens:** a native-code helper project of its own.
- **Job Objects:** no filesystem confinement.

So the sandbox is absent, and:
- **Gated.** A win32 worker launch is refused unless one of these holds:
  - the harness is `self_sandboxed` with a human-recorded `platforms_verified.win32`;
  - the user ran `company engine allow-unsandboxed --i-understand`.
- **Surfaced.** `sandbox: none` goes into WORKER_STARTED, engine status, ENGINES.md, the installer and the TUI.
- **RF-06's test sandbox** refuses on win32 without `COMPANY_ALLOW_UNSANDBOXED_TESTS=1`.
- **WSL2 is the recommended way to run workers.** The PM, CLI, status, escalations and TUI are fully supported natively.

### D8. Windows portability fixes, found by reading the code (TB-01, TB-02).

| Unix piece | Where | Replacement |
|---|---|---|
| `fcntl.flock` | eventlog, baseline, outbox (RF-09), knowledge (RF-21) | `portable.lock_exclusive` (`msvcrt.locking`) |
| `start_new_session`, `killpg`, `getpgid` | worker, baseline, cli detach | `CREATE_NEW_PROCESS_GROUP` + `taskkill /T` |
| **`os.kill(pid, 0)` liveness** | slots.py:36, render.py:198 | On Windows it **terminates the process**. Uses `OpenProcess`/`GetExitCodeProcess`. |
| Directory symlinks | worker, capability.py, installer | NTFS junctions; agent files copied with a stamp |
| `python3` in hook commands | hooks.json, codex hook, bin/company | `plugin-win/` with an absolute `sys.executable -X utf8`; a `{python}` placeholder; `COMPANY_PYTHON` |
| CRLF in appended logs | eventlog, outbox, facts | `newline="\n"` |
| tmux gallery, `session ping`, lsof/tmux in-use check | gallery, sessions, worktrees | An explicit "not on Windows" exit 2; unknown in-use status keeps the worktree |
| Unicode | everywhere | `PYTHONUTF8=1` in company.cmd, the worker env and CI |
| `bin/company` (bash) | entry point | `bin/company.cmd` |

### D9. TUI stack: Python Textual (Phase C).

Why Textual:
- It is pure Python, the same language and install as the rest of Company OS.
- It runs on macOS terminals, WSL and native Windows Terminal.
- Its headless test harness (`App.run_test()` + Pilot) fits `unittest.IsolatedAsyncioTestCase`.

Rejected alternatives:
- Bubble Tea and Ratatui: a second language and binary distribution.
- Ink: Node is only a prerequisite for the free engine.
- curses: no native Windows.
- prompt_toolkit: too low-level.

Rule: **the TUI is a view plus a launcher over the CLI.**
- Reads come from existing `--json` verbs.
- Writes are argv for existing verbs, executed after a typed confirmation.
- No module under `tui/` touches `.company/` (a test enforces this).
- Consent is never granted from the TUI; it shows the command to run instead.

### D10. Terms and licence (new requirement; ESC-029).

- **The terms step in setup** (TA-08) applies to every engine, before anything is written.
  - The text is `tools/company/notices/terms.txt`: non-commercial use under the licence, commercial licence on request, no warranty, no liability for anything the agents do or get wrong (code changes, data loss, costs), and the free providers' own terms apply.
  - It must be accepted with a typed `yes`, or `--accept-terms` when non-interactive; otherwise setup exits having written nothing.
  - It is recorded as `machine.yaml terms_ack {date, license_name, text_sha256}`.
- **The licence name is read from one place:** the first line of `LICENSE`, with `# ` stripped (`setup.license_name()`). Nothing else hard-codes it.
- **LICENSE switch (TA-08 owns `LICENSE`):**
  - The **verbatim PolyForm Noncommercial License 1.0.0** text, copied byte-for-byte from a file the PM saves first at `docs/terminal-app/vendor/PolyForm-Noncommercial-1.0.0.md` (the official text from polyformproject.org, with its sha256 given in the packet).
  - Then `Required Notice: Copyright (c) 2026 Riyan` and `Commercial licence: available on request from <CONTACT>`.
  - The worker never writes licence text from memory. A missing file or a sha mismatch means TASK_BLOCKED. `<CONTACT>` comes from the packet and is never invented (Q7).
  - The README gains a short Licence section.
- **Human checkpoint before the first public release:** a legal-analyst review of `LICENSE`, `tools/company/notices/terms.txt` and the README's Licence section (and the free-tier notice, which makes the same kind of promise).
  - The PM runs it as a Tier-1 consult, then raises an escalation with the findings.
  - **Riyan signs off before anything is published.** Legal-analyst assists and doesn't replace counsel; whether to also ask a lawyer is Riyan's call.

## Mapping

| Requirement | Task |
|---|---|
| Ask which engine; install and configure it | TA-07, TA-08 |
| Default: OpenCode on free models via FreeLLMAPI | TA-01 → TA-04 → TA-05, TA-06, TA-08 |
| Fallback with no subscription (Q3) | TA-01 goose probes; conditional TA-09 + amends |
| No LiteLLM (Q1) | D1 |
| BYOK paid keys | TA-03, TA-08 |
| Claude Code / Codex / Gemini (agy), with install steps | TA-07 (`INSTALL_COMMANDS` with source URLs), TA-08 |
| Prerequisites | TA-08 `prereqs.py` |
| Free-tier privacy: per-repo typed consent, recorded (Q2) | TA-03 (`company consent free-tier`, FREE_TIER_CONSENT, `check_eligibility`) |
| Free models for every role, security-reviewer included (Q4) | TA-03 (no restriction; tested) |
| Terms disclaimer, typed yes, recorded | TA-08 terms step |
| LICENSE → PolyForm Noncommercial 1.0.0 (ESC-029) | TA-08 |
| Other engines' wiring, or an honest statement | TA-07 + ENGINES.md |
| WSL2 | TA-02, TA-06, TA-08 |
| Native Windows | TB-01..TB-04 |
| RF-20 launchd vs Windows Task Scheduler | TA-06 (systemd/cron), TB-03 (schtasks) |
| TUI | TC-01..TC-03 |

## Interactions with refactor-v3 (which lands first)

| RF task | Interaction |
|---|---|
| RF-01 `cliutil` + `verbs/` | New verbs are new files with no `cli.py` edits: `consent` (TA-03), `engine` and `pm` (TA-07), `tui` (TC-01), and the `tick` additions (TA-06, TB-03). TA-03 adds one name, FREE_TIER_CONSENT, to `eventlog.EVENTS`. **The only `cli.py` edit in this build is TB-01's detach call site.** |
| RF-06 Seatbelt test sandbox | TA-02 adds a `Policy`, network modes and a bubblewrap backend. Linux/WSL2 `integrate`/`baseline` then run sandboxed. CI installs bubblewrap, and only falls back to the env var when user namespaces are blocked. Win32's `mode()` is `none` (TB-02). |
| RF-09 outbox | The wrapper makes the outbox writable (TA-05). FREE_TIER_CONSENT isn't in `WORKER_EVENTS`, so a worker can't spool consent (tested in TA-03). `outbox.py`'s flock moves to `portable` (TB-01). |
| RF-11 authority table | Rendered into OpenCode's bash permissions (TA-04), with ask → deny for workers. Under the fallback, `guard.py goose` evaluates `policy.py` directly. |
| RF-12 TASK_AMENDED | Drives the goose fallback amends (D2a) and TB-04's CI follow-ups. |
| ESC-002 `gatesig` | FREE_TIER_CONSENT joins `PM_EVENTS`: signed with `pm_signer`, and counted only via `trusted_events` (TA-03). |
| RF-18 orchestrator lock | `company pm` starts the PM that holds it. The TUI reads it and never passes `--take-over`. |
| RF-19 metrics | A TUI read. |
| RF-20 `tick` + launchd | The plist moves onto `services.launchd_plist` with identical output; systemd timer and cron are added (TA-06); schtasks on Windows (TB-03). As in RF-20, nothing is ever activated by the verb. |
| RF-21 scoped facts | `knowledge.py`'s flock moves to `portable` (TB-01). The probe results JSON stays the source TA-04 and TA-09 read. |
| RF-23 symlink guard | It covers `ln -s` only; `mklink /J` isn't covered. That is acceptable only because Windows workers are refused by default. Recorded as a known gap. |
| RF-24 escaping-link scan | It treats junctions as links and still exempts company-os's own links (TB-01). |
| RF-03 governance paths | Every phase carries review, qa and security. |
| RF-15 plan guards | All 16 tasks have acceptance criteria. |

## DAG

```
Phase A (gate group terminal-app-a)
  TA-01 ──[Riyan runs probes: opencode + goose; PM commits both results]──┬─ TA-04 ─┐
                                                                          └╌ TA-09 (conditional; replaces TA-04 if opencode fails)
  TA-02 ──────────────────────────────────────────────────────────────────────────┤
  TA-03 ─┬────────────────────────────────────────────────────────────────────────┴─ TA-05  (sink)
         ├─ TA-06 ─┐
         └─────────┴─ TA-07 (also needs TA-04, or TA-09 after amend) ── TA-08      (sink)
  roots: TA-01, TA-02, TA-03

Phase B (terminal-app-b; staffed after A is integrated to main)
  [TA-05, TA-08] ── TB-01 ── TB-02 ── TB-03 ── TB-04

Phase C (terminal-app-c; staffed only after A AND B have each delivered one real outcome, Q5)
  TB-04 ── TC-01 ─┬─ TC-02
                  └─ TC-03
```

- **Levels:**
  - A: L1 = 01, 02, 03; L2 = 04 (or 09), 06; L3 = 05, 07; L4 = 08.
  - B is serial.
  - C: L1 = TC-01; L2 = TC-02 and TC-03 in parallel.
- **Critical path (calendar):**
  1. RF end
  2. Close the superseded tasks
  3. TA-01
  4. **Riyan probe run**
  5. TA-04 (or TA-09 + amends)
  6. TA-07
  7. TA-08
  8. A gate, then integrate
  9. **Riyan smoke runs**
  10. **one real outcome with A**
  11. TB-01 → TB-02 → TB-03 → TB-04
  12. B gate, then **green windows-latest CI + Riyan Windows smoke + one real outcome with B**
  13. TC-01 → TC-02 / TC-03
  14. C gate
  15. **Legal-analyst review + Riyan sign-off before public release**

  That is 11 worker tasks in series, plus 6 human checkpoints. The human checkpoints dominate.
- **Width:** at most 3 concurrent tasks, within the 4-worker cap.
- **Overlap:** TA-09 has no dependency path to TA-04/05/07/08 or to B. It therefore owns only new files plus `hooks/guard.py`, which no other task owns, and its tests live in their own package, `tests/goose_fallback/`. TB-04 accordingly owns `tests/*.py` and `tests/fixtures/**`, not `tests/**`.

## How a dependent task builds on its dependency

- **Within a phase:** each dependent's first criterion is `git merge --no-edit task/<dep>`. Every task with dependents emits CONTRACT_PUBLISHED. Integrate in spec order.
- **Across phases:** staff a phase only after the previous one is gated and integrated into `main`. TB-01 and TC-01 check this and stop blocked if it isn't.
- **Plan once, staff per phase.** `company plan --spec` plans all 16 tasks. Staff TA-01..03 first; then TA-04 **or** TA-09 depending on the probe; then the rest of A.
  - TA-09, if not staffed, is cancelled once A is integrated.
  - TA-04, if not staffed, is cancelled when the fallback fires.

## Tasks: intent and risks

- **TA-01 (probe kit, opencode + goose).**
  - *Intent:* one Riyan run settles every fact both candidate agents depend on: daemon, permissions or hook, JSON shape, sandbox, provider config.
  - *Risk:* a fake binary keeps the tests honest, but only Riyan's run is evidence.
- **TA-02 (sandbox policy, bwrap).**
  - *Intent:* one `Policy` → argv wrapper for both backends, with honest network reporting.
  - *Risks:* Ubuntu 24.04's user-namespace restriction (a functional probe in `mode()`); nested sandboxes skip the real-execution tests.
- **TA-03 (provider trust + consent).**
  - *Intent:* D3 in code: per-repo signed consent, `check_eligibility`, the machine layer, credentials, `native_problems`.
  - *Risks:*
    - The consent must be human-only. That relies on `refuse_inside_worker` + PM signing + the RF-09 allowlist, all tested.
    - A changed notice voids consent. That is deliberate, but it will surprise users, so the refusal says why.
- **TA-04 (opencode adapter + renderer).**
  - *Intent:* turn opencode output into the normalized result plus `denials`, and render the per-launch config.
  - *Risk:* inventing config keys. The STOP rule uses the probe's exact shapes. Parser registration moved to TA-05, so TA-04 and TA-09 own disjoint files.
- **TA-05 (harness wiring).**
  - *Intent:* `rendered`, `outer_sandbox`, the per-launch config and env, the wrap, reaping, denial events, `check_eligibility`, smoke support, the machine engine default.
  - *Risk:* the largest task. Claude and codex argv stay byte-identical (pinning tests).
- **TA-06 (FreeLLMAPI + schedulers).**
  - *Intent:* a pinned, localhost-only gateway; `health()`; systemd and cron for `tick`.
  - *Risk:* the npm supply chain, and its self-updating catalog.
- **TA-07 (engines).**
  - *Intent:* detect, install and wire per engine; `company pm` (checks eligibility, including consent); `company engine status` (shows consent and terms); ENGINES.md.
  - *Risk:* vendor install commands typed from docs, so Riyan confirms them.
- **TA-08 (front door + terms + licence).**
  - *Intent:* `get.sh` → `install.sh` → `setup.py`, the terms step, the LICENSE switch, a beginner README with a Licence section.
  - *Risk:* the free flow needs a human mid-install (sign-ups, pasting the key). The LICENSE text depends on the PM vendoring the official file first.
- **TA-09 (conditional goose fallback).**
  - *Intent:* D2a: the guard.py goose shim, the adapter, the per-launch config with an enabled hook plugin.
  - *Risk:* goose's plugin discovery may need a user-level location. The probe (G4) records where an enabled plugin must live, and the task uses only that.
- **TB-01..TB-04.**
  - *Intent:* the D8 table; D7's gate; the PowerShell installer; Windows CI.
  - *Risks:* thin Windows evidence (CI plus Riyan's smoke), and `os.kill(pid, 0)`.
- **TC-01..TC-03.**
  - *Intent:* the TUI backend and registry; status and escalations; setup and launch (eligibility shown, consent never granted in the TUI).
  - *Risk:* Pilot tests only run if the PM installs the pinned Textual first.

## What is explicitly NOT done

- **No LiteLLM** (D1).
- **No Claude Code fallback for the free engine** (Q3).
- **No fixed free-tier classification ceiling.** Consent is per repo (Q2).
- **No role restriction on free models** (Q4).
- **No Windows worker sandbox** (D7).
- **agy workers stay parked.** agy's PM launch is refused until a global persona location is confirmed (Q8).
- **We never edit the user's global CLI configs.** FreeLLMAPI's `setup-*` generators are never run.
- **No Company OS storage of per-provider free keys.**
- **The TUI doesn't install, configure, start the PM, grant consent, or write `.company/` state.**
- **No PyPI, Homebrew or winget distribution.** It stays a git checkout plus PATH.
- **No hosted or LAN-exposed FreeLLMAPI.**
- **Running one checkout from WSL and native Windows at once is unsupported.**
- **No case-insensitive ownership matching fix.** It exists on macOS today too.
- **No public release** before the legal-analyst review and Riyan's sign-off (D10).
- **No licence text written by a worker from memory** (D10).

## Risks (ranked)

1. **Both agent probes could fail.** Then the free default pauses with an escalation; nothing launches unguarded. Goose's hook design (D2a) makes a double failure less likely than opencode alone.
2. **Free models are weak and unstable.** FreeLLMAPI's docs say "intelligence degrades as the day progresses". Riyan allows them for every role, including security review (Q4).
   - The bar is unchanged: RF-10's uncited PASS → GATE_NO_VERDICT, and the evidence rule. But expect more stalls and no-verdicts, especially from security-reviewer on a free model.
   - The TUI banner and `engine status` show it, so the user's choice is visible.
3. **Privacy and terms.** Packets contain source code; free providers may train on it; some providers' terms forbid this use.
   - *Mitigation:* per-repo typed consent tied to the exact notice text, the terms acknowledgement, and the TUI banner.
   - Residual risk: the user enables providers in FreeLLMAPI's dashboard, which Company OS can't see.
4. **Licence and disclaimer legal sufficiency.** A no-liability clause in a setup prompt plus PolyForm Noncommercial may not hold everywhere. Hence the legal-analyst checkpoint, and Riyan's own call on counsel before release.
5. **Windows evidence is thin** (CI plus smoke only), and B is serial.
6. **bwrap blocked by user-namespace restrictions** on some Ubuntu/WSL2 setups. Linux workers are then refused, correctly.
7. **Supply chain:** FreeLLMAPI's npm tree; goose binaries if the fallback fires. Pinned, not eliminated.

## What needs Riyan vs what workers do

| When | Riyan (or the PM on his behalf) | Workers |
|---|---|---|
| Before A | Close the superseded tasks (Q6; PM). One free provider key in a running FreeLLMAPI (or any OpenAI-compatible endpoint). Install goose locally for the probe. | — |
| After TA-01 | **Run both probes** (`OPENCODE-PROBE.md`). The PM commits `opencode-probe-results.json`, `goose-probe-results.json` and the raw output. If opencode fails: the PM staffs TA-09 and applies the D2a amends. | TA-02, TA-03 in parallel |
| Before TA-08 | The PM saves the official PolyForm Noncommercial 1.0.0 text to `docs/terminal-app/vendor/` and puts its sha256 and the **commercial-licence contact (Q7)** in the packet. | — |
| After A is integrated | **`company harnesses --smoke opencode`** (or `goose`). On a pass, record `guards_verified` in both copies (a PM commit). **Phase A clean-account smoke runs** (macOS, WSL2 Ubuntu 24.04, native Ubuntu; each engine; vendor install commands confirmed; Claude/Codex runs spend paid tokens), including `company consent free-tier` on a throwaway repo and the refusal without it. **One real outcome delivered with A** (Q5). | — |
| B | A Windows 11 machine or VM (Q9). Push the branch for windows-latest CI and feed failures back. **Windows smoke.** **One real outcome delivered with B** (Q5). | TB-01..04 |
| Before C | The PM installs the pinned Textual and names the version in the packet. | — |
| After C | **TUI smoke** in macOS Terminal, WSL2 Windows Terminal and native Windows Terminal. | TC-01..03 |
| Before the first public release | **Legal-analyst review** of LICENSE, `notices/terms.txt`, `notices/free-tier.txt` and the README Licence section (a PM Tier-1 consult → escalation). **Riyan signs off.** | — |

## Gate plan

Every task carries review, qa and security, under a recorded `gate_reason`. The reasons:
- `tools/company/**`, `hooks/**` and the config files are governance-mechanism (RF-03).
- A handles keys and consent.
- B changes locking and the sandbox stance.
- C launches paid work and resolves escalations.

One round per phase means 3 launches, after every task in the phase is IMPLEMENTATION_READY. A cancelled TA-04 or TA-09 is not in the round.

```
company gate-group terminal-app-a --role code-reviewer     --max-turns 80 --timeout 5400 --detach --why "terminal-app phase A end gate"
company gate-group terminal-app-a --role qa-engineer       --max-turns 80 --timeout 5400 --detach --why "terminal-app phase A end gate"
company gate-group terminal-app-a --role security-reviewer --max-turns 80 --timeout 5400 --detach --why "terminal-app phase A end gate"
```

Use the same commands for `terminal-app-b` and `terminal-app-c`.
- **Security focus for A:**
  - no key value reaches a file, an event or argv;
  - `HOST` stays 127.0.0.1;
  - `.git/hooks` and `.git/config` are deny-write;
  - consent can't be forged (unsigned, spooled, or appended from inside a worker) and a changed notice voids it;
  - the `native_problems` refusals;
  - the terms step can't be skipped non-interactively without `--accept-terms`.
- **For B:** the win32 gate can't be bypassed without the acknowledgement, and `os.kill(pid, 0)` is gone.

**For each failed task:** relaunch on Sonnet with the findings in `--why`, then re-review solo on Opus.

## Known merge hazards

1. **Same-file chains:**
   - `worker.py`: TA-05 → TB-01 → TB-02
   - `harness.py`: TA-05 → TB-02
   - `sandboxrun.py`: TA-02 → TB-02
   - `machine.py`: TA-03 → TB-02
   - `eventlog.py`: TA-03 → TB-01
   - `verbs/tick.py`: TA-06 → TB-03
   - `verbs/engine.py`: TA-07 → TB-02
   - `services.py`: TA-06 → TB-03
   - `setup.py`/`prereqs.py`: TA-08 → TB-03
   - `engines/**`: TA-07 → TB-03
   - `README.md`: TA-08 → TB-03
   - `tests.yml`: TA-02 → TB-04

   These are serialized by `depends_on` within a phase, and by "integrate before staffing" across phases.
2. **The probe results gate TA-04 and TA-09, and the vendored licence file gates TA-08.** Launching any of them early ends in a designed TASK_BLOCKED.
3. **The harness.yaml copies must stay byte-identical** (config_drift).
4. **`guards_verified` is a human commit after the smoke**, never a worker's.
5. **TA-02's real bwrap path is only exercised in Linux CI and in Riyan's smoke runs.**
6. **If the fallback fires,** the D2a amends must land before TA-05 and TA-07 launch. Otherwise they merge the wrong branch.

## Post-merge (PM, not workers)

- **After A:**
  - Run the harness smoke and commit `guards_verified`.
  - Run `company baseline` under the new sandbox path.
  - Install the tick job per OS.
  - Cancel whichever of TA-04 or TA-09 wasn't used.
- **After B:** confirm windows-latest is green on main, and record the Windows smoke evidence on ESC-027.
- **After C:** record the TUI smoke evidence. Ask the COO advisor whether "deciding vs scheduling" moved (North Star).
- **Before the first public release:** the legal-analyst checkpoint and Riyan's sign-off (D10).

## Open questions for Riyan (still open)

- **Q7. The commercial-licence contact** to print in LICENSE: an email or URL. TA-08 blocks rather than invent one.
- **Q8. agy's PM:** a global `company-pm` persona location for `agy`, or keep agy detect-only with its PM refused in this build?
- **Q9. A Windows 11 machine or VM** for the B and C smoke runs. Is pushing a branch to GitHub OK for the windows-latest CI run?
- **Q10. Default free agent.** The local goose source shows a Claude-style blocking `PreToolUse` hook, so goose could use the proven shim guard, stronger than OpenCode's rendered subset. Keep OpenCode as the default with goose as the fallback (as planned), or make goose the default if both probes pass? It's a cheap switch at that point: the D2a amends, with no new tasks.
