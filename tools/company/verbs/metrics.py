"""`company metrics` — lead time, idle split, launches, escalations and cost
per merge. Read-only: it only reads the event log. Aggregation is metrics.py."""

from __future__ import annotations

import os

from cliutil import company_root, die, emit
from eventlog import EventLog
import metrics


def _table(report: dict) -> str:
    keys = [k for k in report["total"] if k != "merges"]
    out = [f"{'':28}{'total':>12}{'last_30_days':>14}"]
    out.append(f"{'merges':28}{report['total']['merges']:>12}"
               f"{report['last_30_days']['merges']:>14}")
    for k in keys:
        out.append(f"{k:28}{report['total'].get(k, '-'):>12}"
                   f"{report['last_30_days'].get(k, '-'):>14}")
    return "\n".join(out) + "\n"


def cmd_metrics(args):
    root = company_root(args)
    project = args.project or os.environ.get("COMPANY_PROJECT")
    try:
        report = metrics.compute(EventLog(root).read(), project, args.since)
    except ValueError:
        die(f"--since must be YYYY-MM-DD, got {args.since!r}")
    if args.json:
        emit(report)
    print(_table(report), end="")


def register(subparsers):
    p = subparsers.add_parser(
        "metrics", help="lead time, idle split, launches, escalations, cost per merge")
    p.add_argument("--project")
    p.add_argument("--since", metavar="YYYY-MM-DD",
                   help="only merges on or after this day (UTC)")
    p.add_argument("--json", action="store_true", help="full report incl. per-task rows")
    p.set_defaults(fn=cmd_metrics)
