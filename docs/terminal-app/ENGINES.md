# Engines: what each one installs, guards and leaks

An **engine** is the agent CLI the PM session (and, where it can be guarded,
the workers) runs in: `claude`, `opencode`, `codex`, `agy`. The code is
`tools/install/engines/`; `company pm` opens the PM in one and
`company engine status` prints the facts below for the one in use, live.

This table is meant to be unflattering. A cell that says "none" or "not" is a
protection the engine does not give; nothing here is aspirational.

## The table

"Guards" are `hooks/policy.py`'s rules (ownership, secret reads, shell rules)
or what stands in for them. "OS sandbox" is a kernel boundary around the shell
the model runs commands in.

| Engine | OS | The installer installs and writes | Personas go | Guards on workers | Guards on the PM session | OS sandbox (workers) | Prompts go to | Lacks |
|---|---|---|---|---|---|---|---|---|
| claude | macOS | Vendor installer command (shown, you approve it). Writes `~/.claude` (or `$CLAUDE_CONFIG_DIR`): symlinks `agents/*.md` and `skills/*/`, four hooks in `settings.json` (backup `.bak-company-os`), a pointer block in `CLAUDE.md`. A real file already there is skipped and reported. | `~/.claude/agents/` (symlinks); `claude --agent` | `claude-plugin`: `policy.py` runs on every tool call, via `hooks/hooks.json` | The four user-scope hooks are registered but inert unless `$COMPANY_TASK` is set, so none on the PM. The agent file's `tools:` list is the only limit. | Claude Code's own Seatbelt sandbox, network confined to its proxy | Anthropic; or the provider `providers.yaml` routes `company-pm` to (BYOK / FreeLLMAPI) via `ANTHROPIC_BASE_URL` | No OS sandbox and no hooks on the PM session |
| claude | Linux | Same as macOS | Same | Same | Same | Claude Code's own bubblewrap sandbox (needs `bwrap` and `socat`); `failIfUnavailable` refuses a launch without it | Same | Same; plus user-namespace restrictions (some Ubuntu) make workers refuse to launch |
| claude | WSL2 | Same; a repo under `/mnt/<drive>/` gets a warning | Same | Same | Same | As Linux | Same | As Linux |
| opencode | macOS | Vendor installer or `npm i -g opencode-ai`. Writes only `<machine home>/opencode/pm.json` (provider block, `company-pm` agent, PM permissions). Never `~/.config/opencode`. | `pm.json`'s `agent.company-pm.prompt` (the persona body) | Rendered subset, not `policy.py` per call: edits only inside owned globs, reads of secret files denied, authority-table shell commands denied, `external_directory` denied. opencode 2.2.2 has no blocking pre-tool hook. | The authority table's ask tier as `ask` and shell commands naming `company consent` as `deny` (patterns on the command text, so a second layer: the verb's own TTY check is the boundary). Project config (`opencode.json`, `.opencode/`) is disabled and the session runs `--standalone`. No secret-file deny, no ownership, no OS sandbox. | company-os's Seatbelt wrapper (`sandboxrun`): writes to the worktree and a few dirs, secrets deny-read at the OS layer too. Network confined to the gateway's port **only for a provider on this machine**; a remote (BYOK) provider leaves it open. | The provider routed to `company-pm`: FreeLLMAPI and from there its upstream providers (Groq, Gemini, ...), or the BYOK provider. A free tier may log and train on it. | `policy.py` per call; network confinement with a remote provider; a spawned `opencode serve` daemon must be reaped; no API cost reporting |
| opencode | Linux | As macOS | As macOS | As macOS | As macOS | company-os's bubblewrap wrapper. **Network is not confined**: bwrap cannot leave one loopback port open. | As macOS | As macOS, plus unconfined network egress; refused where user namespaces are blocked |
| opencode | WSL2 | As Linux | As macOS | As macOS | As macOS | As Linux (network not confined) | As macOS | As Linux |
| codex | macOS | Vendor `brew install --cask codex` or `npm i -g @openai/codex`. Writes only a marked pointer block in `($CODEX_HOME or ~/.codex)/AGENTS.md`. | No `--agent`: the persona is `company pm`'s first prompt, and the worker's packet for workers | `shim`: `hooks/guard.py codex` as a `hooks.PreToolUse` `-c` layer, with `--dangerously-bypass-hook-trust`. Verified live on codex-cli 0.163.0 (re-run after any upgrade). | The same hook layer, **without** the trust bypass. The PM session is guarded only by the shim's command rules, and codex skips an untrusted hook it has not been told to trust. No ownership guard applies to the PM. | codex's `workspace-write` sandbox, network off | OpenAI (ChatGPT login). A non-native provider is refused: harness.yaml gives codex no `provider_env`. | No per-call secret-read rule beyond the shim; a repo's own `.codex/` hooks run unreviewed under the bypass, so such a repo is refused for workers |
| codex | Linux | Same | Same | Same | Same | codex's own sandbox (Landlock), network off | Same | Same |
| codex | WSL2 | Same | Same | Same | Same | As Linux | Same | Same |
| agy | macOS | Nothing. No scriptable install: the vendor page only. `wire()` changes nothing. | n/a | **None: agy workers stay parked.** Its hook works, but no sandbox confines its shell: when the file tool was refused, the model wrote with `echo >`. | `company pm --engine agy` is refused. Its PM launch is unverified. | None (live finding: the shell may write anywhere in `$HOME` and `/tmp` but not the workspace, the reverse of containment) | Google | Everything above |
| agy | Linux | As macOS | n/a | As macOS | As macOS | None | Google | As macOS |
| agy | WSL2 | As macOS | n/a | As macOS | As macOS | None | Google | As macOS |

## Things this table is stating on purpose

- **agy workers stay parked.** `company engine check` exits 1 for it, and
  `company pm --engine agy` is refused.
- **opencode's guards are the rendered subset**, not `policy.py` per call.
  Whatever the rendered `permission` block can say, it says; a rule that needs
  the command's context or the task (ownership by merge result, a quoted
  string in a commit message) is not evaluated. A first probe leaked a canary
  through the shell tool past a denied read tool, so secret files are denied
  at the OS-sandbox read layer too, and the shell globs name them.
