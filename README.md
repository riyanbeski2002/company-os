# Company OS

An organisational operating layer over Claude Code. One loop:

```
CEO request → PM → staffing decision → isolated workers → structured state
→ independent review → integration → executive report
```

Built on Claude Code v2.1.233. Verified on macOS.

## The two ideas everything else serves

**Events are truth.** `.company/events/events.jsonl` is append-only and
authoritative. Task files in `.company/tasks/` are a *view*, rebuilt by
replaying the log. Workers never mutate task files — they append events. This
removes write races between concurrent processes and makes crash recovery a
replay rather than a repair.

**Evidence, not assertion.** A task cannot reach `DONE` without a commit SHA, a
`TEST_RUN` event carrying a real exit code of 0, and — where the risk table
requires a gate — a review event authored by a **different worker** than the
implementer. The state machine refuses the transition otherwise. No agent
certifies its own work.

## Install

You need a terminal on **macOS**, **Linux** or **Windows with WSL2**. Run:

```bash
curl -fsSL https://raw.githubusercontent.com/riyanbeski2002/company-os/main/get.sh | bash
```

It downloads Company OS to `~/.company-os` (set `COMPANY_OS_DIR` to choose
another place) and starts setup. Already have a checkout? Run `./install.sh`
in it. To see every change first, without making any, run
`./install.sh --dry-run`.

Setup asks one question at a time. It checks your machine first and changes
nothing until the checks pass and you have typed `yes` to the terms. Running it
again is safe.

**After install, run `company` in your project.** It opens the app (it needs a
terminal and the Textual package setup installs): press `o` to set the repo up
and `p` to start the PM. `P` opens Projects, the repos you opened or onboarded
recently (up to 10, kept in `~/.company/recent.json`, mode 0600): Enter switches
the app to one, `x` takes one off the list. Opened outside an onboarded repo,
the app starts there if the list is not empty. A repo whose folder or `.company/`
has gone stays on the list, greyed as missing, until you remove it. `company` with no arguments in a script or a pipe still
prints the usage and exits 2, and every `company <verb>` is unchanged.

### The five choices

| # | Choice | `--engine` | What you need |
|---|---|---|---|
| 1 | Free models: OpenCode + FreeLLMAPI (default) | `free` | Free provider keys of your own, added in FreeLLMAPI's web page |
| 2 | Your own API key, in OpenCode | `byok` | A key from OpenAI, Anthropic, OpenRouter or another OpenAI-compatible API |
| 3 | Claude Code | `claude` | A Claude login |
| 4 | Codex | `codex` | A ChatGPT login |
| 5 | Gemini (agy) | `agy` | Detection only: setup wires nothing, and `company pm` refuses it |

Which of these can run *workers* today, and what guards each one, is in
[docs/terminal-app/ENGINES.md](docs/terminal-app/ENGINES.md). After setup,
`company engine status` says it for your machine.

Choice 2 also asks which models to use. OpenAI, Anthropic and OpenRouter have
defaults you accept with Enter; for any other API you type the model id. A typed
id (or `--model`) serves every kind of work. Setup warns if the provider's own
model list does not include it.

If the engine's command-line tool is missing, setup shows the vendor's install
command and its source page, and runs it only if you answer `y`.

### Before you start

Setup checks all of this and prints the exact fix for anything missing. Every
runtime dependency is in one list, `tools/install/deps.py`; this table is that
list. **How setup provides it:** `managed` (setup installs it for Company OS
alone, in `~/.company`, no admin rights: an existing copy that meets the minimum
is used instead), `system` (needs your OS package manager: setup shows one
command, below), `vendor` (the engine's own installer) or `os` (ships with the
OS). Homebrew is never required.

| Dependency | Needed by | Minimum | Platforms | How setup provides it |
|---|---|---|---|---|
| `python` | core | >=3.11 | all | managed: Python 3.12 with tomllib and venv, installed with uv into ~/.company/python, unless a Python 3.11+ is already on the machine |
| `uv` | optional | pinned | all | managed: uv 0.10.8 in ~/.company/bin, only to install Python; upgraded in place when older |
| `PyYAML` | core | pinned | all | managed: pinned in tools/company/requirements.txt, in the private venv |
| `textual` | tui | pinned | all | managed: pinned in tools/company/tui/requirements.txt, in the private venv |
| `rich` | tui | pinned | all | managed: comes with Textual, in the private venv |
| `git` | core | any | all | system: macOS: setup offers `xcode-select --install`; Linux: one package command |
| `node` | free | >=20.18, <25 | all | managed: Node 22.12.0 from nodejs.org into ~/.company/node, unless one in range is on PATH; also used for npm engine installs |
| `npm` | free | >=10 | all | managed: ships with Node |
| `FreeLLMAPI` | free | pinned | all | managed: cloned and built in ~/.company/freellmapi at the pinned commit 53f01e871a81; moved to the pin when older |
| `curl` | core | any | all | os/system: ships with macOS; Linux: one package command (install.sh needs it to fetch Python and Node) |
| `claude` | claude | any | all | vendor: Claude Code's own installer |
| `codex` | codex | any | all | vendor: npm with the managed Node; `brew install --cask codex` only if Homebrew is already there |
| `opencode` | opencode | any | all | vendor: opencode's own installer, or npm |
| `agy` | agy | any | all | vendor: no scriptable install: the vendor page |
| `bwrap` | sandbox | any | linux, wsl2 | system: bubblewrap: one package command |
| `socat` | claude | any | linux, wsl2 | system: one package command |
| `tmux` | gallery | any | all | system: optional: without it the gallery is unavailable; Linux: in the one package command; macOS: `brew install tmux` only if Homebrew is already there |
| `sandbox-exec` | sandbox | any | macos | os: ships with macOS |
| `launchd` | free | any | macos | os: ships with macOS |
| `systemd --user` | optional | any | linux, wsl2 | os: keeps the FreeLLMAPI service running; WSL2 without systemd runs it in the foreground |
| `lsof` | core | any | all | os: ships with the OS |
| `ps` | core | any | all | os: ships with the OS |
| `tar` | core | any | all | os: ships with the OS |

