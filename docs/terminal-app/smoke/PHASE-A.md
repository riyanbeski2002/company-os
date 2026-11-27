# Phase A smoke runs: setup on a clean account

Riyan runs these. The unit tests stub the engine CLIs, FreeLLMAPI and every
install command, so **nothing below has been verified on a real clean machine**
until a row here is filled in. Free and BYOK runs spend real provider quota.

## Machines

| Id | Machine | Prepare |
|---|---|---|
| M | macOS, a **new user account** | System Settings > Users & Groups > Add. Homebrew installed. |
| W | **Fresh WSL2** Ubuntu 24.04 | PowerShell: `wsl --install -d Ubuntu-24.04`. Work in `~`. |
| U | **Native** Ubuntu 24.04 | A new VM or a new user. |

Before the branch is on `main`, point `get.sh` at your checkout:

```bash
COMPANY_OS_REPO=/path/to/company-os bash /path/to/company-os/get.sh
```

Otherwise:

```bash
curl -fsSL https://raw.githubusercontent.com/riyanbeski2002/company-os/main/get.sh | bash
```

## Steps, for every machine and engine

Use a fresh account per engine, or undo the previous run with README's "What
setup creates or edits".

| # | Do | Expect |
|---|---|---|
| 1 | `~/.company-os/install.sh --dry-run --engine <e>` (after step 2 has cloned it, or from any checkout) | Every change listed as `would ...`; ends `Dry run: nothing was written.`; `ls -a ~` unchanged |
| 2 | The one command above | `Company OS setup (<dir>)`, then a numbered menu of five engines with 1 as default. The prompt is answerable although the script was piped |
| 3 | Pick the engine, with a prerequisite missing (new Ubuntu has no bubblewrap) | `MISSING` rows each with a `fix:` line; `Nothing was changed.`; exit 1; no `~/.company` |
| 4 | Run exactly the printed fixes, re-run | All rows `ok`. On U and W, if bubblewrap is installed but blocked, the printed AppArmor commands make it `ok` |
| 5 | At the terms, type `y` | `terms not accepted`; exit 1; no `~/.company` |
| 6 | Re-run, type `yes` | Setup continues |
| 7 | Engine CLI absent | Install command and source URL shown, `Run this command? [y/N]`. Answer `y`; the CLI installs. **Check each command still matches the vendor page** (they were written from memory) |
| 8 | Engine step (below) | As below |
| 9 | PATH | `PATH      added to <rc file>` |
| 10 | Wiring | The files in README's table for this engine, and no others |
| 11 | Self-check | `cli       responds`, `engine    responds`, the status block, `tests     pass`; a `NOT releasable` line while the contact placeholder is in LICENSE |
| 12 | End | `install.sh --onboard` / `company pm` instructions; the `launchable:` lines; when `no`, that workers cannot launch yet |
| 13 | New shell: `company engine status` | The chosen engine, `terms: acknowledged <date> (...)` |
| 14 | Re-run setup with the same engine | `already configured`, `already wired`; one `# company-os` line in the rc file |
| 15 | In a test repo with one commit: `~/.company-os/install.sh --onboard`, then `company engine status` | Onboard runs; `removed .../providers.yaml` and `removed .../harness.yaml`; status names the engine and provider chosen at setup, not `claude` / `native` (unless that was chosen) |

## Step 8, per engine

### `free` (M, W, U)

1. The free-tier notice is printed.
2. FreeLLMAPI clones, checks out the pinned commit and builds.
3. The service file and activation command are shown; answer `y`.
   - M: `launchctl print gui/$(id -u)/com.company-os.freellmapi` shows it running.
   - U, W with systemd: `systemctl --user status company-os-freellmapi` is active.
   - W without systemd: only a command is printed; run it in a second terminal.
4. `http://127.0.0.1:3001` opens (W: in the Windows browser too). It is not
   reachable from another machine on the network.
5. Add a provider key on the Keys page, copy the unified key, paste it. Nothing
   is echoed.
6. `FreeLLMAPI healthy, <n> models`.
7. In a test repo: `~/.company-os/install.sh --onboard`, then `company pm` is
   refused until `company consent free-tier` is typed `yes`; then it opens.
8. Add providers other than Groq (its free tier cannot run OpenCode: about 20k
   tokens a request against 7-8k a minute). Gemini's allows about 20 requests a
   day per model; read the live `/models` list rather than assuming one.

### `byok` (M, U)

1. Choose a provider, accept `INTERNAL`, paste the key (not echoed), press
   Enter to keep the model ids.
2. `provider <name> (<trust>, up to INTERNAL) written to ...`, the `models:`
   line, then `model ids: listed by the provider`, a `does not list` warning, or
   `could not check`.
3. `~/.company-os/install.sh --onboard` in a test repo, then `company pm`, one
   prompt. **Check the default model ids** (they were written from memory, never
   sent to a provider); record what each provider answers.

### `claude` (M, W, U)

1. No provider questions. Log in with `claude` if asked.
2. From another directory, `claude --agent company-pm -p "say ok" </dev/null`
   answers.

### `codex` (M, U)

1. `~/.codex/AGENTS.md` holds one `company-os` block.
2. `company pm` opens codex.

### `agy` (M)

1. If absent, only the vendor page is shown (nothing is run).
2. `agy: PM launch unverified; workers parked ...`; `company pm` is refused.

## Also, once per machine

- `ls -l ~/.company/credentials.env` is `-rw-------` (free, byok).
- W only: run setup from `/mnt/c/...` and see the `WSL2 filesystem` warning.
- U on Fedora is not in this list; the `dnf` fixes are untested.

## Results

| Date | Machine | Engine | Passed steps | Failed step and exact output |
|---|---|---|---|---|
| | | | | |
