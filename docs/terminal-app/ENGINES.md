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
| claude | macOS | Vendor installer command (shown, you approve it). Writes `~/.claude` (or `$CLAUDE_CONFIG_DIR`): symlinks `agents/*.md` and `skills/*/`, four hooks in `settings.json` (backup `.bak-company-os`), a pointer block in `CLAUDE.md`. A real file already there is skipped and reported. | `~/.claude/agents/` (symlinks); `claude --agent` | `claude-plugin`: `policy.py` runs on every tool call, via `hooks/hooks.json` | The installer's four user-scope hooks apply. `protect_branches.py` (`policy.py`'s command rules: force-push, remote branch deletion, protected-branch checkout, database destroy, secret reads and commits, and the rest) and `guard_secrets.py` (Read/Grep of a secret file inside a repo) **fire on the PM**. `guard_paths.py` and `emit_exit.py` are inert without `$COMPANY_TASK`: **no ownership guard**. The repo's own `.claude/settings*.json` loads too and can switch hooks off (`disableAllHooks`) or add its own env and hooks. | Claude Code's own Seatbelt sandbox, network confined to its proxy. **Gate roles** (code-reviewer, qa-engineer, security-reviewer) also get `allowLocalBinding`, so they reach **every localhost service**. | Anthropic; or the provider the **machine's** `providers.yaml` routes `company-pm` to (BYOK / FreeLLMAPI) via `ANTHROPIC_BASE_URL` | No OS sandbox and no ownership guard on the PM session, and the repo's Claude settings can turn its hooks off. With an `auth: none` provider, what claude sends that endpoint from its own stored login is not controlled here (not verified). |
| claude | Linux | Same as macOS | Same | Same | Same | Claude Code's own bubblewrap sandbox (needs `bwrap` and `socat`); `failIfUnavailable` refuses a launch without it. What the gate roles' `allowLocalBinding` opens here is not verified. | Same | Same; plus user-namespace restrictions (some Ubuntu) make workers refuse to launch |
| claude | WSL2 | Same; a repo under `/mnt/<drive>/` gets a warning | Same | Same | Same | As Linux | Same | As Linux |
| opencode | macOS | Vendor installer or `npm i -g opencode-ai`. Writes only `<machine home>/opencode/pm.json` (provider block, `company-pm` agent, PM permissions). Never `~/.config/opencode`. | `pm.json`'s `agent.company-pm.prompt` (the persona body); a worker's packet | Rendered subset, not `policy.py` per call: edits only inside owned globs, reads of secret files denied, authority-table shell commands denied, `external_directory` denied. opencode 2.2.2 has no blocking pre-tool hook. | No hooks (the four above are Claude's). The authority table's ask tier is `ask`, shell commands naming `company consent` are `deny`, every other shell command is allowed. These match command text, and `company consent` itself only checks that stdin and stdout are terminals: **neither stops a same-user PM shell from forging consent**. Project config (`opencode.json`, `.opencode/`) is disabled and the session runs `--standalone`. No secret-file deny, no ownership, no OS sandbox. | company-os's Seatbelt wrapper (`sandboxrun`): writes to the worktree and a few dirs; secret files and credential stores deny-read at the OS layer too. Network, **provider on this machine**: this machine only, but **every localhost port** (opencode's own server needs them), so any local TCP service is reachable. **Remote provider: open**, any host. | The provider routed to the role (the PM's by the machine's `providers.yaml`): FreeLLMAPI and from there its upstream providers (Groq, Gemini, ...), or the BYOK provider. A free tier may log and train on it. | `policy.py` per call; a network limit tighter than "this machine" (local provider), or any (remote); a spawned `opencode serve` daemon must be reaped; no API cost reporting. Not verified: whether the opencode binary reads a repo's `.env` into the PM session. |
| opencode | Linux | As macOS | As macOS | As macOS | As macOS | company-os's bubblewrap wrapper: the worker gets its **own network namespace**, and the one way out is a relay to the provider's `host:port`. A remote IP address, or a provider with no `base_url`, is refused. | As macOS | `policy.py` per call; the shell cannot fetch packages; a provider reachable only through a proxy does not work; a branch's ref cannot be granted alone, so sibling `task/*` branches are writable; refused where user namespaces are blocked; reaping, cost reporting and `.env` as on macOS |
| opencode | WSL2 | As Linux | As macOS | As macOS | As macOS | As Linux (own network namespace, relay to the provider only) | As macOS | As Linux |
| codex | macOS | Vendor `brew install --cask codex` or `npm i -g @openai/codex`. Writes only a marked pointer block in `($CODEX_HOME or ~/.codex)/AGENTS.md`. | No `--agent`: the persona is `company pm`'s first prompt, and the worker's packet for workers | `shim`: `hooks/guard.py codex` as a `hooks.PreToolUse` `-c` layer, with `--dangerously-bypass-hook-trust`. Verified live on codex-cli 0.163.0 (re-run after any upgrade). | The same hook layer, **without** the trust bypass: codex skips an untrusted hook it has not been told to trust. When it runs: `policy.py`'s command rules, and a tool name the shim does not know is denied. No ownership guard (there is no task) and no secret-file read rule beyond the command rules. A repo's `AGENTS.md` and `.codex/` load as codex itself decides; `company pm` does not refuse them. | codex's `workspace-write` sandbox, network off | OpenAI (ChatGPT login). A non-native provider is refused: the plugin's `harness.yaml` gives codex no `provider_env`. | No per-call secret-read rule beyond the shim. A repo's own `.codex/` hooks would run unreviewed under the workers' bypass, so such a repo is refused for workers (not for the PM). |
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
- **opencode's network confinement depends on the platform.** On Linux and
  WSL2 a worker has its own network namespace and only the relay to the
  provider's `host:port`. On macOS a provider on this machine leaves every
  localhost port open, and a remote provider leaves the network open.
