"""`company tui` — the terminal app over this CLI (tui/). textual is the one
dependency it needs, so it is looked for here and never installed for you."""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

from cliutil import emit
from tui import screens
from tui.backend import CompanyCLI

REQUIREMENTS = Path(__file__).resolve().parents[1] / "tui" / "requirements.txt"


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
    if args.check:
        emit({"textual": version, "screens": _screen_keys()})
    if version is None:
        _stop(f"{sys.executable} -m pip install --user textual=={pinned_version()}")
    try:
        app = importlib.import_module("tui.app")
    except ImportError as exc:
        if exc.name != "tui.app":  # the app is there but broken: say why
            print(f"error: {exc}", file=sys.stderr)
        _stop("TUI app not built yet")
    if args.root:  # the backend's child processes must see the same .company/
        os.environ["COMPANY_ROOT"] = str(Path(args.root).resolve())
    app.main(CompanyCLI(Path.cwd()), args.refresh_s)


def register(subparsers):
    p = subparsers.add_parser("tui", help="interactive terminal app over these verbs")
    p.add_argument("--refresh-s", type=float, default=5, help="seconds between refreshes")
    p.add_argument("--check", action="store_true",
                   help="print the textual version and the screens, then exit")
    p.set_defaults(fn=cmd_tui)
