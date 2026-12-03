"""`company onboard [--keep-engine]`: init + detect + baseline + doctor, in the
order that makes each one valid.

The four-command chain was the correct sequence from the start — detect needs
init's scaffold, baseline needs detect's verify command, doctor needs both.
Chaining them by hand is just a place to typo or skip a step. This runs each
as the real `company <verb>` subprocess (so behaviour can never drift from
running them separately) and stops at the first failure with the reason,
rather than plowing on to a doctor check that was never going to pass.

--keep-engine is what `install.sh --onboard` and the terminal app's onboard
key run: `company init` copies the plugin's default providers.yaml and
harness.yaml into .company/config/, where they override the engine and
provider this computer was set up with. Afterwards the unedited copies are
removed, also after a failed step (init has already made them); an edited
copy is someone's own choice, and is kept and named.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from cliutil import emit, find_repo_root

CLI = Path(__file__).resolve().parents[1] / "cli.py"
PLUGIN_CONFIG = CLI.parents[2] / "config"
MACHINE_CHOICE_FILES = ("providers.yaml", "harness.yaml")


def keep_engine(config: Path) -> None:
    """Remove the unedited default copies of MACHINE_CHOICE_FILES from `config`
    and say what was done to each."""
    print()
    for name in MACHINE_CHOICE_FILES:
        path = config / name
        if not path.exists():
            continue
        if path.read_bytes() == (PLUGIN_CONFIG / name).read_bytes():
            path.unlink()
            print(f"removed {path} (an unchanged default): this computer's choice applies")
        else:
            print(f"kept {path}: it differs from the default, so it overrides the choice made "
                  f"on this computer. Delete it if that is not what you want.")


def _chain(root_flag: list[str]) -> None:
    exe = [sys.executable, str(CLI)]
    for name, extra in [("init", []), ("detect", ["--write"]), ("baseline", []), ("doctor", [])]:
        print(f"── {name} " + "─" * (40 - len(name)), flush=True)
        result = subprocess.run(exe + root_flag + [name] + extra)
        if result.returncode not in (0,) and name != "doctor":
            emit({"ok": False, "stopped_at": name, "exit_code": result.returncode,
                  "note": f"`company {name}` failed — fix that before continuing, "
                          f"rather than run the remaining steps against a broken state."},
                 result.returncode)
        if name == "doctor":
            raise SystemExit(result.returncode)


def cmd_onboard(args):
    root = Path(args.root).resolve() if args.root else find_repo_root() / ".company"
    try:
        _chain(["--root", args.root] if args.root else [])
    finally:
        if args.keep_engine:
            keep_engine(root / "config")


def register(subparsers):
    p = subparsers.add_parser(
        "onboard", help="init + detect + baseline + doctor, in order, stop on first failure")
    p.add_argument("--keep-engine", action="store_true",
                   help="then remove the unedited default providers.yaml and harness.yaml that "
                        "init copied, so this computer's engine choice applies")
    p.set_defaults(fn=cmd_onboard)
