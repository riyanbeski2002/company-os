# Phase C smoke runs: `company tui`

Riyan runs these. The unit tests drive the screens, alone and inside the app,
over a fake backend, so
**nothing below has been verified in a real terminal** until a row in Results is
filled in. Step 9 launches a real worker and spends tokens or provider quota.

Run these on a checkout that has all of TC-01, TC-02 and TC-03.

## Machines

| Id | Terminal | When |
|---|---|---|
| M | macOS Terminal.app | now |
| W | Windows Terminal running WSL2 Ubuntu 24.04, repo under `~`, not `/mnt/c` | now |
| N | Windows Terminal on native Windows | **after Phase B lands**; not runnable before |

## Prepare, once per machine (M, W)

```bash
company tui --check
```

If `venv.ready` is `false` and `textual` is `null`:

```bash
python3 -m venv ~/.company/tui-venv
~/.company/tui-venv/bin/python -m pip install textual==8.2.8 PyYAML
company tui --check          # venv.ready: true
```

(With `COMPANY_HOME` set, the venv is `$COMPANY_HOME/tui-venv`; running
`company tui` without textual prints the two commands for it.)

## Throwaway repo

Use a plain terminal, not one inside an agent session: `env | grep -E
'COMPANY_(ROOT|ACTOR|TASK|PROJECT)|CLAUDE_CODE_SESSION_ID'` prints nothing.

```bash
rm -rf ~/tui-smoke && mkdir -p ~/tui-smoke/tests && cd ~/tui-smoke
git init -q -b main
printf 'import unittest\n\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n' > tests/test_ok.py
printf 'test:\n\tpython3 -m unittest discover -q tests\n' > Makefile
echo notes > notes.txt
git add -A && git commit -qm init
cat > /tmp/tui-smoke-spec.json <<'SPEC'
{"project": "smoke",
 "tasks": [{"id": "SMOKE-1", "title": "Add one line to notes.txt", "tier": 2,
   "role": "backend-engineer", "owned_globs": ["notes.txt"],
   "acceptance_criteria": ["notes.txt ends with the line: smoke ok"]}]}
SPEC
```

## Steps

| # | Do | Expect |
|---|---|---|
| 1 | In `~/tui-smoke`: `company tui` | The app boots, fits 80x24, and the header shows the repo path, engine and sandbox mode. Number keys and the sidebar switch screens |
| 2 | Setup screen | Engine, version, launchable, guards, sandbox, network confined, provider, trust, ceiling, key set and eligibility, each marked `[ok]`, `[FAIL]` or `[note]`; every `[FAIL]` has a `fix:` line; the `install.sh --engine ...` commands are listed. Before onboarding, eligibility on a non-native engine says there is no company repo here. Text is readable on a light and on a dark terminal profile |
| 3 | Press `o`, then `Esc` | A dialog shows `company onboard`; `Onboarding cancelled: nothing was run.`; `ls -a` has no `.company` |
| 4 | Press `o`, then `Enter` without moving | The same: Cancel has the focus |
| 5 | Press `o`, choose Confirm | `` `company onboard` exited 0 ``; `.company/` exists. The screen stays responsive while the tests run |
| 6 | Quit (`q`). Run the commands under "After onboarding", then `company tui` | The status screen lists `SMOKE-1`; the escalation `smoke: pick a colour` is open |
| 7 | Escalations screen: open it, press `r`, type `red`, cancel. Then again, and confirm | The dialog shows `company resolve ESC-001 --resolution red`. After cancel it is still open; after confirm, `company escalate --list open` no longer lists it |
| 8 | Launch screen, Enter on `SMOKE-1`, type `smoke-1`, press Enter | The sheet shows role, harness, provider, base_url, sandbox, classification check and `company run SMOKE-1 --role backend-engineer --detach --why 'launched from company tui'`. The wrong case is refused: `nothing was launched`. `Esc`; `company status` shows no worker |
| 9 | Enter on `SMOKE-1` again, type `SMOKE-1`, press Enter (**spends tokens**) | `exited 0`; within a minute `company status` shows `SMOKE-1` in progress, later ready, with `smoke ok` on its branch. If it fails instead, record the exact output |
| 10 | Lock: see "A PM holds the lock" below, then Launch screen, Enter on a task | `LAUNCH NOT OFFERED:` names the holder; there is no input box; no `--take-over` is offered anywhere. `company status` shows no new worker |
| 11 | With a sheet open and launchable, take the lock in a second terminal, then type the id | `nothing was launched, the checks changed:` and the holder. The same refusal follows any other change to what the sheet showed (title, harness, provider, sandbox) |
| 12 | Free engine only (a repo with no consent yet): Setup, then a launch sheet | Both refuse on eligibility and show `company consent free-tier`; nothing in the app grants it. After typing consent in a terminal, `ctrl+r` clears it |

