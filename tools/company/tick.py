"""The `company tick` driver (R5 first increment, A-9): the housekeeping that
only happens if someone remembers, run from one place — typically a launchd
job — across every onboarded repo on the machine.

Per repo: back up the event log (backup.run), sweep worktrees under the
`tick` trigger (worktrees.cleanup's own safety rules decide what goes), and
REPORT — never act on — routines that are due, launches that never started
and whether cfo-advisor is due. A tick never launches a worker and never
spends money: a due routine is a task for the PM to decide on, not for a
timer to fire.

One repo failing (a torn log, a vanished checkout) is reported and the rest
still run; one malformed event (no `ts`, say) is skipped and counted in that
repo's result, never fatal to the repo. Each repo that completed gets one TICK_RAN, with its counts, in
its own log; `dry_run` changes nothing anywhere, backup included.
"""

from __future__ import annotations

import datetime as dt
import os
import statistics
from pathlib import Path

import backup
import metrics
import routines
import worktrees
from costs import dedupe_worker_exits
from eventlog import EventLog, make_event

ACTOR = "company-tick"
DEFAULT_SCAN = "~/dev"
MAX_DEPTH = 3
NEVER_STARTED_AFTER_S = 15 * 60
# D-11: the cost of a merge over the last week against the month before it.
CFO_RECENT_DAYS = 7
CFO_BASELINE_DAYS = 30
CFO_RATIO = 2.0
# Never worth descending into when looking for repos.
_SKIP_DIRS = {".git", ".company", "node_modules"}


def repos_file() -> Path:
    return Path.home() / ".company" / "repos.txt"


def _onboarded(repo: Path) -> bool:
    return (repo / ".company" / "events" / "events.jsonl").is_file()


def _in_worktrees(path: Path) -> bool:
    parts = path.parts
    return any(a == ".company" and b == "worktrees" for a, b in zip(parts, parts[1:]))


def discover(scan_roots=None) -> list[Path]:
    """Onboarded repos (those with .company/events/events.jsonl) at most
    MAX_DEPTH levels below each scan root, plus every path listed in
    ~/.company/repos.txt. A worker's checkout under .company/worktrees holds
    a copy of the tree, never a repo of its own, so those are skipped."""
    found: dict[Path, None] = {}
    for root in scan_roots or [DEFAULT_SCAN]:
        base = Path(root).expanduser()
        if not base.is_dir():
            continue
        base = base.resolve()
        for dirpath, dirnames, _ in os.walk(base):
            here = Path(dirpath)
            depth = len(here.relative_to(base).parts)
            if _onboarded(here) and not _in_worktrees(here):
                found.setdefault(here)
            dirnames[:] = [] if depth >= MAX_DEPTH else sorted(
                d for d in dirnames if d not in _SKIP_DIRS)
    listed = repos_file()
    if listed.is_file():
        for line in listed.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and _onboarded(Path(line).expanduser()):
                found.setdefault(Path(line).expanduser().resolve())
    return list(found)


def _ts(raw: str) -> float:
    return dt.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()


def _usable(e) -> bool:
    """An event the report folds can rely on: an object with a string `event`
    and a `ts` that parses. Valid JSON of any other shape is skipped, not fatal."""
    try:
        _ts(e["ts"])
        return isinstance(e["event"], str)
    except (TypeError, KeyError, ValueError, AttributeError):
        return False