`install.sh --check` prints the whole table for your machine: what is found
(with its version), and for each dependency `ok`, `will install`, `will upgrade`,
`needs system package` or `optional missing`. It changes nothing.

**System packages (Linux and WSL2).** If git, bubblewrap or socat (the ones your
choice needs; tmux too, as an optional extra) are missing, setup shows **one**
command for your package manager (`apt`, `dnf`, `pacman` or `zypper`), asks once,
and runs it only if you answer `y` at a terminal; `sudo` then asks for your
password. It never runs `sudo` without a terminal, and `--yes` alone does not
authorise it: `--yes-sudo` does (at a terminal). With no package manager it
prints the package names and stops. Ubuntu 24.04 may block bubblewrap even when
it is installed; setup offers the AppArmor commands that allow it the same way.

**macOS.** If git is missing, setup offers `xcode-select --install` (no `sudo`):
re-run setup after it finishes. tmux is optional: without it the gallery is
unavailable, which is not an error; setup offers `brew install tmux` only if
Homebrew is already on your `PATH`. Codex is installed with npm and Company OS's
own Node; `brew install --cask codex` is offered only as an alternative, and
only if Homebrew is there.

**Re-running.** Run `get.sh` (or `install.sh`) again to update. Setup compares
each `managed` dependency Company OS installed with its pin (uv, Python, Node,
the venv's packages, FreeLLMAPI's commit), upgrades it in place when older or
missing and says so: `upgraded uv 0.9.0 -> 0.10.8`, or `uv ok (0.10.8)`. A Python
or Node you installed yourself that meets the minimum is used and never
replaced. With nothing to do, nothing changes.

If `curl` is missing, `install.sh` stops at once and says so (it needs curl to
fetch Python and Node); `get.sh` does the same for `git` and `curl`.

Setup installs the Python packages Company OS needs (PyYAML, and Textual for
`company tui`) into one private venv, `~/.company/venv`, so nothing goes into
your system Python. It shows what it will install and from where (the pinned
versions in `tools/company/requirements.txt`, from PyPI), and asks once; `--yes`
answers it. Say no and setup stops with nothing changed.

If there is no Python 3.11+ (`install.sh` looks at the private venv, a Python it
installed earlier, then `python3`, `python3.13`, `python3.12`, `python3.11`), it
asks once whether to install Python 3.12 for Company OS only, using
[uv](https://astral.sh/uv) 0.10.8: the installer comes from `astral.sh`, uv's
binary from github.com/astral-sh/uv, and Python from
github.com/astral-sh/python-build-standalone. It needs no admin rights, never
uses `sudo` or `brew`, and edits no shell profile or `PATH`. `--yes` answers
yes; with no terminal and no `--yes` the answer is no, and setup prints the
manual fixes (the python.org installer; Homebrew only if you have it) and exits non-zero. `--dry-run` prints these steps and runs
none. Re-running reuses what was installed.

If a choice needs Node (choice 1 always; choice 2 and Codex when their CLI is
not yet installed, because their npm install option needs it) and there is no
Node in range (>=20.18 and <25, npm 10+) on `PATH`, setup asks once whether to
install Node 22 for Company OS only, in `~/.company/node`. It downloads the
pinned release for your OS and CPU from `https://nodejs.org/dist/<version>/`,
checks it against that release's `SHASUMS256.txt` (a mismatch is refused and the
file deleted), and unpacks it. It needs no admin rights, never uses `sudo` or
`brew`, and edits no shell profile or `PATH`: setup runs `npm` and builds
FreeLLMAPI with that Node first on its own `PATH`, and the FreeLLMAPI service
runs it by absolute path. A Node already in range is used as it is, and Homebrew
is never required. `--yes` answers yes; with no terminal and no `--yes` the
answer is no. Say no (or let the download fail) and setup prints the manual
options (the nodejs.org installer, nvm, and `brew` only if it is already on your `PATH`). For choice 1 it
then stops, with nothing changed beyond the download, which lives in
`~/.company/downloads` only while setup runs; for choice 2 and Codex it carries
on without the npm option. `--dry-run` prints the steps and runs none.
Re-running reuses the Node in `~/.company/node`.

### Windows (WSL2)