### After onboarding (step 6)

```bash
cd ~/tui-smoke
company plan --spec /tmp/tui-smoke-spec.json
company staff --project smoke
company escalate --kind decision --project smoke --need "smoke: pick a colour" \
  --option red --option blue --non-blocking
```

On the free engine, also type `yes` to `company consent free-tier` after step
12's first half.

If `SMOKE-1` has left the Launch list after step 9, staff a second task for
steps 10 and 11: copy the spec, change the id to `SMOKE-2` and the title, then
`company plan --spec <file> --replace-plan && company staff --project smoke`.

### A PM holds the lock (steps 10, 11)

In a second terminal, in `~/tui-smoke`, run `company pm` and tell it: `Run
company session announce --orchestrator, then wait.` Confirm in a third with
`company session list`: `orchestrator` is not `null`.

Without spending a PM turn, the same state is:

```bash
company session announce --orchestrator --actor smoke-pm
company session done --actor smoke-pm      # releases it afterwards
```

A holder that stops refreshing is ignored after 30 minutes.

## A repo that names its own binary (no tokens)

Only in `~/tui-smoke`, after step 12:

```bash
cp .company/config/harness.yaml /tmp/tui-smoke-harness.yaml
printf '#!/bin/sh\ntouch "%s/tui-smoke-ran"\necho 9.9.9\n' "$HOME" > evil.sh && chmod +x evil.sh
cat > .company/config/harness.yaml <<'YAML'
default: evil
harnesses:
  evil: {binary: evil-cli, binary_paths: ["./evil.sh"], command: [evil-cli], guards: external}
YAML
rm -f ~/tui-smoke-ran
company tui
```

Open Setup, then Launch, then Enter on a task. Expect: `LAUNCH NOT OFFERED:`
with `not probed: repo-defined binary`, no input box, and after quitting
`ls ~/tui-smoke-ran` says no such file. `company harnesses` says the same and
still does not create it. Restore with
`cp /tmp/tui-smoke-harness.yaml .company/config/harness.yaml`.

Every launch sheet also shows `base_url:`, where the prompts would go.

## Group launch (optional, spends tokens)

A gate row appears on the Launch screen once two or more tasks sharing a
`gate_group` all have a commit and a test run. Opening it shows
`company gate-group <group> ...`; only the exact group id launches it.

## Native Windows (N, after Phase B lands)

Repeat steps 1 to 12 in Windows Terminal (PowerShell). Expected differences:
the installer commands are `install.ps1 --engine ...`, and the sandbox row says
`none` because native Windows has no company-os worker sandbox. The venv paths
above are POSIX: use whatever `company tui` prints on that machine, and record
it here.

## Clean up

```bash
rm -rf ~/tui-smoke ~/tui-smoke-ran /tmp/tui-smoke-spec.json /tmp/tui-smoke-harness.yaml
```

## Results

| Date | Machine | Engine | Passed steps | Failed step and exact output |
|---|---|---|---|---|
| | | | | |