def never_started(company_root: Path, events: list[dict], now: dt.datetime) -> list[dict]:
    """Detached launches (state/workers/<actor>/detached.json) older than 15
    minutes with no WORKER_STARTED by that actor since: the supervisor was
    spawned and the worker never came up."""
    started: dict[str, list[float]] = {}
    for e in events:
        if e.get("event") == "WORKER_STARTED":
            started.setdefault(e.get("actor"), []).append(_ts(e["ts"]))
    out = []
    for f in sorted((company_root / "state" / "workers").glob("*/detached.json")):
        launched = f.stat().st_mtime
        actor = f.parent.name
        if now.timestamp() - launched > NEVER_STARTED_AFTER_S \
                and not any(t >= launched for t in started.get(actor, [])):
            out.append({"actor": actor, "launched": dt.datetime.fromtimestamp(
                launched, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    return out


def cfo_advisor_due(events: list[dict], now: dt.datetime) -> bool:
    """D-11: cost per merge over the last 7 days is at least 2x the median
    cost per merge across the 30 days before that. Needs merges in both
    windows — with no baseline there is nothing to be twice as large as."""
    events = dedupe_worker_exits(events)
    cost: dict[str, float] = {}
    for e in events:
        if e["event"] == "WORKER_EXITED" and e.get("task"):
            c = (e.get("data") or {}).get("cost_usd_estimate") or 0
            cost[e["task"]] = cost.get(e["task"], 0) + c
    t = now.timestamp()
    recent_from = t - CFO_RECENT_DAYS * 86400
    base_from = recent_from - CFO_BASELINE_DAYS * 86400
    recent, base = [], []
    for row in metrics.compute(events, now=t)["tasks"]:
        merged = _ts(row["merged"])
        if recent_from <= merged <= t:
            recent.append(cost.get(row["task"], 0))
        elif base_from <= merged < recent_from:
            base.append(cost.get(row["task"], 0))
    if not recent or not base:
        return False
    median = statistics.median(base)
    return median > 0 and statistics.fmean(recent) >= CFO_RATIO * median


def _tick_repo(repo: Path, now: dt.datetime, dry_run: bool, backup_dest) -> dict:
    company_root = repo / ".company"
    log = EventLog(company_root)
    read = log.read()
    events = [e for e in read if _usable(e)]
    report: dict = {"repo": str(repo), "ok": True, "dry_run": dry_run,
                    "skipped_events": len(read) - len(events)}

    if dry_run:
        report["backup"] = {"written": False, "skipped": "dry run"}
    else:
        b = backup.run(company_root, backup_dest and
                       Path(backup_dest) / backup.default_dir(company_root).name)
        report["backup"] = {"written": b["written"], "backup": b["backup"],
                            "intact": b["intact"]}
    c = worktrees.cleanup(repo, company_root, dry_run=dry_run, trigger="tick", actor=ACTOR)
    report["cleanup"] = {"removed": len(c["removed"]), "blocked": len(c["blocked"]),
                         "kept": len(c["kept"]), "bytes_reclaimed": c["bytes_reclaimed"]}
    report["routines_due"] = routines.due(routines.fold(events), now)
    report["never_started"] = never_started(company_root, events, now)
    report["cfo_advisor_due"] = cfo_advisor_due(events, now)

    if not dry_run:
        counts = {"backup_written": int(report["backup"]["written"]),
                  "worktrees_removed": report["cleanup"]["removed"],
                  "worktrees_blocked": report["cleanup"]["blocked"],
                  "routines_due": len(report["routines_due"]),
                  "never_started": len(report["never_started"]),
                  "cfo_advisor_due": report["cfo_advisor_due"]}
        log.append(make_event(event="TICK_RAN", actor=ACTOR, project="_org",
                              data={"repo": str(repo), **counts}))
    return report


def run(repos, *, now: dt.datetime | None = None, dry_run: bool = False,
        backup_dest=None) -> dict:
    """Tick every repo in `repos`. `backup_dest` (default ~/.company-backups)
    is a parent folder: each repo keeps its own subfolder, so repos never
    dedupe against one another's backups."""
    now = now or dt.datetime.now(dt.timezone.utc)
    out = []
    for repo in repos:
        try:
            out.append(_tick_repo(Path(repo), now, dry_run, backup_dest))
        except Exception as exc:  # one broken repo must not stop the rest
            out.append({"repo": str(repo), "ok": False,
                        "error": f"{type(exc).__name__}: {exc}"})
    return {"dry_run": dry_run, "repos": out,
            "failed": sum(1 for r in out if not r["ok"])}