Install WSL2 (`wsl --install`, in PowerShell), open the Ubuntu terminal, and
run the command above **inside it**. Keep Company OS and your repos under your
Linux home (`~`), not under `/mnt/c/`: Windows drives are slow from WSL2 and do
not enforce file permissions. Without systemd, setup prints the command that
runs FreeLLMAPI, and you keep it running in a second terminal. Native Windows
without WSL2 is not supported.

### Free models (choice 1)

Setup builds FreeLLMAPI on your machine, reachable from this machine only. It
shows the background service it would create and starts it only if you answer
`y`. Then open `http://127.0.0.1:3001`, add your provider keys on the Keys page
(free providers: <https://freellmapi.co/models>), and paste the unified key it
shows into setup. What you type is not displayed.

Free tiers differ, and change. Groq's cannot run OpenCode (a request is about
20k tokens, over its limit of 7-8k a minute). Gemini's allows about 20 requests
a day per model. Setup reads the gateway's live model list and reports how many
it offers.

Setup prints this notice:

```text
FREE-TIER MODELS AND YOUR CODE

A free-tier provider is a free model endpoint (for example one served through
FreeLLMAPI). Free services are paid for with your data:

  * They may log your prompts and use them to train models.
  * For this repo, the prompts are its source code and its task text.
  * FreeLLMAPI's own README says it is for personal experimentation only, not
    production. Do not use it for code you would not post publicly.
  * Each underlying provider's own terms apply, and some of them forbid this
    use. Read FreeLLMAPI's terms-of-service review of them before you agree:
    https://github.com/tashfeenahmed/freellmapi

Consent is per repo: agreeing here covers this repo and this provider only. It
lasts until you withdraw it, or until this notice changes (you will be asked
again). To withdraw it, run:

  company consent free-tier --revoke
```

Agreeing is **per repo**. Before free models may receive a repo's code, run this
inside it and type `yes`:

```bash
company consent free-tier
```

### The terms you accept

```text
TERMS OF USE

  * Company OS is licensed for non-commercial use under PolyForm Noncommercial License 1.0.0
    (commercial licence on request, see LICENSE).
    Commercial licence contact: COMMERCIAL_CONTACT_PLACEHOLDER
  * It comes with no warranty.
  * The authors accept no liability for anything the AI agents it runs do or get
    wrong, including changes to your code, data loss or costs.
  * If you use free-tier model providers, their own terms apply to you.
```

### Without prompts

```bash
./install.sh --non-interactive --accept-terms --engine claude --yes
OPENAI_KEY=... ./install.sh --non-interactive --accept-terms \
  --engine byok --provider openai --key-env OPENAI_KEY
```

With `--provider other`, add `--base-url` and `--model`. A key is never taken on
the command line: `--key-env` names the environment variable that holds it. `./install.sh --help` lists every flag. `--yes` installs
the private venv's packages and runs the engine install and service commands
without asking, and
`--skip-self-test` skips the test suite at the end.

### What setup creates or edits (to uninstall, remove these)

`~/.company` is `$COMPANY_HOME` if you set it.

| Path | When | What it is |
|---|---|---|
| `~/.company-os/` | `get.sh` | The Company OS checkout |
| `~/.zshrc` or `~/.bashrc` | always | One `PATH` line ending `# company-os` |
| `~/.company/bin/uv` | only if no Python 3.11+ was found and you said yes | The uv binary (a pinned release) used to install Python; it is not put on `PATH` |
| `~/.company/python/`, `~/.company/uv-cache/` | same | The managed Python 3.12 (used by setup and to build the venv), and uv's download cache |
| `~/.company/node/` | only if the choice needs Node, none in range was found, and you said yes | The managed Node 22 from nodejs.org (and npm). An `npm install -g` that setup runs puts its CLI here too. It is not put on `PATH`; `~/.company/downloads/` holds the download only while setup runs |
| `~/.company/venv/` | always | Private Python environment: PyYAML and Textual, pinned (`tools/company/requirements.txt`). `company` runs from it when it is there. Re-running setup updates or rebuilds it; an older `~/.company/tui-venv/` is still used if it is ready, and never removed |
| `~/.company/machine.yaml` | always | Engine, terms acceptance, gateway URL |
| `~/.company/recent.json` | when the app opens in or onboards a repo | The app's recent projects: up to 10 paths, mode 0600. An unreadable one is set aside as `recent.json.bad` |
| `~/.company/credentials.env` | choices 1, 2 | Your keys, mode 0600 |
| `~/.company/config/providers.yaml` | choices 1, 2 (3 to 5 only reset its default) | Which model provider is used |
| `~/.company/opencode/pm.json` | choices 1, 2 | OpenCode's config for the PM (`~/.config/opencode` is not touched) |
| `~/.company/freellmapi/` | choice 1 | FreeLLMAPI and its `.env` |
| `~/.company/logs/` | choice 1 | Gateway logs (macOS) |
| `~/Library/LaunchAgents/com.company-os.freellmapi.plist` | choice 1, macOS | Gateway service: `launchctl bootout gui/$(id -u) <that file>`, then delete it |
| `~/.config/systemd/user/company-os-freellmapi.service` | choice 1, Linux | Gateway service: `systemctl --user disable --now company-os-freellmapi.service`, then delete it |
| `~/.claude/agents/`, `~/.claude/skills/` | choice 3 | Symlinks into the checkout |
| `~/.claude/settings.json` | choice 3 | Four hooks (previous file kept as `settings.json.bak-company-os`) |
| `~/.claude/CLAUDE.md` | choice 3 | A block between `company-os:start` and `company-os:end` |
| `~/.codex/AGENTS.md` | choice 4 | The same kind of block |

