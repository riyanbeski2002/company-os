"""The machine-level repo registry: the recents in <home>/recent.json (at most
MAX, most recent first, written 0600) plus the onboarded repos discovered under
the configured roots. Stdlib and machine only, no textual.

The file is a list of paths and a list of hidden ones. Nothing here trusts a
path: it is used after resolving it and checking it is a directory, and a recent
whose folder has gone is kept (shown as missing) until the user removes it.

Discovery looks at the direct children of each root (machine.yaml `repo_roots`,
a list; default ~/dev) for a .company/events/ folder: one directory listing per
root, never deeper, never a symlink out of the root, no event log read. The cap
is on recents only. A repo the user removed is hidden, and discovery skips it
until it is added again.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import machine

MAX = 30
DEFAULT_ROOT = "~/dev"


# Control (newline and tab too: one entry is one line) and bidirectional-override
# characters; status.clean, which imports textual and so cannot serve the CLI,
# leaves newline and tab for line() to collapse.
_UNSAFE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def clean(value) -> str:
    """A repo's name or path is whatever its folder is called: show control
    characters as visible escapes so none reaches or rearranges the terminal."""
    return _UNSAFE.sub(lambda m: repr(m.group())[1:-1], str(value))


def repo_root(start) -> Path | None:
    """The directory at or above `start` that holds an initialised .company/,
    else None. (From a linked worktree the CLI uses the main checkout's, which
    this does not look for.)"""
    here = Path(start).resolve()
    return next((d for d in (here, *here.parents)
                 if (d / ".company" / "events").is_dir()), None)


def describe(path: str) -> dict:
    """{path, name, onboarded, missing} for one entry. Missing means the folder
    is gone or no longer holds a .company/."""
    folder = Path(path)
    return {"path": path, "name": folder.name or path,
            "onboarded": (folder / ".company" / "events").is_dir(),
            "missing": not (folder / ".company").is_dir()}


def default_roots() -> list[Path]:
    """machine.yaml `repo_roots` (a list of folders, ~ expanded), else ~/dev. A
    relocated machine home (COMPANY_HOME) is an isolated machine: with no
    `repo_roots` it discovers nothing rather than reach into the real ~/dev."""
    try:
        roots = machine.load().get("repo_roots")
    except machine.MachineError:
        roots = None  # an unreadable machine.yaml is reported elsewhere; use the default
    if not (isinstance(roots, list) and all(isinstance(r, str) and r for r in roots)):
        roots = [] if os.environ.get("COMPANY_HOME") else [DEFAULT_ROOT]
    return [Path(r).expanduser() for r in roots]


def discover(roots) -> list[str]:
    """Resolved paths of the onboarded repos directly under each root, by name
    within a root. A symlink child is skipped, and so is a repo whose
    .company/events resolves outside the root. A root that cannot be listed
    yields nothing."""
    found = []
    for root in roots:
        try:
            base = Path(root).resolve()
            with os.scandir(base) as it:
                children = sorted((e for e in it if e.is_dir(follow_symlinks=False)),
                                  key=lambda e: e.name.casefold())
        except OSError:
            continue
        for child in children:
            events = os.path.join(child.path, ".company", "events")
            if os.path.isdir(events) and Path(os.path.realpath(events)).is_relative_to(base):
                found.append(str(base / child.name))
    return found


def _resolved(path) -> str:
    return str(Path(path).resolve())


def _same(a: str, b: str) -> bool:
    """The same folder: equal strings, or (when both exist) the same inode, so a
    case-insensitive filesystem's ~/Dev/App and ~/dev/app match."""
    if a == b:
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _has(paths, path: str) -> bool:
    return any(_same(p, path) for p in paths)


class Recents:
    """`problem` is why the last read gave nothing ('' when it did): a bad file
    reads as an empty list, and is set aside on the next write rather than
    overwritten. `note` says what the last write did about that, or why it
    failed, until the next write that has nothing to say.

    `roots` are the folders discovery lists. None means the machine's
    (default_roots) for the registry on the machine's own file, and none for one
    on a file given by path, so a private list does not pick up ~/dev."""

    def __init__(self, path=None, roots=None):
        self.path = Path(path) if path else machine.home() / "recent.json"
        self.roots = None if roots is None and not path else [Path(r) for r in roots or ()]
        self.problem = self.note = ""

    def _load(self) -> tuple[list[str], list[str]]:
        """(recents, hidden) as the file holds them; both empty when it cannot
        be read."""
        def paths(value):
            if not (isinstance(value, list) and all(isinstance(p, str) and p
                                                    and "\0" not in p for p in value)):
                raise ValueError("projects and hidden must be lists of paths")
            return value

        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            projects, hidden = paths(data["projects"]), paths(data.get("hidden", []))
        except FileNotFoundError:
            self.problem = ""
            return [], []
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:  # ValueError: JSON, UTF-8
            self.problem = f"cannot read {self.path}: {type(exc).__name__}; showing none"
            return [], []
        self.problem = ""
        return projects[:MAX], hidden

    def read(self) -> list[str]:
        """The recents only, as stored."""
        return self._load()[0]

    def hidden(self) -> list[str]:
        return self._load()[1]

    def entries(self) -> list[dict]:
        """The registry: the recents in order, then the discovered repos that
        are not hidden. One entry per resolved path."""
        projects, hidden = self._load()
        roots = default_roots() if self.roots is None else self.roots
        seen, paths = [], []
        for p in projects:
            if not _has(seen, key := _resolved(p)):
                seen.append(key)
                paths.append(p)
        paths += [p for p in discover(roots) if not _has(seen, p) and not _has(hidden, p)]
        return [describe(p) for p in paths]

    def _write(self, projects: list[str], hidden: list[str] | None = None) -> None:
        """Store `projects`; `hidden` None keeps the stored list."""
        if hidden is None:
            hidden = self.hidden()
        bad = self.path.with_name(self.path.name + ".bad")
        aside = bool(self.problem) and self.path.exists()  # keep what could not be read
        if aside:
            os.replace(self.path, bad)
        machine._write_private(self.path, json.dumps(
            {"projects": projects[:MAX], "hidden": hidden}, indent=1) + "\n")
        self.problem = ""
        self.note = f"{self.path.name} was unreadable: set aside as {bad.name}" if aside else ""

    def add(self, path, *, bump: bool = True) -> None:
        """Put the repo first, and take it off the hidden list. With bump=False
        it only joins the list when it is not on it, so the order the user chose
        is left alone."""
        path = _resolved(path)
        projects, hidden = self._load()
        if path in projects and not _has(hidden, path) and not bump:
            return
        self._write([path, *(p for p in projects if p != path)],
                    [h for h in hidden if not _same(h, path)])

    def remove(self, path: str) -> None:
        """Take the repo off the recents and hide it, so discovery does not bring
        it back; adding it again undoes that."""
        key = _resolved(path)
        projects, hidden = self._load()
        rest = [p for p in projects if p not in (path, key)]
        if rest != projects or not _has(hidden, key):
            self._write(rest, hidden if _has(hidden, key) else [*hidden, key])