- **On Linux and WSL2 opencode's network is not confined**, so a worker there
  can reach any host the machine can. On macOS it is confined to the
  gateway's port when the provider is on this machine, and not at all when it
  is remote.
- **opencode's PM session is `opencode mini --standalone --agent company-pm`**
  with `OPENCODE_DISABLE_PROJECT_CONFIG=1`. `mini` is the interactive form of
  2.2.2 that takes `--agent`; without `--standalone` it would attach to the
  shared background service, which never sees the launch's config.
- **codex's PM session is guarded only by the shim's command rules.**
- A PM session on any engine has no OS sandbox: it is a person's own session
  in their own repo, and what it runs is checked by what it asks.

## Refusals before any engine starts

`company pm` stops, with the check's own message and no fallback to another
engine or provider, when:

- the PM would talk to a non-native provider (opencode always; claude or codex
  when `providers.yaml` routes `company-pm`) and the repo is not eligible: a
  `free_tier` provider needs this repo's signed consent (`company consent
  free-tier`), any other provider's `max_classification` must be at or above
  the project's `data_classification`;
- the engine's own login looks redirected (`providers.native_problems`:
  `ANTHROPIC_BASE_URL` in a repo's `.claude/settings*.json`, `OPENAI_BASE_URL`
  or a non-OpenAI `model_provider` for codex);
- opencode is chosen with no non-native provider, or `pm.json` was never
  written (run the installer's engine wiring);
- the engine is agy.

## Free-tier facts

- **Groq alone cannot run opencode.** Groq's free tokens-per-minute (7 to 8k)
  is below one opencode request (about 20k tokens).
- **Gemini free is about 20 requests a day per model.**
- **Model ids retire quickly.** Nothing here names one: `pm.json` asks the
  gateway for `auto`, and `company engine status` shows how many models the
  gateway's live `/models` lists.
- `provider.no-route`, `provider.quota`, HTTP 429 and a 503 "high demand" are
  provider or rate-limit failures, not task failures.
- opencode is launched as `opencode run --standalone` with `PWD` set to the
  worktree, because it resolves its project from `PWD`, not the cwd.

## Where each fact is checked

`company engine status [--json]` prints: the binary and version, whether the
engine can launch a worker and why not, the guard mode, the sandbox mode and
whether it confines the network on this platform, the provider's name and
trust and whether its key is set (never the key), the terms acknowledgement's
date and licence name, the FreeLLMAPI gateway's health when one is registered,
and this repo's eligibility. `company engine check` prints the same and exits
1 if the engine cannot launch a worker.
