"""`company portfolio` — every repo in the machine registry (tui/recent.py) as
one RepoSummary row, for the Command Center views. Read-only: it reads each
repo's event log and writes nothing, in any repo. Shapes are in portfolio.py."""

from __future__ import annotations

from cliutil import emit
import portfolio
from tui import recent


def cmd_portfolio(args):
    rows = portfolio.portfolio(recent.Recents().entries())
    if args.json:
        emit(rows)
    for row in rows:
        counts = " ".join(f"{k}={v}" for k, v in sorted(row["counts_by_state"].items()))
        print(f"{row['name']:24} {row['error'] or counts or 'no tasks'}"
              f"  esc {row['blocking_escalations']}/{row['open_escalations']}"
              f"  workers {row['running_workers']}"
              f"  today ${row['settled_spend_today']:.2f} settled"
              f"  last {row['last_activity'] or '-'}")
    raise SystemExit(0)


def register(subparsers):
    p = subparsers.add_parser(
        "portfolio", help="every repo in the machine registry: state, escalations, workers, spend")
    p.add_argument("--json", action="store_true", help="a list of RepoSummary, one per repo")
    p.set_defaults(fn=cmd_portfolio)
