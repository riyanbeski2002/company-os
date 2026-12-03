"""The machine-level list of recent repos, <home>/recent.json: at most MAX,
most recent first, written 0600. Stdlib and machine only, no textual.

The file is only ever a list of paths. Nothing here trusts one: a path is used
after resolving it and checking it is a directory, and an entry whose folder
has gone is kept (shown as missing) until the user removes it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import machine

MAX = 10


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


class Recents:
    """`problem` is why the last read gave nothing ('' when it did): a bad file
    reads as an empty list, and is set aside on the next write rather than
    overwritten. `note` says what the last write did about that, or why it
    failed, until the next write that has nothing to say."""

    def __init__(self, path=None):
        self.path = Path(path) if path else machine.home() / "recent.json"
        self.problem = self.note = ""

    def read(self) -> list[str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            projects = data["projects"]
            if not (isinstance(projects, list) and all(isinstance(p, str) and p
                                                       and "\0" not in p for p in projects)):
                raise ValueError("projects must be a list of paths")
        except FileNotFoundError:
            self.problem = ""
            return []
        except (OSError, ValueError, KeyError, TypeError) as exc:  # ValueError: JSON, UTF-8
            self.problem = f"cannot read {self.path}: {type(exc).__name__}; showing none"
            return []
        self.problem = ""
        return projects[:MAX]

    def entries(self) -> list[dict]:
        return [describe(p) for p in self.read()]

    def _write(self, projects: list[str]) -> None:
        bad = self.path.with_name(self.path.name + ".bad")
        aside = bool(self.problem) and self.path.exists()  # keep what could not be read
        if aside:
            os.replace(self.path, bad)
        machine._write_private(self.path, json.dumps({"projects": projects[:MAX]}, indent=1) + "\n")
        self.problem = ""
        self.note = f"{self.path.name} was unreadable: set aside as {bad.name}" if aside else ""

    def add(self, path, *, bump: bool = True) -> None:
        """Put the repo first. With bump=False it only joins the list when it is
        not on it, so the order the user chose is left alone."""
        path = str(Path(path).resolve())
        projects = self.read()
        if path in projects and not bump:
            return
        self._write([path, *(p for p in projects if p != path)])

    def remove(self, path: str) -> None:
        projects = self.read()
        if path in projects:
            self._write([p for p in projects if p != path])
