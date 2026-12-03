# Phase C2 smoke run: bare `company`, `o`, `p` and the Projects picker

Riyan runs this. The unit tests drive the app over a fake backend and stub the
terminal hand-over, so **nothing below has been verified in a real terminal**
until a row in Results is filled in. Step 6 starts a real PM and spends tokens
or provider quota.

Run it on a checkout that has TC2-01 to TC2-03, after `./install.sh` finished
(the private venv `~/.company/venv` holds Textual).

## Throwaway repo

Use a plain terminal, not one inside an agent session: `env | grep -E
'COMPANY_(ROOT|ACTOR|TASK|PROJECT)|CLAUDE_CODE_SESSION_ID'` prints nothing.

```bash
rm -rf ~/c2-smoke && mkdir -p ~/c2-smoke/tests && cd ~/c2-smoke
git init -q -b main
printf 'import unittest\n\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n' > tests/test_ok.py
printf 'test:\n\tpython3 -m unittest discover -q tests\n' > Makefile
git add -A && git commit -qm init
```

## Steps

| # | Do | Expect |
|---|---|---|
| 1 | `company </dev/null; echo $?` | The usage, then `2`: a pipe never opens the app |
| 2 | `company` in `~/c2-smoke` | The app opens on Status; the footer shows `p Start PM` and `q Quit`; the header names the repo and the engine you chose at setup |
| 3 | Press `p` | A notice says the repo is not onboarded and to press `o` first. Nothing started. `OK` closes it |
| 4 | Setup screen, press `o` | The dialog says it is the same as `install.sh --onboard` and that unedited default `providers.yaml` and `harness.yaml` are removed so the chosen engine applies. Cancel has the focus: `Esc` answers no and `ls -a` shows no `.company` |
| 5 | Press `o`, choose Confirm | `` `company onboard --keep-engine` exited 0 ``, the output ends with `removed .../providers.yaml (an unchanged default)` and the same for `harness.yaml`. `ls .company/config` lists neither. Setup now reports the engine you chose at setup. The screen stays responsive while the tests run |
| 6 | Press `p`, then `Esc` | A dialog names `~/c2-smoke` and the engine `company engine status` reports, and shows `company pm`. After `Esc`, nothing started |
| 7 | Press `p`, choose Confirm (**spends tokens**) | The app disappears and the PM opens in the same terminal, in `~/c2-smoke`, on the engine from step 6. Exit it (`/exit`, or Ctrl-C twice): the app comes back, intact, refreshed; if the PM exited non-zero, a notice says so |
| 8 | Quit (`q`). `printf '\n# mine\n' >> .company/config/harness.yaml`, then `company`, Setup, `o`, Confirm | The output says `kept .../harness.yaml: it differs from the default`; the file keeps `# mine` |
| 9 | Refusals, in the app: with the engine set to Gemini (`engine: agy` in `~/.company/machine.yaml`), press `p` | A notice quotes `company pm`'s own refusal (`agy cannot run the PM`); the app stays up. Restore `machine.yaml` afterwards |
| 10 | Remove the terminal's Textual: `COMPANY_HOME=/tmp/c2-empty company` (a home with no venv, and `python3` without Textual) | The usage, then one line `the app needs Textual: ` followed by the `python3 -m venv ...` and `pip install` commands, exit `2` |

Steps 11 to 17 need a second repo and the first one onboarded (step 5). Make
it, and use a plain `~/c2-outside` folder that is not a repo:

```bash
rm -rf ~/c2-two && cp -R ~/c2-smoke ~/c2-two && rm -rf ~/c2-two/.company ~/c2-two/.git \
  && (cd ~/c2-two && git init -q -b main && git add -A && git commit -qm init)
mkdir -p ~/c2-outside
```

| # | Do | Expect |
|---|---|---|
| 11 | `cat ~/.company/recent.json; ls -l ~/.company/recent.json` | `~/c2-smoke` is on the list (it was added when the app opened in it, and when step 5 onboarded it); the file is `-rw-------` |
| 12 | `cd ~/c2-two && company` (it opens on Projects: choose Setup in the sidebar), press `o`, Confirm, wait for the notice, then `q` | After the onboard finishes, within about 5s `~/c2-two` is first in `recent.json`, above `~/c2-smoke` |
| 13 | `cd ~/c2-outside && company` | The app opens on Projects (the sidebar marks it), listing `c2-two` and `c2-smoke` with their paths and `yes` under Onboarded. Nothing is marked current |
| 14 | Move to `c2-smoke`, press Enter | Status opens; the header names `~/c2-smoke`; `p` then offers the PM for `~/c2-smoke`, not `c2-outside`. Press `P`: `c2-smoke` is first and marked `▶` |
| 15 | `q`, then `rm -rf ~/c2-two`, `cd ~/c2-smoke && company`, press `P` | `c2-two` is still listed, greyed, `missing`. Enter on it says it is not a directory and the app stays on `c2-smoke` |
| 16 | On the `c2-two` row press `x`, then `Esc`; press `x` again and Confirm | `Esc` leaves it on the list; Confirm removes it, and `recent.json` no longer names it. On the `▶` row, `x` says to switch first |
| 17 | `q`. `echo '{oops' > ~/.company/recent.json`, then `cd ~/c2-outside && company` | The app opens on Status (the list reads as empty); `P` shows `cannot read .../recent.json` and no rows. The app does not crash. After `q`, `company` in `~/c2-smoke` and `ls ~/.company` shows `recent.json.bad` holding `{oops` |

Run steps 2 to 9 and 11 to 17 on M and W (see PHASE-C.md for the machines).

## Results

| Step | M | W | Notes |
|---|---|---|---|
| 1 | | | |
| 2 | | | |
| 3 | | | |
| 4 | | | |
| 5 | | | |
| 6 | | | |
| 7 | | | |
| 8 | | | |
| 9 | | | |
| 10 | | | |
| 11 | | | |
| 12 | | | |
| 13 | | | |
| 14 | | | |
| 15 | | | |
| 16 | | | |
| 17 | | | |
