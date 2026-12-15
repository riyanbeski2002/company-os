"""`company portfolio` — every repo in the machine registry (tui/recent.py) as
one RepoSummary row, for the Command Center views. Read-only: it reads each
repo's event log and writes nothing, in any repo. Shapes are in portfolio.py."""

from __future__ import annotations

import re

from cliutil import emit
import portfolio
from tui import recent

# Control and bidirectional-override characters (as tui/screens/status.py; that
# module needs textual, which the plain CLI must not).
_UNSAFE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def clean(value) -> str:
    """A repo name and error come from the registry and a repo's files: show
    control characters as visible escapes, so none reaches the terminal."""
    return _UNSAFE.sub(lambda m: repr(m.group())[1:-1], str(value))


def cmd_portfolio(args):
    rows = portfolio.portfolio(recent.Recents().entries())
    if args.json:
        emit(rows)
    for row in rows:
        counts = " ".join(f"{k}={v}" for k, v in sorted(row["counts_by_state"].items()))
        print(f"{clean(row['name']):24} {clean(row['error']) if row['error'] else counts or 'no tasks'}"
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