- **opencode's PM session is `opencode mini --standalone --agent company-pm`**
  with project config disabled. `mini` is the interactive form of 2.2.2 that
  takes `--agent`; without `--standalone` it would attach to the shared
  background service, which never sees the launch's config.
- **codex's PM session is guarded only by the shim's command rules.**
- A PM session on any engine has no OS sandbox: it is a person's own session
  in their own repo, with that person's access.

## What the repo can and cannot change about the PM

Because the PM is unsandboxed, `company pm` builds its launch from the plugin
and the machine only:

- **harness spec** (provider env var names, `strip_env`, the codex hook layer)
  and the claude PM's model: the plugin's `config/harness.yaml` and
  `config/staffing.yaml`;
- **provider** (endpoint, key variable, trust, models): the `providers.yaml`
  in the machine home's `config/` directory, else the plugin's. A repo's
  `.company/config/providers.yaml` neither routes nor redirects `company-pm`;
  it still routes workers. `company pm` prints a note when the repo has its own
  copy of any of these three files;
- **engine**: `--engine`, else `machine.yaml`, else the plugin's default;
- **environment**, for any non-native provider: the harness's `strip_env`,
  `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are removed before the
  provider's own variables are set. For opencode that also removes `GH_TOKEN`,
  `GITHUB_TOKEN`, `GIT_ASKPASS`, `SSH_AUTH_SOCK`, `DOCKER_HOST`, `TMUX` and
  `XDG_RUNTIME_DIR` among others, so SSH-agent pushes, token-based `gh`, tmux
  panes and a rootless Docker socket are unavailable from that session.

The repo still decides eligibility (its `data_classification` and its signed
consent), and an engine reads the repo as it always does: Claude Code its
`CLAUDE.md` and `.claude/settings*.json`, codex its `AGENTS.md` and `.codex/`.
For opencode, project config is disabled; the user's own global opencode config
still loads.

## Refusals before any engine starts

`company pm` stops, with the check's own message and no fallback to another
engine or provider, when:

- the PM would talk to a non-native provider (opencode always; claude or codex
  when the machine's `providers.yaml` routes `company-pm`) and the repo is not
  eligible: a `free_tier` provider needs this repo's signed consent (`company
  consent free-tier`), any other provider's `max_classification` must be at or
  above the project's `data_classification`;
- the engine's own login looks redirected (`providers.native_problems`:
  `ANTHROPIC_BASE_URL` in a `.claude/settings*.json` in any directory from the
  current one up to the repo root; `OPENAI_BASE_URL` or a non-OpenAI
  `model_provider` for codex);
- opencode is chosen with no non-native provider, or `pm.json` was never
  written (run the installer's engine wiring);
- the engine is agy.

## Free-tier facts

- **Groq alone cannot run opencode.** Groq's free tokens-per-minute (7 to 8k)
  is below one opencode request (about 20k tokens).
- **Gemini free is about 20 requests a day per model.**
- **Model ids retire quickly.** Nothing here names one: `pm.json` carries the
  `models` the provider declares in `providers.yaml`, and asks for `auto` only
  when it declares none. The installer's engine wiring writes `pm.json`, so
  re-run it after changing the provider. `company engine status` shows how many
  models the gateway's live `/models` lists.
- `provider.no-route`, `provider.quota`, HTTP 429 and a 503 "high demand" are
  provider or rate-limit failures, not task failures.
- opencode workers are launched as `opencode run --standalone` with `PWD` set
  to the worktree, because it resolves its project from `PWD`, not the cwd.

## Where each fact is checked

`company engine status [--json]` prints: the binary and version, whether the
engine can launch a worker and why not, the guard mode, the sandbox mode and
whether it confines the network on this platform, the provider's name and
trust and whether its key is set (never the key), the terms acknowledgement's
date and licence name, the FreeLLMAPI gateway's health when one is registered,
and this repo's eligibility. `company engine check` prints the same and exits
1 if the engine cannot launch a worker.

Both report the PM's view: the plugin's `harness.yaml` and the machine's
provider routing. A repo copy's overrides (a `guards_verified` recorded only
there, say) are not reflected, and a binary a repo names is never run;
`company harnesses` shows the repo's view. "Network confined: yes" means what
the table's sandbox cell says, which on macOS is "this machine", not "the
provider only".