`~/.claude` and `~/.codex` are `$CLAUDE_CONFIG_DIR` and `$CODEX_HOME` if set.
An engine CLI you approved is installed wherever its vendor's installer puts it.

## Onboarding a real repo

Company OS is aimed at **brownfield work** — half-built and live repos being
upgraded, not greenfield scaffolds. Four commands, in this order:

```bash
cd /path/to/your/repo
company init            # scaffold .company/
company detect --write  # find the stack and the strongest verify command
company baseline        # record how the repo behaves BEFORE any work
company doctor          # preflight; fix whatever it flags
```

**Keep the engine you chose at setup.** `company init` (and `company onboard`,
which runs all four) copies the default `providers.yaml` and `harness.yaml` into
`.company/config/`, where they override this computer's engine and provider.
`company onboard --keep-engine` onboards, then removes those two copies if you
have not edited them. The app's `o` key runs exactly that, and so does
`install.sh --onboard`:

```bash
~/.company-os/install.sh --onboard   # the same, from outside the app
```

Run it again after any later `company init` or `company onboard`. To give one
repo its own engine or provider on purpose, edit the copy: an edited file is kept.

**`company baseline` is the one people skip and regret.** V1 required a green
test run to close a task. On a repo that is already red — which most real repos
are — every task would be refused forever for damage the worker did not do, and
the only escapes are to fix unrelated code or to lie about the exit code.

The baseline changes the rule to **no worse than when we started**:

| Baseline | To close a task |
|---|---|
| green | must be green. Strict, unchanged from V1. |
| red | must add no failures, and must not turn a passing check red. |

It is recorded as an event, so it cannot be quietly adjusted later to make a red
run look acceptable. And a red baseline is reported loudly rather than adopted:
the pre-existing failures stay your problem, they just stop being *the worker's*
problem.

### What `doctor` checks

git repo · not `$HOME` · has commits · **working tree clean** · current branch ·
**paths without spaces** · a verify command exists · `.company/` initialised ·
**event log integrity** · event log backed up · event log tracked in git ·
baseline recorded.

Two of those are easy to underestimate on a live repo:

- **A dirty working tree.** Worktrees branch from a *committed* ref, so
  uncommitted work is invisible to every worker and at risk if you later reset.
  Commit or stash first.
- **Paths containing spaces.** Ownership globs and shell commands must quote
  them. Real repos have `Asset Audit.js` in them.

### Backing up the event log

`.company/events/events.jsonl` is the only authoritative state there is. Back it
up yourself — nothing does it automatically:

```bash
company backup          # -> ~/.company-backups/<repo>-<hash>/events-<timestamp>.jsonl
```

It is one file copy taken under the same lock every append holds, so a backup
always ends on a whole event; re-running on an unchanged log writes nothing.
`doctor` says how many events the newest backup is behind. To restore, copy a
backup over `events.jsonl` by hand and run `company rebuild --verify`.

If a crash leaves the log's last line half-written, every append refuses until
you repair it by hand (or restore) — Company OS will not guess what that line
was meant to say. `doctor` names the exact line.

### Tracking the event log in git

**New onboards should track `events.jsonl` in git** — your remote then backs it
up for free, on top of `company backup`. Company OS never edits your `.gitignore`
for this and never commits on your behalf; `company init` only tells you where
you stand:

- **Not ignored** — it prints a reminder to `git add .company/events/events.jsonl`
  and commit it yourself at least once after the first events are written.
- **Excluded by an existing rule** — it names the matching pattern. To track it,
  add a negation yourself. A directory ignore like `.company/` cannot be undone by
  a file-level `!` alone (git never looks inside an excluded directory); replace
  it with `.company/*`, `!.company/events/`, `.company/events/*`,
  `!.company/events/events.jsonl`.

Already-onboarded repos are unaffected — leaving the log ignored is a valid
choice, and Company OS's own repo ignores its own on purpose. `doctor` reports
which state you are in (tracked, ignored with the matching pattern, or never
added) as information, never as a failure.

### What counts as "green" in your stack

`company detect` picks the strongest available check and tells you how much it
proves:

| Strategy | Strength |
|---|---|
| `npm test` / pytest / unittest / `go test` / `cargo test` / `make test` | **behaviour** |
| Apps Script or plain JS with no tests → `node --check` on every source file | **syntax-only** |
| Python with no tests → `compileall` | **syntax-only** |

A syntax-only check is reported with a warning, because a worker can satisfy it
while breaking behaviour completely. It is real evidence — it genuinely fails on
a genuine break — but treat "green" as weak, and add real tests before trusting
it on live code. `npm init`'s placeholder test script is deliberately *not*
accepted: it exits 1 and tests nothing.

If nothing is detected, `detect` refuses to invent a command and says so. Set
`verify:` in `.company/config/project.yaml` yourself.

### Watching consumption

```bash
company costs
```

