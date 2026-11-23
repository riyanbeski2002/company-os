"""`company fact add|get|list`: scoped facts with a source and a verify date
(knowledge.py holds the storage and the D-10 precedence)."""

from __future__ import annotations

import os

import knowledge
from cliutil import _sole_project, company_root, die, emit, load_project, refuse_inside_worker
from eventlog import EventLog


def cmd_fact_add(args):
    refuse_inside_worker("add", group="fact",
                         why="facts are recorded by Riyan or the PM, never by "
                             "the work that would rely on them")
    root = company_root(args)
    project = load_project(root, args.project) if args.scope == "project" else None
    actor = args.actor or os.environ.get("COMPANY_ACTOR") or "company-pm"
    try:
        fact = knowledge.record(
            root, scope=args.scope, key=args.key, value=args.value, source=args.source,
            recorded_by=actor, project=project, verified=args.verified,
            overrides_global=args.overrides_global)
    except ValueError as exc:
        die(str(exc), 2)
    emit({"ok": True, **fact})


def _resolved(args):
    root = company_root(args)
    # No project in scope still resolves machine and global facts.
    project = args.project or os.environ.get("COMPANY_PROJECT") or _sole_project(root)
    return knowledge.resolve(EventLog(root).read(), project, args.stale_days)


def cmd_fact_get(args):
    resolved = _resolved(args)
    fact = next((f for f in resolved["facts"] if f["key"] == args.key), None)
    if fact is None:
        die(f"no fact recorded for {args.key!r}", 1)
    emit({"ok": True, "fact": fact,
          "contradictions": [c for c in resolved["contradictions"] if c["key"] == args.key]})


def cmd_fact_list(args):
    resolved = _resolved(args)
    if args.json:
        emit({"ok": True, **resolved})
    for f in resolved["facts"]:
        flag = " [stale]" if f["stale"] else ""
        print(f"{f['key']} = {f['value']}  ({f['scope']}, verified {f.get('verified')}, "
              f"source {f.get('source')}){flag}")
    for c in resolved["contradictions"]:
        print(f"CONTRADICTION {c['key']}: kept {c['kept']['scope']} "
              f"{c['kept']['value']!r} ({c['sources'][0]}); ignored project "
              f"{c['ignored']['value']!r} ({c['sources'][1]}) — {c['reason']}")


def register(subparsers):
    fact = subparsers.add_parser(
        "fact", help="scoped facts (project/machine/global) with source and verify date")
    sub = fact.add_subparsers(dest="fact_cmd", required=True)

    add = sub.add_parser("add", help="record a fact")
    add.add_argument("--scope", required=True, choices=knowledge.SCOPES)
    add.add_argument("--key", required=True, help="dotted slug, e.g. deploy.region")
    add.add_argument("--value", required=True)
    add.add_argument("--source", required=True,
                     help="path, URL, event seq or command the fact can be re-checked against")
    add.add_argument("--verified", help="YYYY-MM-DD the fact was last checked (default: today)")
    add.add_argument("--overrides-global", action="store_true",
                     help="project facts only: take precedence over a machine/global fact "
                          "verified no later than this one (D-10)")
    add.add_argument("--project")
    add.add_argument("--actor", help="defaults to $COMPANY_ACTOR or company-pm")
    add.set_defaults(fn=cmd_fact_add)

    get = sub.add_parser("get", help="the winning value for a key, with any contradiction")
    get.add_argument("key")
    get.add_argument("--project")
    get.add_argument("--stale-days", type=int, default=knowledge.DEFAULT_STALE_DAYS)
    get.set_defaults(fn=cmd_fact_get)

    ls = sub.add_parser("list", help="every resolved fact, stale ones flagged, plus contradictions")
    ls.add_argument("--project")
    ls.add_argument("--stale-days", type=int, default=knowledge.DEFAULT_STALE_DAYS)
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(fn=cmd_fact_list)
