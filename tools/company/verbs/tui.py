"""`company tui` — the terminal app over this CLI (tui/). textual is looked for
here, then in the private venv setup makes (the machine home's venv, where
`bin/company` already runs the CLI), then in the older tui-venv, and is never
installed for you."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import machine
from cliutil import emit
from tui import screens
from tui.backend import CompanyCLI

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "install"))

import pyvenv  # noqa: E402

CLI = Path(__file__).resolve().parents[1] / "cli.py"
REQUIREMENTS = CLI.parent / "tui" / "requirements.txt"
COMPANY_REQUIREMENTS = CLI.parent / "requirements.txt"  # what setup installs: PyYAML, and the above
# Run by the venv's python: the version of each import the CLI needs there.
_PROBE = """import importlib, json
def version(name):
    try:
        return importlib.import_module(name).__version__
    except ImportError:
        return None
print(json.dumps({name: version(name) for name in ("textual", "yaml")}))
"""


def textual_version() -> str | None:
    """The installed textual's version, or None if it cannot be imported."""
    try:
        return importlib.import_module("textual").__version__
    except ImportError:
        return None


def pinned_version() -> str:
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        if line.startswith("textual=="):
            return line.split("==", 1)[1].strip()
    raise ValueError(f"{REQUIREMENTS} pins no textual version")


def venv_dir() -> Path:
    return machine.home() / "venv"


def legacy_venv_dir() -> Path:
    """The venv `company tui` told people to make before setup made one: still
    used when it is ready, never removed."""
    return machine.home() / "tui-venv"


def _venv_python(venv: Path) -> Path:
    return venv / "bin" / "python"  # unresolved: the symlink is what makes it the venv


def venv_report(venv: Path | None = None) -> dict:
    """{path, textual, yaml, ready} for the venv. Ready means the pinned textual,
    plus PyYAML, because the whole CLI then runs under that python."""
    venv = venv or venv_dir()
    found = {"textual": None, "yaml": None}
    if _venv_python(venv).exists():
        try:
            # -P: the current directory is a repo, and its yaml.py or textual/
            # must not be imported.
            probe = subprocess.run([str(_venv_python(venv)), "-P", "-c", _PROBE], check=True,
                                   capture_output=True, text=True, timeout=30)
            found = json.loads(probe.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass  # a broken venv reports as an empty one
    ready = found["textual"] == pinned_version() and found["yaml"] is not None
    return {"path": str(venv), **found, "ready": ready}


def find_venv() -> dict:
    """The report of the first ready venv, the private one before the older
    tui-venv; else the private one's, the one to make."""
    reports = [venv_report(venv_dir())]
    if not reports[0]["ready"] and legacy_venv_dir().exists():
        reports.append(venv_report(legacy_venv_dir()))
    return next((r for r in reports if r["ready"]), reports[0])


def setup_commands() -> str:
    return "\n".join(map(shlex.join, (
        [sys.executable, "-m", "venv", str(venv_dir())],
        [str(_venv_python(venv_dir())), "-m", "pip", "install", "-r",
         str(COMPANY_REQUIREMENTS)])))


def _reexec(args, venv: dict):
    """Replace this process with the same `company tui` under the venv's python."""
    python = _venv_python(Path(venv["path"]))
    argv = [str(python), str(CLI),
            *(["--root", args.root] if args.root else []),
            "tui", "--refresh-s", str(args.refresh_s),
            *(["--check"] if args.check else [])]
    os.execv(argv[0], argv)


def _screen_keys() -> list[str]:
    try:
        return [s["key"] for s in screens.discover()]
    except ModuleNotFoundError as exc:
        if (exc.name or "").split(".")[0] != "textual":
            raise
        return []  # screens need textual: --check already reports it as null


def _stop(message: str):
    print(message)
    raise SystemExit(2)


def cmd_tui(args):
    version = textual_version()
    venv = find_venv() if version is None or args.check else None
    # The prefix test stops a loop if textual fails to import inside the venv.
    if (version is None and venv["ready"]
            and Path(sys.prefix).resolve() != Path(venv["path"]).resolve()):
        _reexec(args, venv)
    if args.check:
        emit({"textual": version, "screens": _screen_keys(), "venv": venv})
    if version is None:
        _stop(setup_commands())
    try:
        app = importlib.import_module("tui.app")
    except ImportError as exc:
        if exc.name != "tui.app":  # the app is there but broken: say why
            print(f"error: {exc}", file=sys.stderr)
        _stop("TUI app not built yet")
    if args.root:  # the backend's child processes must see the same .company/
        os.environ["COMPANY_ROOT"] = str(Path(args.root).resolve())
    app.main(CompanyCLI(Path.cwd()), args.refresh_s)


def install_line() -> str:
    """The one command that makes the private venv Textual runs from, as pyvenv
    (setup's own code) would run it."""
    state = pyvenv.status()
    if state["state"] == "foreign":
        return f"{state['path']} exists and is not a venv: move it aside, then run install.sh"
    return " && ".join(map(shlex.join, pyvenv.commands(state["state"])))


def bare() -> str | None:
    """What a bare `company` does. On a terminal with Textual to run it opens
    the app, and does not return. Otherwise None, and the caller prints the usage
    exactly as before, so a pipe or a worker sees no change; on a terminal with
    no Textual the answer is the line to add to it."""
    if not (sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    if textual_version() is None and not find_venv()["ready"]:
        return f"the app needs Textual: {install_line()}"
    cmd_tui(argparse.Namespace(root=None, refresh_s=5, check=False))
    raise SystemExit(0)


def register(subparsers):
    p = subparsers.add_parser("tui", help="the terminal app (bare `company` opens it): "
                                          "o sets the repo up, p starts the PM, "
                                          "P picks a recent project")
    p.add_argument("--refresh-s", type=float, default=5, help="seconds between refreshes")
    p.add_argument("--check", action="store_true",
                   help="print the textual version, the screens and the venv, then exit")
    p.set_defaults(fn=cmd_tui)
