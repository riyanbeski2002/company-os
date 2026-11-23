"""`company authority settings`: print the permissions block for
~/.claude/settings.json. Writes no file; the human pastes it."""

from __future__ import annotations

import authority
import cliutil


def cmd_settings(args):
    table = authority.load(cliutil.company_root(args))
    cliutil.emit({"permissions": authority.claude_permissions(table, args.audience)})


def register(subparsers):
    p = subparsers.add_parser("authority", help="the authority table (D-9)")
    sub = p.add_subparsers(dest="authority_cmd", required=True)
    s = sub.add_parser("settings", help="print the permissions block to paste into "
                                        "~/.claude/settings.json (writes nothing)")
    s.add_argument("--audience", choices=authority.AUDIENCES, default="pm")
    s.set_defaults(fn=cmd_settings)