**Nothing here is billed in dollars.** Workers authenticate through your
claude.ai login — `worker.py` strips `ANTHROPIC_API_KEY` specifically so a stale
key cannot divert them to separate API billing — so runs draw down **subscription
usage**, not money.

Claude Code still reports `total_cost_usd` in every result. That is a
**client-side estimate** of what the same work would have cost through the API,
computed from token counts against list prices. It is useful for comparing runs
against each other and useless as a bill, so `company costs` labels it
`api_equivalent_usd` and leads with tokens instead.

Tokens are what a subscription actually meters, and the shape is not what you'd
guess. Across 16 fixture runs:

| | tokens |
|---|---|
| output | 98,215 |
| cache read | **2,488,591** |

Cache reads dominate by ~25x, because a worker re-reads its cached context every
turn. That is the number to watch when runs start hitting plan limits.

### The single biggest lever: an agent's `tools:` list

An agent with no tool restriction carries **every tool definition** in context on
every turn. Measured on one machine with an identical trivial prompt:

| configuration | base context per turn |
|---|---|
| no agent — all tools | 36,151 |
| `--agent backend-engineer` (6 tools) | **6,016** |
| `--agent code-reviewer` (4 tools) | 5,221 |
| + `--strict-mcp-config` | 4,907 |

**83–86% of a worker's per-turn cost is tool definitions it never calls.** The
`tools:` line in an agent file removes the definitions, not just permission to
use them, and the saving is paid back on every turn.

Two things this measurement corrected:

- Disabling MCP servers and plugins saves only ~3% (35,883 → 34,706). It is the
  obvious lever and it is nearly worthless on its own.
- `company-pm` originally had no `tools:` list, so it paid 36,151 per turn as the
  longest-running agent in the system. Adding one took it to 10,811 — **~659,000
  tokens saved on a single 26-turn run.**

So: give every agent an explicit `tools:` list, and add a tool to it only when
the agent genuinely cannot work without one.

### The second lever: what accumulates

Base context is only part of it — measured workers averaged 8,000–15,600 per
turn against a 6,000 base. The rest is conversation: file contents and command
output, re-read on every subsequent turn. The worker agents are instructed to
send bulky output to a file and read the tail, and to grep rather than read whole
files. Explicitly **not** to check less — only to carry less.

## Commands

