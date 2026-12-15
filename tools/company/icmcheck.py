"""Company OS's context-map standard (ICM, see the icm-architect skill): every
onboarded repo has a root AGENTS.md that routes a cold session to what it needs,
and every path a catalog names (AGENTS.md, any CONTEXT.md) exists.

Big repos lose agents without one: they read stale plans as current and search
blind. `company doctor` reports this; it never blocks work (a missing map is not
a broken build), and it spends no tokens: writing the map is the skill's job."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

CATALOG = "AGENTS.md"
MIN_ROUTES = 3  # an AGENTS.md naming fewer paths routes nowhere (e.g. a tool's boilerplate)
FIX = ("run the icm-architect skill in this repo in propose-only mode (in Claude Code: "
       "`/icm-architect map this repo, propose only`), review its PROPOSAL.md, then "
       "apply the catalogs on a branch")

# A path a catalog names: a markdown link target, or a backticked token that
# looks like a path (has a slash or a file extension, no spaces, no
# placeholders or globs).
_LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")
_TICK = re.compile(r"`([^`\s]+)`")
_NOT_A_PATH = re.compile(r"[<>*{}$:|=@]|^-|^\.{3}")
_EXT = re.compile(r"\.[A-Za-z0-9]{1,6}/?$")


def _paths(text: str) -> set[str]:
    found = set(_LINK.findall(text))
    for token in _TICK.findall(text):
        if _NOT_A_PATH.search(token) or token.startswith(("http", "~")):
            continue
        if "/" in token or _EXT.search(token):
            found.add(token)
    return {p for p in found if not p.startswith(("http:", "https:", "mailto:", "/"))}


def catalogs(repo: Path) -> list[Path]:
    """AGENTS.md at the root plus every CONTEXT.md git tracks."""
    out = subprocess.run(["git", "-C", str(repo), "ls-files", "--", ":(glob)**/CONTEXT.md",
                          "CONTEXT.md"], capture_output=True, text=True)
    found = [repo / line for line in out.stdout.splitlines() if line]
    root = repo / CATALOG
    return ([root] if root.is_file() else []) + found


def broken(repo: Path) -> list[str]:
    """'catalog: path' for every named path that does not exist. A path is
    tried against the catalog's own folder, then the repo root."""
    bad = []
    for cat in catalogs(repo):
        for p in sorted(_paths(cat.read_text(encoding="utf-8", errors="replace"))):
            p = p.rstrip("/")
            if not ((cat.parent / p).exists() or (repo / p).exists()):
                bad.append(f"{cat.relative_to(repo)}: {p}")
    return bad


def check(repo: Path) -> tuple[bool, str]:
    """(ok, detail) for doctor."""
    if not (repo / CATALOG).is_file():
        return False, f"no {CATALOG} context map: {FIX}"
    routes = len(_paths((repo / CATALOG).read_text(encoding="utf-8", errors="replace")))
    if routes < MIN_ROUTES:
        return False, (f"{CATALOG} names {routes} path(s): it does not route a session "
                       f"anywhere yet, so it is not a context map: {FIX}")
    bad = broken(repo)
    if bad:
        shown = "; ".join(bad[:5]) + (f" (+{len(bad) - 5} more)" if len(bad) > 5 else "")
        return False, (f"{len(bad)} path(s) named in a catalog do not exist ({shown}): "
                       f"the map is stale; fix the catalog, or re-run icm-architect")
    n = len(catalogs(repo))
    return True, f"{CATALOG} + {n - 1} CONTEXT.md, every named path exists"
