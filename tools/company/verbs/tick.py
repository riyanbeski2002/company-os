"""`company tick` — the housekeeping driver (tick.py) across every onboarded
repo, and `--install-launchd`, which only WRITES the launchd plist: loading it
(`launchctl bootstrap`) is the operator's call, printed here and never run."""

from __future__ import annotations

import plistlib
import sys
from pathlib import Path

from cliutil import emit
import tick

LABEL = "com.company-os.tick"
BIN = Path(__file__).resolve().parents[3] / "bin" / "company"


def install_launchd(interval_s: int, agents_dir: Path | None) -> Path:
    agents_dir = Path(agents_dir) if agents_dir else Path.home() / "Library" / "LaunchAgents"
    logs = Path.home() / ".company" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    agents_dir.mkdir(parents=True, exist_ok=True)
    plist = agents_dir / f"{LABEL}.plist"
    plist.write_bytes(plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [str(BIN), "tick"],
        "StartInterval": interval_s,
        "RunAtLoad": False,
        "StandardOutPath": str(logs / "tick.out.log"),
        "StandardErrorPath": str(logs / "tick.err.log"),
    }))
    return plist


def _line(r: dict) -> str:
    if not r["ok"]:
        return f"{r['repo']}: FAILED {r['error']}"
    flags = [f"{len(r['routines_due'])} routine(s) due" if r["routines_due"] else "",
             f"{len(r['never_started'])} never started" if r["never_started"] else "",
             "cfo-advisor due" if r["cfo_advisor_due"] else ""]
    c = r["cleanup"]
    return (f"{r['repo']}: backup {'written' if r['backup']['written'] else 'unchanged'}, "
            f"worktrees removed {c['removed']} blocked {c['blocked']}"
            + "".join(f", {f}" for f in flags if f))


def cmd_tick(args):
    if args.install_launchd:
        plist = install_launchd(args.interval_s, args.launch_agents_dir)
        print(f"wrote {plist}\nload it with:\n"
              f"  launchctl bootstrap gui/$(id -u) {plist}")
        return
    result = tick.run(tick.discover(args.scan), dry_run=args.dry_run)
    if args.json:
        emit(result, 1 if result["failed"] else 0)
    for r in result["repos"]:
        print(_line(r))
    if not result["repos"]:
        print("no onboarded repos found")
    if result["failed"]:
        sys.exit(1)


def register(subparsers):
    p = subparsers.add_parser(
        "tick", help="back up, sweep worktrees and report what is due, across all repos")
    p.add_argument("--scan", action="append", metavar="DIR",
                   help=f"directory to scan for onboarded repos (repeatable; default {tick.DEFAULT_SCAN})")
    p.add_argument("--dry-run", action="store_true", help="change nothing, backup included")
    p.add_argument("--json", action="store_true")
    p.add_argument("--install-launchd", action="store_true",
                   help="write the launchd plist and print the launchctl line (never runs it)")
    p.add_argument("--interval-s", type=int, default=86400,
                   help="seconds between ticks (with --install-launchd)")
    p.add_argument("--launch-agents-dir", type=Path, metavar="DIR",
                   help="where to write the plist (default ~/Library/LaunchAgents)")
    p.set_defaults(fn=cmd_tick)
