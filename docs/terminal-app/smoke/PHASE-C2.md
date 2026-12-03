# Phase C2 smoke run: bare `company`, `o` and `p`

Riyan runs this. The unit tests drive the app over a fake backend and stub the
terminal hand-over, so **nothing below has been verified in a real terminal**
until a row in Results is filled in. Step 6 starts a real PM and spends tokens
or provider quota.

Run it on a checkout that has TC2-01 and TC2-02, after `./install.sh` finished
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

Run steps 2 to 9 on M and W (see PHASE-C.md for the machines).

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
