"""`company tick` — the housekeeping driver (tick.py) across every onboarded
repo, and the scheduler writers: `--install-launchd` and `--install-systemd`
only WRITE their unit files, `--print-cron` only prints a line. Activating
any of them is the operator's call, printed here and never run."""

from __future__ import annotations

import sys
from pathlib import Path

from cliutil import die, emit
import services
import tick

LABEL = "com.company-os.tick"
UNIT = "company-os-tick"
BIN = Path(__file__).resolve().parents[3] / "bin" / "company"


def install_launchd(interval_s: int, agents_dir: Path | None,
                    dry_run: bool = False) -> tuple[Path, bytes]:
    """Write the plist (nothing at all under `dry_run`); returns its path and content."""
    agents_dir = Path(agents_dir) if agents_dir else Path.home() / "Library" / "LaunchAgents"
    logs = Path.home() / ".company" / "logs"
    plist = agents_dir / f"{LABEL}.plist"
    content = services.launchd_plist(
        LABEL, [str(BIN), "tick"], start_interval_s=interval_s,
        stdout_path=logs / "tick.out.log", stderr_path=logs / "tick.err.log")
    if not dry_run:
        logs.mkdir(parents=True, exist_ok=True)
        agents_dir.mkdir(parents=True, exist_ok=True)
        plist.write_bytes(content)
    return plist, content


def install_systemd(interval_s: int, units_dir: Path | None,
                    dry_run: bool = False) -> tuple[Path, Path, dict]:
    if services.is_wsl2() and not services.has_systemd():
        die("this WSL2 has no systemd running, so a user unit would never fire; "
            "schedule the tick with cron instead: `company tick --print-cron`")
    units_dir = Path(units_dir) if units_dir else Path.home() / ".config" / "systemd" / "user"
    units = services.systemd_user_unit(UNIT, [str(BIN), "tick"], timer_interval_s=interval_s)
    service, timer = units_dir / f"{UNIT}.service", units_dir / f"{UNIT}.timer"
    if not dry_run:
        units_dir.mkdir(parents=True, exist_ok=True)
        service.write_text(units["service"], encoding="utf-8")
        timer.write_text(units["timer"], encoding="utf-8")
    return service, timer, units


def cron_schedule(interval_s: int) -> tuple[str, str]:
    """(minute, hour) fields for the closest cron cadence to `interval_s`."""
    if interval_s < 3600:
        return f"*/{max(1, min(59, interval_s // 60))}", "*"
    hours = round(interval_s / 3600)
    if hours >= 24:
        return "0", "3"  # daily, off the hour's rush
    return "0", "*" if hours == 1 else f"*/{hours}"


def _line(r: dict) -> str:
    if not r["ok"]:
        return f"{r['repo']}: FAILED {r['error']}"
    flags = [f"{len(r['routines_due'])} routine(s) due" if r["routines_due"] else "",
             f"{len(r['never_started'])} never started" if r["never_started"] else "",
             "cfo-advisor due" if r["cfo_advisor_due"] else ""]
    c = r["cleanup"]
    if r.get("skipped_events"):
        flags.append(f"{r['skipped_events']} malformed event(s) skipped")
    return (f"{r['repo']}: backup {'written' if r['backup']['written'] else 'unchanged'}, "
            f"worktrees removed {c['removed']} blocked {c['blocked']}"
            + "".join(f", {f}" for f in flags if f))


def cmd_tick(args):
    if sum(map(bool, (args.install_launchd, args.install_systemd, args.print_cron))) > 1:
        die("choose one of --install-launchd, --install-systemd, --print-cron", 2)
    if args.install_systemd:
        service, timer, units = install_systemd(args.interval_s, args.units_dir, args.dry_run)
        verb = "would write" if args.dry_run else "wrote"
        shown = (lambda text: f"{text}\n") if args.dry_run else (lambda text: "")
        print(f"{verb} {service}\n{shown(units['service'])}{verb} {timer}\n{shown(units['timer'])}"
              f"activate it with:\n  {services.activation_command('systemd', timer.name)}")
        return
    if args.print_cron:
        minute, hour = cron_schedule(args.interval_s)
        log = Path.home() / ".company" / "logs" / "tick.out.log"
        line = services.cron_line(minute, [str(BIN), "tick"], log, hour)
        print(f"{line}\ninstall it (after `mkdir -p {log.parent}`) with:\n"
              f"  {services.activation_command('cron', line)}")
        return
    if args.install_launchd:
        plist, content = install_launchd(args.interval_s, args.launch_agents_dir, args.dry_run)
        verb = "would write" if args.dry_run else "wrote"
        shown = f"{content.decode('utf-8')}\n" if args.dry_run else ""
        print(f"{verb} {plist}\n{shown}load it with:\n"
              f"  {services.activation_command('launchd', plist)}")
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
    p.add_argument("--dry-run", action="store_true", help="change nothing, backup included; with --install-launchd/-systemd, "
                        "print the file(s) that would be written and write none")
    p.add_argument("--json", action="store_true")
    p.add_argument("--install-launchd", action="store_true",
                   help="write the launchd plist and print the launchctl line (never runs it)")
    p.add_argument("--install-systemd", action="store_true",
                   help="write the systemd user service + timer and print the systemctl line "
                        "(never runs it)")
    p.add_argument("--print-cron", action="store_true",
                   help="print a crontab line (WSL2 without systemd, or any cron host)")
    p.add_argument("--interval-s", type=int, default=86400,
                   help="seconds between ticks (with --install-launchd/-systemd/--print-cron)")
    p.add_argument("--units-dir", type=Path, metavar="DIR",
                   help="where to write the systemd units (default ~/.config/systemd/user)")
    p.add_argument("--launch-agents-dir", type=Path, metavar="DIR",
                   help="where to write the plist (default ~/Library/LaunchAgents)")
    p.set_defaults(fn=cmd_tick)
