"""Give a fresh worktree the main checkout's installed dependencies.

A worktree is a clean checkout: no `node_modules`. A worker or gate launched in
one cannot run the project's tests, and its sandbox denies the package registry
(resolve-os gates WB-W2A-FE and CFGV came back "gate blocked" for exactly this).
When a worktree's lockfile is byte-identical to the main checkout's, the main
checkout's `node_modules` is by definition what an install there would produce,
so it is cloned across — copy-on-write, so it costs almost no disk or time, and
never a symlink, so a write in the worktree cannot reach the main checkout.

`provision` is the pure part (one record per package dir); `provision_worktree`
is what worker.py and gategroup.py call: it honours the opt-out, and reports
rather than raises, because a missing `node_modules` must never stop a launch.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

LOCKFILES = ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock",
             "pnpm-lock.yaml", "bun.lockb", "bun.lock")
MAX_DEPTH = 3
_PRUNE = ("node_modules", ".git", ".company")
_ALREADY_PRESENT = "node_modules already present in the worktree"


def clone_tree(src: Path, dst: Path) -> None:
    """Copy-on-write copy of a directory tree; raises if the filesystem or `cp`
    cannot. `dst` must not exist."""
    flags = ["-c", "-R"] if sys.platform == "darwin" else ["-R", "--reflink=auto"]
    r = subprocess.run(["cp", *flags, str(src), str(dst)], capture_output=True, text=True)
    if r.returncode != 0:
        raise OSError(r.stderr.strip() or f"cp exited {r.returncode}")


def package_dirs(repo: Path) -> list[tuple[Path, list[str]]]:
    """(relative dir, its lockfiles) for every folder of `repo`, the root and
    up to MAX_DEPTH levels down, that has a `node_modules/` and a lockfile."""
    repo = Path(repo)
    found = []
    for cur, dirs, files in os.walk(repo):
        rel = Path(cur).relative_to(repo)
        has_modules = "node_modules" in dirs and not (Path(cur) / "node_modules").is_symlink()
        dirs[:] = sorted(d for d in dirs if d not in _PRUNE) if len(rel.parts) < MAX_DEPTH else []
        locks = [name for name in LOCKFILES if name in files]
        if has_modules and locks:
            found.append((rel, locks))
    return sorted(found)


def _inside(path: Path, root: Path) -> bool:
    """True when `path`, symlinks resolved, is `root` or lies within it."""
    try:
        Path(os.path.realpath(path)).relative_to(os.path.realpath(root))
    except ValueError:
        return False
    return True


def _lock_problem(main_lock: Path, wt_lock: Path, name: str) -> str | None:
    """Why the worktree's lockfile cannot vouch for the main checkout's, or None.
    A symlinked lockfile is never read: it may point outside the worktree."""
    if wt_lock.is_symlink():
        return f"{name} in the worktree is a symlink"
    if not wt_lock.is_file():
        return f"{name} is missing in the worktree"
    if wt_lock.read_bytes() != main_lock.read_bytes():
        return f"{name} differs from the main checkout's"
    return None


def provision(repo: Path, wt: Path, copy=clone_tree) -> list[dict]:
    """Clone each package dir's `node_modules` from `repo` into `wt` when the
    worktree has the same lockfile(s), byte for byte, and no `node_modules`
    yet. Returns [{dir, action: cloned|skipped, reason}], `dir` relative to the
    checkout root ("." for the root itself). `copy(src, dst)` is injectable."""
    repo, wt = Path(repo), Path(wt)
    records = []
    for rel, locks in package_dirs(repo):
        record = {"dir": rel.as_posix(), "action": "skipped"}
        records.append(record)
        target = wt / rel / "node_modules"
        if not _inside(wt / rel, wt):  # the task branch can commit a symlinked dir
            record["reason"] = "path escapes the worktree"
            continue
        if target.is_symlink():
            record["reason"] = "node_modules in the worktree is a symlink"
            continue
        if os.path.lexists(target):
            record["reason"] = _ALREADY_PRESENT
            continue
        bad = next(filter(None, (_lock_problem(repo / rel / name, wt / rel / name, name)
                                 for name in locks)), None)
        if bad:
            record["reason"] = bad
            continue
        try:
            copy(repo / rel / "node_modules", target)
        except Exception as exc:  # a half-made copy would pass for an install
            if _inside(target, wt) and not target.is_symlink():
                shutil.rmtree(target, ignore_errors=True)
            record["reason"] = f"clone failed: {exc}"
            continue
        record.update(action="cloned", reason=f"{', '.join(locks)} identical")
    return records


def enabled(company_root: Path) -> bool:
    """False only when .company/config/project.yaml says `worktree_deps: false`."""
    import staffing
    try:
        return staffing.load_config(company_root, "project.yaml").get("worktree_deps") is not False
    except Exception:  # no config, or unreadable: the default is on
        return True


def provision_worktree(repo: Path, company_root: Path, wt: Path, copy=clone_tree) -> list[dict]:
    """provision() for a launch: nothing when opted out, never raises, and
    says on stderr what it could not do so a gate can explain missing tests."""
    try:
        if not enabled(company_root):
            return []
        records = provision(repo, wt, copy)
    except Exception as exc:
        print(f"company: could not provision node_modules into {wt}: {exc}", file=sys.stderr)
        return []
    notes = [f"{r['dir']} ({r['reason']})" for r in records
             if r["action"] == "skipped" and r["reason"] != _ALREADY_PRESENT]
    if notes:
        print(f"company: node_modules not cloned into {wt}: {'; '.join(notes)}. "
              f"Tests that need those dependencies cannot run there.", file=sys.stderr)
    return records