| Command | Purpose |
|---|---|
| `company init` | Scaffold `.company/` in this repo. Idempotent. Says whether git will track the event log; never edits `.gitignore` for it. |
| `company event <task> <TYPE> [--data JSON] [--evidence ...]` | Append one event. **Worker-facing.** |
| `company handoff <task> --from R --to R --stdin` | Write a handoff. **Worker-facing.** |
| `company gates --request "..." --paths <globs>` | Deterministic risk-table lookup. |
| `company plan [--spec f.json]` | Apply the risk table to a proposed task graph; refuse colliding parallel work. Also reports, informational only, `matching_lessons` and `matching_capabilities` (catalog units whose text overlaps a task's title + owned_globs). |
| `company capability load <unit_id> [--task T]` | `tools/capability.py load`, plus a `CAPABILITY_LOADED` event. `company capability search <terms>` / `list [--type T]` pass through to the script. The script still works standalone, without recording anything. |
| `company staff [--project P]` | Apply a plan: tasks in the log, branches and worktrees on disk. |
| `company run <task> --role <agent>` | Launch a Tier-2 worker: worktree, packet, supervision, budget. |
| `company gate-group <gate_group> --role <agent>` | One gate launch for several tasks sharing a `gate_group` — combined diff, one verdict per task, not one launch each. |
| `company task show\|advance <id>` | Inspect, or transition (enforces the Evidence Rule). |
| `company integrate [--task T]` | Rebase into `integration`, run the suite there, merge **only** on green. |
| `company rebuild [--verify]` | Replay events into views; `--verify` compares instead of writing. |
| `company backfill-tokens [--dry-run]` | Reconstruct pre-capture runs' tokens from their `stdout.json` as appended `TOKENS_BACKFILLED` events. Idempotent; unreconstructable runs are listed, never zero-filled. |
| `company quarantine-lessons [--project P] [--dry-run]` | Mark contaminated `LESSON_RECORDED` events (e.g. a test-isolation leak) as `LESSONS_QUARANTINED` so `lessons.fold()` skips them. Append-only — the original events are never edited or deleted. |
| `company goal define --level mission\|objective\|key_result --title "..." [--parent G] [--measure JSON] [--id G-NNN --reason "..."]` | Define or revise a goal (ADR-006). A mission has no parent; a key result requires a numeric `measure`. |
| `company goal link <goal> --tasks T1,T2 [--unlink] [--reason "..."]` | Link tasks to a goal, or unlink. A reason is required to retro-link a task that's already terminal. |
| `company goal assess <goal> --verdict achieved\|not_achieved\|inconclusive --evidence ... [--measured JSON]` | Record an outcome assessment, independent of task status. A bare commit SHA is not accepted as evidence. |
| `company goal close <goal> --disposition abandoned\|superseded --reason "..."` | Close a goal so it stops showing as unassessed. |
| `company goal tree [--json]` | The mission → objectives → key results tree, each node with delivery, outcome, and spend. |
| `company goal show <goal>` | One goal: linked tasks, assessment history, flags, budget vs. spend. |
| `company goal gaps` | Ungoaled tasks, `awaiting_assessment`, `stale`, `self_assessed`, and other goal-hygiene flags — information, not a gate. |
| `company routine define --cron "M H DOM MON DOW" --spec f.json\|JSON [--id R-NNN --reason "..."] [--enable\|--disable]` | Define or redefine recurring work: a plan spec on a UTC cron schedule (`*`, numbers, ranges, lists, `/step`). `--disable` retires it. |
| `company routine list\|due [--now ISO]` | Every routine with its last fired slot; or which are due now (read-only). |
| `company routine fire <R-NNN>\|--due [--now ISO]` | Turn a due slot into PLANNED tasks through the same checks as `company plan`. Once per slot; never launches a worker. |
| `company status [--json]` | Derived state only. Never estimated. `--json` also carries `running_workers` (started minus exited: actor, role, task, started_at) and `last_activity` (ts of the last event). |
| `company portfolio [--json]` | Read-only, every repo in the machine registry (up to 30) as one row: state counts, blocking/open escalations, running workers, last activity, and today's *settled* spend (exited workers only). A missing, not-onboarded or unreadable repo gets a row with `error`. Writes nothing to any repo. |
| `company report` | Executive summary: outcomes, not activity. |
| `company escalate --kind K --need "..."` | Ask the CEO for something the PM cannot do or decide. |
| `company resolve <ESC-id> --resolution "..."` | CEO: answer an escalation. |
| `company gallery [--script\|--open]` | Compute how many tmux panes the run needs, or open them. |
| `company stop` | Kill every worker; preserve every worktree. |
| `company session announce --doing "..." [--globs g,g]` | Tell peer PM sessions on this checkout what you're doing right now. |
| `company session list` | Every announced session, most-recent first — check before staffing new work. |
| `company session done` | Clear your entry (on finish, handoff, or session end). |
| `company session ping --target T --message "..."` | Fallback when `SendMessage` isn't bound/erroring: push a tagged message into a peer's tmux pane. |

Workers only ever see two of these: `event` and `handoff`.

Exit codes: `0` ok · `1` usage/environment · `2` missing evidence · `3`
Evidence Rule refusal · `4` replay mismatch.

### The Command Center (terminal app)

`company tui` opens on the **Command Center** when the machine's repo list
(`~/.company/recent.json`) holds two or more onboarded repos (the one you are in
counts); with fewer it opens as before. `C` opens it from any screen, and it is
the last entry in the sidebar, so the number keys keep their screens. `Tab`, `[`
and `]` switch its tabs; `R` reads again.

| Tab | Shows | Keys |
|---|---|---|
| **Board** | One row per repo: workers, tasks by state (R review · IP in progress · Rdy ready · Done · Blk blocked), blocking escalations, last activity, *settled* spend today (workers that have exited; a live worker's spend is not known) | `Enter` makes it the app's repo, as on Projects |
| **Inbox** | Every open escalation across repos, blocking first, then oldest | `Enter` opens it (need, options, commands), `r` resolves it |

Resolving from the Inbox is the Escalations screen's flow (type the resolution,
confirm the exact command, run `company resolve`), run in **that item's repo**:
its folder as the working directory and its `.company/` as `COMPANY_ROOT`, never
the repo the app is in. The confirmation names the repo path above the command,
and nothing runs if the repo has no `.company/`. This is the only action; the
screen writes nothing else.

Each repo is read on its own, three at a time, off the UI thread, and only while
the screen is on show; rows appear at once and fill in as reads land (`reading
2/4 repos`). A repo that is missing, not onboarded or unreadable stays on the
board with its reason (an unreadable one keeps its last good numbers, marked
`stale`), and its escalations stay in the Inbox under a banner naming it.
`company portfolio --json` prints the same per-repo rows for other tools.

## Execution tiers

Pick the cheapest that works. Tier inflation is the main failure mode.

- **Tier 0** — the PM does it inline. Most requests.
- **Tier 1** — a subagent. Read-heavy work whose output is a judgment: review,
  QA, security, research. No worktree, no branch, no supervision.
- **Tier 2** — a headless `claude -p` worker with its own worktree, branch, and
  permission set. Only for parallel implementation producing substantial diffs.

A task that could have been Tier 1 but ran as Tier 2 is a defect.

## Efficiency addendum (v1)

Three things quietly inflate cost even though nothing forbids the cheap path:
tier inflation (smallest team was advisory, not a default), gate-by-default
(review firing on work the risk table never asked for), and context bloat
inside one long PM session. Delta on top of the two ideas above:

- **Fast path is the default, not a judgment call (D9).** A request with zero
  risk-trigger hits (`config/risk-triggers.yaml`) and a diff within
  `fast_path`'s bounds (default: ≤1 file, ≤50 lines) is Tier 0 by default.
  `company gates --files-touched N --diff-lines N` reports it; escalating
  past it needs a recorded reason, the same discipline D4 already applies to
  adding a gate.
- **Review is risk-based now, not universal (D10).** `baseline_gates` is
  empty — a docs change with no trigger hit is author → hook-verified exit
  code → DONE, no review event. Adding review back on an untriggered task is
  a scope addition and needs the same recorded reason (`staffing.reconcile()`
  already refuses an unreasoned addition — this required no new code, just
  removing review's special-cased universal status).
- **Model/effort scale with tier and risk, not with anxiety (D11).**
  `config/staffing.yaml` maps tier → model/effort/thinking; `worker.py` sets
  `--model`/`--effort` on every launch from it, and `MAX_THINKING_TOKENS=0`
  for the mechanical, ungated case (no CLI flag for thinking exists).
  Escalating the model is the same "needs a reason" discipline as everything
  else here — never a default "just in case", because switching mid-task
  busts the prompt cache and re-prefills the whole conversation at full price.
- **Session hygiene is a habit, not a config knob:** `/clear` between
  unrelated requests, `/compact` before stepping away rather than after, and
  saying "this is routine, keep it fast" up front removes the PM's own
  temptation to over-investigate a one-file fix. See `agents/company-pm.md`.

Native Claude Code features this leans on instead of custom machinery:
subagent forking (a forked Tier-1 subagent inherits the parent's context and
cache instead of re-reading it), `--model`/`--effort` per launch,
`--max-budget-usd` as a process-level spend cap underneath `company stop`
(which additionally preserves worktrees — Company OS state the native flag
doesn't know about), and the native per-session/concurrent subagent caps,
which this repo's own `budgets.yaml` (4 concurrent Tier-2 workers) already
sits comfortably inside of.

## Why `claude -p` and not `--bg`

They are mutually exclusive: `claude -p` rejects `--bg`. Background sessions
give a nicer human surface (agent view, automatic worktrees) but no
machine-checkable return value. `-p` returns a structured result, an exit code,
and a `session_id` for a process we own. The Evidence Rule is made of
checkable things, so the checkable surface wins.

The consequence is permanent: **agent view cannot observe Company OS workers.**
Watch `.company/state/workers/<id>/` instead.

## Things that will bite you

These were all found the hard way, in real runs.

- **`claude -p` hangs forever on an inherited open stdin.** Workers get the
  packet on stdin and an explicit close. Never launch one with stdin attached
  to a live pipe.
- **`--allowedTools` is variadic and will eat your prompt.** Written as
  `claude -p --allowedTools "Read,Bash" "do the thing"`, the prompt is parsed as
  another tool name and Claude Code exits with *"Input must be provided either
  through stdin or as a prompt argument"*. Always pass the prompt on **stdin**,
  which is what `worker.py` does anyway.
- **`ANTHROPIC_API_KEY` silently overrides your claude.ai login.** If it is set
  and invalid, `claude -p` returns `terminal_reason: "api_error"` with zero
  tokens consumed and no useful message. `worker.py` strips it.
- **A worker lives inside its worktree.** Owned globs must resolve against the
  worktree, not the main checkout, or the ownership guard locks the worker out
  of its own files.
- **`--bare` skips hooks**, so it cannot be used for Tier-2 workers — the
  ownership guard would not load.
- **Non-bare `-p` loads `~/.claude/CLAUDE.md` into every worker.** Keep it small
  or every worker pays for it.
- **`--worktree` names branches `worktree-<name>`** and enables a static Bash
  command-shape checker. We use plain `git worktree add` to control branch
  naming; see the residual gap below for what that costs.
- **There is no `--max-turns` CLI flag.** Turn ceilings come from `maxTurns` in
  agent frontmatter.
- **A worker does not get to name itself.** `$COMPANY_ACTOR` is set by the
  launcher and overrides any `--actor` a worker passes. Left unenforced, a
  worker can sign its own gate under a reviewer's name — a real reviewer run
  signed itself `qa/verifier` rather than its assigned id.
- **A finished worker leaves the same dead pid file as a crashed one.** Only a
  terminal event in the log distinguishes them, so liveness alone must never be
  the stall signal.
- **`os.kill(pid, 0)` succeeds on a zombie.** An exited-but-unreaped worker
  would otherwise hold its concurrency slot and queue everything behind a corpse.
- **A headless PM cannot leave work running past its own turn.** Claude Code
  kills a `-p` run's background shell tasks seconds after its final result, so a
  worker started with `company run ... &` dies mid-edit — however truthfully the
  PM reported it as running. Use `company run --detach`, which puts the
  supervisor in its own session. This is the single most important thing to know
  before letting a PM orchestrate headlessly.
- **Two workers in one worktree overwrite each other.** `--detach` makes this
  easy to do by accident, so `launch` refuses a second live worker on a task.

## Bash containment: OS sandbox + merge-time ownership check

The ownership hook (`guard_paths.py`) sees `Write`, `Edit`, and `NotebookEdit`,
not `Bash`, and `protect_branches.py`'s command-string patterns are easy to
route around (`cd /repo && echo > f`, `../../../`, `python3 -c`). Two layers
now close that, neither of which parses commands:

1. **OS sandbox at launch.** Every `claude` launch — task workers, gate
   groups, *and* advisors — gets `--settings` with Claude Code's own sandbox
   (Seatbelt on macOS; `worker.sandbox_settings()`): Bash and everything it
   spawns may write only to the launch cwd (the task worktree; an empty
   scratch dir for advisors) plus the `.company/` dirs the `company` CLI
   writes (`worker.SANDBOX_WRITABLE`); `.company/secrets` is unreadable;
   `failIfUnavailable: true` and `allowUnsandboxedCommands: false` mean no
   silent unsandboxed fallback. A harness that can't carry it refuses to
   launch unless it declares `self_sandboxed: true`.
2. **Ownership at merge.** `company integrate` refuses any task whose
   `git diff integration...branch` touches a path outside its `owned_globs`
   (same `pathrules.check` as `guard_paths.py`; not bypassable with `--force`).

Still open: the sandbox's boundary is the whole worktree plus
`.company/events`, so a worker can append raw lines to `events.jsonl`
without going through `company event`'s `$COMPANY_ACTOR` check. Closing that
is an event-log trust problem, not a sandbox one. Under
`--dangerously-skip-permissions` sandboxed network egress is auto-approved
(filesystem confinement still holds).

## Fixed: the guards used to only apply inside a spawned Tier-2 worker

`guard_paths.py`/`guard_secrets.py`/`protect_branches.py` all used to start
with `task_id = os.environ.get("COMPANY_TASK"); if not task_id: allow()` —
meaning the main `company-pm` session, an officer advisor session, and any
plain Claude Code session run in this repo by hand had **no deterministic
guard at all**, only model judgment, the same as any other repo. If a
prompt-injection payload reached one of those sessions (a file it read,
WebFetch content), nothing stopped it structurally.

**2026-10-21 (ECC donation):** `guard_secrets.py` and the command-pattern
rules in `protect_branches.py` (force-push, protected-branch checkout,
destructive deletes, secret exfiltration via shell) now fire in **every**
session — `$COMPANY_TASK` is read only to attribute the event-log record to
a real actor, and its absence falls back to `pathrules.resolve_repo_context()`
(walk up from cwd to find the repo) instead of short-circuiting. `guard_paths.py`'s
ownership check, and `protect_branches.py`'s worktree-escape check, are the
one piece that stays worker-only on purpose: "ownership" (`owned_globs`) and
"worktree" are concepts that only exist for a spawned worker — the PM
session operates on the real repo directly, with no owned-globs/worktree
boundary to enforce in the first place. See `tests/test_hook_guards.py`.

## Layout

```
.claude-plugin/plugin.json
agents/          13 roles: company-pm, backend/frontend-engineer,
                 code-reviewer, qa-engineer, security-reviewer, pen_test,
                 cfo/ciso/coo/cto-advisor, product-designer, video-editor
plugins/business/ optional business plugin: finance-analyst, legal-analyst
                 (its own agents/ and .claude-plugin/plugin.json; see its README)
hooks/           6 scripts: guard_paths.py · guard_secrets.py ·
                 protect_branches.py · emit_exit.py · policy.py · guard.py
                 (non-Claude harness shim) · plus hooks.json
config/          risk-triggers.yaml · quality-gates.yaml · budgets.yaml
                 (copied into the target repo by `company init`)
tools/company/   eventlog · taskstate · pathrules · packet · worker · staffing
                 slots · integrate · render · cli
tools/mkfixture.sh
fixtures/expense-demo/
tests/
```

In a target repo, `.company/` holds operational truth: `events/`, `tasks/`,
`handoffs/`, `decisions/`, `escalations/`, `state/workers/`, `worktrees/`,
`reports/`.

`.claude/` describes behaviour. `.company/` describes truth. Nothing in
`.claude/` is ever the authoritative record of what the company is doing.

## The CEO is a capability, not just an approver

Riyan is CEO, CTO, product owner and client, and he is not a silent observer.
He can do things the PM structurally cannot: open tmux sessions, supply a
credential, reach a system the PM has no access to, decide between two options
that are both defensible, authorise spend.

So **being blocked in silence is the failure, not asking.** "Minimise
coordination" means don't make him schedule your work — it never meant never
ask. `company escalate` is the channel, and `status` puts a blocking ask above
everything else, ending with `Next  you — ESC-001: ...`.

Escalations are events like everything else. The files under
`.company/escalations/` are a rendered view, and a resolution stays in the log
as a permanent record of who decided what.

The tmux gallery works the same way: the PM runs `company gallery` to compute
how many sessions and panes the current run needs, then escalates that number
with the exact command. It never sits without observability because it cannot
open a window.

The gallery is display only — every pane is a `tail -f`. A test asserts the
generated script contains no `company event`, no `company run`, and no `git`.
Kill the tmux server mid-run and nothing about the loop changes.

## Not built yet

- **`company decision`** for ADRs in `.company/decisions/` — **frozen (F-7).**
  ADRs are written by hand until a real need reopens it.

## Tests

```bash
python3 -m unittest discover -q tests
```

Stdlib only — no pytest, no dependencies. The event-log suite spawns 8
concurrent processes writing 200 events to prove the lock holds.

A GitHub Actions workflow (`.github/workflows/tests.yml`) runs the suite on
every push/PR. For a fast local fail before that, activate the tracked
pre-commit hook once per clone:

```bash
git config core.hooksPath tools/git-hooks
```

## Licence

Company OS may be used for non-commercial purposes under the PolyForm
Noncommercial License 1.0.0. A commercial licence is available on request. It
comes with no warranty, and no liability is accepted for anything it or the AI
agents it runs do. The full text and the contact are in [LICENSE](LICENSE).
