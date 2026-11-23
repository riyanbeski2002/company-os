"""Shared CLI plumbing: repo/company-root resolution, signing bootstrap,
output helpers, project resolution and the worker-actor guard. Lives apart
from cli.py so the plug-in verbs in verbs/ can use it without importing the
whole CLI back (a circular import)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from eventlog import canonical
import gatesig
import taskstate


# --- environment ------------------------------------------------------------

def find_repo_root(start: Path | None = None) -> Path:
    """Locate the git repo root, refusing the two shapes that are never safe.
    From inside a linked worktree, return the MAIN checkout: .company state
    lives there, not in a worktree's copy of the tree (A-14)."""
    start = (start or Path.cwd()).resolve()
    for candidate in [start, *start.parents]:
        if (candidate / ".git").exists():
            root = candidate
            break
    else:
        die("not inside a git repository — Company OS requires one")

    if (root / ".git").is_file():
        main = _main_checkout(root)
        print(f"note: {root} is a linked worktree; using {main}/.company",
              file=sys.stderr)
        root = main

    if root == Path.home():
        die(
            f"refusing to operate on {root} — your home directory is itself a git "
            f"repository. A worktree operation here would be catastrophic. Run "
            f"Company OS inside a real project repo."
        )
    if _no_commits(root):
        die(
            f"refusing to operate on {root} — the repository has no commits, so "
            f"there is no base to branch task worktrees from. Make an initial "
            f"commit first."
        )
    return root


def _main_checkout(worktree: Path) -> Path:
    """The main checkout of a linked worktree, by reading git's own files
    (no subprocess): `.git` -> `gitdir: X`, X/commondir -> the common `.git`,
    and the common dir's back-pointer must name this worktree's `.git`, so a
    stray or forged `.git` file can't redirect us to some other repo."""
    dotgit = worktree / ".git"
    try:
        text = dotgit.read_text().strip()
        if not text.startswith("gitdir:"):
            die(f"{dotgit} is not a gitdir pointer — cannot find the main checkout")
        gitdir = (worktree / text[len("gitdir:"):].strip()).resolve()
        commondir = gitdir / "commondir"
        common = (gitdir / commondir.read_text().strip()).resolve()
        if common.name != ".git":
            die(f"{commondir} points at {common}, which is not a .git directory")
        backptr = common / "worktrees" / gitdir.name / "gitdir"
        if (worktree / backptr.read_text().strip()).resolve() != dotgit.resolve():
            die(f"{backptr} does not point back at {dotgit} — "
                f"not a worktree of {common.parent}")
    except OSError as e:
        die(f"cannot read {e.filename or dotgit} to find the main checkout: {e.strerror}")
    return common.parent


def _no_commits(root: Path) -> bool:
    import subprocess
    r = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
        capture_output=True, text=True,
    )
    return r.returncode != 0


def company_root(args) -> Path:
    if getattr(args, "root", None):
        root = Path(args.root).resolve()
    elif os.environ.get("COMPANY_ROOT"):
        root = Path(os.environ["COMPANY_ROOT"]).resolve()
    else:
        root = find_repo_root() / ".company"
    _ensure_signing(root)
    return root


def _ensure_signing(root: Path) -> None:
    """ESC-002: the first `company` command the PM runs on a project (any
    command, outside a launched worker) creates the signing key, which
    carries the existing log over as signed snapshots (gatesig.migrate).
    From then on only PM-signed task state counts. A worker never gets
    here with a key: $COMPANY_ACTOR is set, and its sandbox can't read or
    create .company/secrets anyway."""
    if os.environ.get("COMPANY_ACTOR") or not (root / "events").is_dir() \
            or gatesig.key_path(root).exists():
        return
    try:
        gatesig.load_key(root, create=True)
    except (OSError, ValueError):
        # Can't create it here, or the log is corrupt/torn (doctor and
        # backup must still run to report that): nothing is signed yet,
        # and the next command tries again.
        return
    taskstate.rebuild(root)  # the views now reflect the signed snapshots


def die(msg: str, code: int = 1):
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(code)


def emit(obj, exit_code: int = 0):
    sys.stdout.write(canonical(obj))
    raise SystemExit(exit_code)


def _sole_project(root: Path) -> str | None:
    projects = sorted((root / "projects").glob("*.json"))
    return projects[0].stem if len(projects) == 1 else None


def load_project(root: Path, project: str | None) -> str:
    if project:
        return project
    env = os.environ.get("COMPANY_PROJECT")
    if env:
        return env
    sole = _sole_project(root)
    if sole:
        return sole
    # Resolvable only from --project, $COMPANY_PROJECT, or a sole project:
    # say which projects made it ambiguous (ht-workspace has two, and
    # `escalate --project-wide` read as if it always demanded --project).
    known = sorted(p.stem for p in (root / "projects").glob("*.json"))
    die("--project is required (or set COMPANY_PROJECT)"
        + (f": {len(known)} projects are configured ({', '.join(known)}), so none "
           f"is implied" if known else ": no project is configured yet"))


def refuse_inside_worker(verb: str, group: str = "goal",
                         why: str = "goals are set and assessed by Riyan or the PM, "
                                    "never by the work being measured"):
    """A launched Tier-2 worker defining its own objective, or grading its own
    outcome, is self-certification; one scheduling a routine is a worker
    choosing its own future work. $COMPANY_ACTOR is set only by the launcher,
    so its presence is the one actor boundary enforceable today."""
    actor = os.environ.get("COMPANY_ACTOR")
    if actor:
        command = " ".join(part for part in ("company", group, verb) if part)
        die(f"`{command}` refuses to run inside a launched worker "
            f"($COMPANY_ACTOR={actor!r}) — {why}.", 2)
