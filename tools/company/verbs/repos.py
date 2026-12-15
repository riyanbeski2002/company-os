"""`company repos [list|add PATH|hide PATH|roots]` — the machine registry of
repos (tui/recent.py): the recents plus the onboarded repos discovered under
the configured roots. Writes only the machine's recent.json, never a repo."""

from __future__ import annotations

from pathlib import Path

from cliutil import die, emit
from tui import recent


def cmd_repos(args):
    action = args.action or "list"
    recents = recent.Recents()
    if action == "roots":
        roots = [str(r) for r in recent.default_roots()]
        if args.json:
            emit(roots)
        print("\n".join(map(recent.clean, roots)) if roots else "no roots: set repo_roots in machine.yaml")
    elif action == "list":
        entries = recents.entries()
        if args.json:
            emit(entries)
        for e in entries:
            state = ("missing" if e["missing"] else "onboarded" if e["onboarded"]
                     else "not onboarded")
            print(f"{recent.clean(e['name']):24} {state:14} {recent.clean(e['path'])}")
        if recents.problem:
            print(f"warning: {recent.clean(recents.problem)}")
    else:
        if not args.path:
            die(f"repos {action} needs a PATH")
        path = Path(args.path).expanduser()
        if action == "add":
            if not path.is_dir():
                die(f"{path} is not a folder")
            recents.add(path)
        else:
            recents.remove(str(path))
        print(f"{'added' if action == 'add' else 'hidden'}: {recent.clean(path.resolve())}")
    raise SystemExit(0)


def register(subparsers):
    p = subparsers.add_parser(
        "repos", help="the machine's repo list: list, add PATH, hide PATH, roots")
    p.add_argument("action", nargs="?", choices=("list", "add", "hide", "roots"),
                   help="default: list")
    p.add_argument("path", nargs="?", help="the repo folder, for add and hide")
    p.add_argument("--json", action="store_true", help="list and roots as JSON")
    p.set_defaults(fn=cmd_repos)
