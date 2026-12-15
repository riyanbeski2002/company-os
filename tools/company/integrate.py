"""Integration and merge (§6).

Never merge on a worker's assertion. A task branch is rebased onto the
integration branch in a dedicated worktree, the full suite runs there, and the
merge happens only if that run is green. The suite result recorded is the one
observed here, not the one the worker reported.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from eventlog import EventLog, make_event
import pathrules
import sandboxrun

INTEGRATION_BRANCH = "integration"

# Pre-merge worktree-conflict check (2026-10-21, ECC donation). ECC's own
# session daemon polls per-session file-activity live and pauses one side
# the moment two concurrent sessions touch the same path; company-os has no
# daemon, so the adapted version is a check at the one moment that already
# exists for it -- just before a task's branch is actually merged -- rather
# than something continuously watching while workers run. A git merge
# conflict (handled separately above, by the real `git merge` attempt) only
# tells you AFTER the fact that two branches touched the same lines; this
# tells a human BEFORE attempting the merge that another task still running
# right now owns an overlapping subtree, so they can judge whether to wait.
_CONCURRENT_STATUSES = {"IN_PROGRESS", "REVIEW", "QA", "SECURITY_REVIEW"}


def detect_concurrent_glob_conflicts(tasks: dict, target_id: str,
                                     changed: dict | None = None) -> list[dict]:
    """Other currently-active tasks whose owned_globs overlap `target_id`'s.

    `tasks` is a fold()-shaped dict of task_id -> task view. Pure function,
    no I/O -- the caller already has the task list from taskstate.fold().

    `changed` (task id -> files its branch changed, or None if unknown)
    narrows a pattern overlap to a real one: eden, 22 Nov, every task owned
    some tests/**/<x>/** glob, so every pair "overlapped" and no fully
    gated task could merge while another was open. With both sides' files
    known, a pair conflicts only if they changed a common file, or one
    side changed a file inside the other's owned globs. Unknown files on
    either side keep the pattern-only answer (fail closed).
    """
    target = tasks.get(target_id)
    if not target:
        return []
    conflicts = []
    seen_pairs = set()
    for other_id, other in tasks.items():
        if other_id == target_id or other.get("status") not in _CONCURRENT_STATUSES:
            continue
        pairs = [(ours, theirs) for ours in target.get("owned_globs") or ()
                 for theirs in other.get("owned_globs") or ()
                 if pathrules.globs_overlap(ours, theirs)]
        if not pairs:
            continue
        ours_files = (changed or {}).get(target_id)
        theirs_files = (changed or {}).get(other_id)
        if ours_files is not None and theirs_files is not None:
            files = sorted(set(ours_files) & set(theirs_files)
                           | {f for f in ours_files
                              if pathrules.matches_any(f, other.get("owned_globs"))}
                           | {f for f in theirs_files
                              if pathrules.matches_any(f, target.get("owned_globs"))})
            if not files:
                continue
            conflicts.append({"task": other_id, "status": other.get("status"),
                              "files": files})
            continue
        for ours, theirs in pairs:
            key = (other_id, ours, theirs)
            if key not in seen_pairs:
                seen_pairs.add(key)
                conflicts.append({"task": other_id, "status": other.get("status"),
                                  "ours": ours, "theirs": theirs})
    return conflicts


def paths_outside_ownership(paths, task: dict) -> list[dict]:
    """Every changed path the task's ownership doesn't cover, with why.

    Merge-time twin of hooks/guard_paths.py, using the same pathrules.check.
    That hook only sees Write/Edit tool calls; a Bash write (`echo > f`,
    `python3 -c`, `git apply`) inside the worktree reaches the branch
    without it ever firing, and the OS sandbox's boundary is the whole
    worktree, not this task's globs. The diff is what actually merges, so
    this is the check that can't be routed around.
    """
    out = []
    for path in paths:
        ok, reason = pathrules.check(path, task.get("owned_globs"), task.get("forbidden_globs"))
        if not ok:
            out.append({"path": path, "reason": reason})
    return out


def changed_paths(repo: Path, branch: str, base: str = INTEGRATION_BRANCH,
                  cwd: Path | None = None) -> list[str]:
    """Files `branch` changed since it diverged from `base` (three-dot diff).

    Before the first merge there is no integration branch yet (the worktree
    is created from main at that point): diff against main then, rather than
    failing and leaving the caller to guess."""
    if base == INTEGRATION_BRANCH and _git(
            repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{base}",
            cwd=cwd).returncode != 0:
        base = "main"
    r = _git(repo, "diff", "--name-only", "--no-renames", f"{base}...{branch}", cwd=cwd)
    if r.returncode != 0:
        raise RuntimeError(f"could not diff {branch} against {base}: {r.stderr.strip()}")
    return [line for line in r.stdout.splitlines() if line]


def escaping_symlinks(wt: Path, repo: Path | None = None) -> list[dict]:
    """Symlinks under `wt` (excluding .git) whose resolved target lies outside it.

    The suite runs in a worktree; a `node_modules -> <main checkout>` link
    (or .venv, vendor, target...) lets that run write through the link into
    a tree no gate looked at. Each entry is {"path", "target", "kind"} with
    kind "dir" or "file". Links are never followed while scanning.

    Links company-os itself creates are exempt: skills/<id> (worker.
    _link_loaded_skills: a loaded skill, repo/skills/<id> is the same link)
    and a top-level external/ into the main repo's external/. A link whose
    target doesn't exist still counts when it points outside: it can be
    created by the very command about to run.
    """
    import worktrees
    wt_real = os.path.realpath(wt)
    repo_external = os.path.realpath(Path(repo) / "external") if repo else None
    out = []
    for dirpath, dirs, files in os.walk(wt, followlinks=False):
        if ".git" in dirs:
            dirs.remove(".git")
        for name in dirs + files:  # os.walk lists a link-to-dir under dirs, never descends
            path = Path(dirpath) / name
            if not path.is_symlink():
                continue
            target = os.path.realpath(path)
            if worktrees._inside(target, wt_real):
                continue
            rel = path.relative_to(wt).as_posix()
            if repo and (
                    (rel == "external" and target == repo_external)
                    or (path.parent == Path(wt) / "skills"
                        and worktrees._is_provisioned(Path(repo), Path(wt), rel, set()))):
                continue
            out.append({"path": rel, "target": target,
                        "kind": "dir" if os.path.isdir(target) else "file"})
    return sorted(out, key=lambda e: e["path"])


def _git(repo: Path, *args, cwd: Path | None = None):
    return subprocess.run(
        ["git", "-C", str(cwd or repo), *args], capture_output=True, text=True)


def ensure_integration_worktree(repo: Path, company_root: Path, base: str = "main"):
    wt = Path(company_root) / "worktrees" / "_integration"
    if wt.exists():
        return wt

    exists = _git(repo, "rev-parse", "--verify", INTEGRATION_BRANCH).returncode == 0
    args = ["worktree", "add", str(wt)]
    args += [INTEGRATION_BRANCH] if exists else ["-b", INTEGRATION_BRANCH, base]
    r = _git(repo, *args)
    if r.returncode != 0:
        raise RuntimeError(f"could not create the integration worktree: {r.stderr.strip()}")
    return wt


def bring_integration_up_to_main(repo: Path, wt: Path, base: str = "main") -> str:
    """Fast-forward the integration branch (checked out in `wt`) to `base`.

    Phase A, 28 Nov (W-74): main moved on (a doc commit, a hotfix) while
    integration stayed at an older merge, and a task branch cut from the new
    main was refused for main's own files: against the stale integration they
    look like the task's change. When integration is an ancestor of main the
    move loses nothing, so it is made first. Returns "current", "fast-forwarded",
    "diverged" (integration has merges main lacks: left as it is, the caller's
    behaviour is unchanged) or "no main"/"fast-forward failed: ..." (also left)."""
    if _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{base}",
            cwd=wt).returncode != 0:
        return f"no {base}"
    if _git(repo, "merge-base", "--is-ancestor", base, "HEAD", cwd=wt).returncode == 0:
        return "current"  # integration already has everything main has
    if _git(repo, "merge-base", "--is-ancestor", "HEAD", base, cwd=wt).returncode != 0:
        return "diverged"
    r = _git(repo, "merge", "--ff-only", base, cwd=wt)
    if r.returncode != 0:
        return f"fast-forward failed: {r.stderr.strip()[:200]}"
    return "fast-forwarded"


def _split_links(links: list[dict]) -> tuple[list[dict], list[dict]]:
    """(directory links to refuse, file links to warn about)."""
    return ([e for e in links if e["kind"] == "dir"],
            [e for e in links if e["kind"] != "dir"])


def _refuse_links(log, result: dict, task: dict, actor: str, refused: list[dict],
                  wt: Path, **extra) -> dict:
    reason = "worktree holds a symlink that escapes it"
    detail = [f"{e['path']} -> {e['target']}" for e in refused]
    log.append(make_event(
        event="TASK_BLOCKED", actor=actor, project=task["project"], task=task["id"],
        data={"stage": "integration", "reason": reason, "worktree": str(wt),
              "detail": detail, **extra}))
    return {**result, "merged": False, "reason": reason, "detail": detail}


def integrate(repo: Path, company_root: Path, task: dict, test_command: str,
              actor: str = "integration", baseline: dict | None = None,
              commit: str | None = None) -> dict:
    """Rebase one task branch into integration and merge it if the suite is green.

    `commit` is the SHA the gates signed (taskstate.reviewed_commit). It is
    what merges, and the branch must still be exactly there: anything the
    gate ran (a conftest during QA) can commit to the branch, and a commit
    no gate saw must never ride along. None (an ungated task, or --force)
    merges the branch tip as before."""
    log = EventLog(company_root)
    branch = task.get("branch")
    if not branch:
        raise RuntimeError(f"task {task['id']} has no branch to integrate")

    wt = ensure_integration_worktree(repo, company_root)
    result = {"task": task["id"], "branch": branch, "worktree": str(wt)}
    target = branch
    if commit:
        tip = _git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options",
                   f"refs/heads/{branch}^{{commit}}").stdout.strip()
        if tip != commit:
            detail = f"{branch} is at {tip or '(missing)'}, the gates passed {commit}"
            log.append(make_event(
                event="TASK_BLOCKED", actor=actor, project=task["project"], task=task["id"],
                data={"stage": "integration", "reason": "branch moved after review",
                      "detail": detail}))
            return {**result, "merged": False, "reason": "branch moved after review",
                    "detail": detail}
        target = commit
    result["commit_reviewed"] = commit

    # Nothing is run in a worktree that links out of it. A file link (.env ->
    # the main checkout) is only reported; a directory link is the refusal.
    task_wt = Path(task.get("worktree") or Path(company_root) / "worktrees" / task["id"])
    links = escaping_symlinks(task_wt, repo) if task_wt.is_dir() else []
    refused, warnings = _split_links(links)
    if refused:
        return _refuse_links(log, result, task, actor, refused, task_wt)
    result["warnings"] = warnings

    # Integration first catches up with main (W-74), so the ownership check
    # below sees only what this task changes, never main's own files.
    result["integration_vs_main"] = bring_integration_up_to_main(repo, wt)

    # Ownership is enforced on what would actually merge, before merging it.
    # Not bypassable with --force: guard_paths.py has no override either, and
    # an out-of-glob change that's genuinely needed is an ownership change to
    # make explicitly, not one to wave through here.
    outside = paths_outside_ownership(paths_the_merge_changes(repo, target, cwd=wt), task)
    if outside:
        log.append(make_event(
            event="TASK_BLOCKED", actor=actor, project=task["project"], task=task["id"],
            data={"stage": "integration", "reason": "diff outside owned globs",
                  "detail": outside}))
        return {**result, "merged": False, "reason": "diff outside owned globs",
                "detail": outside}

    # The suite that decides is confined (sandboxrun): it must not read the gate
    # key or the user's credentials, nor write to .git or the company root.
    # Refuse before merging, so there is nothing to undo.
    try:
        sandbox_mode, policy = sandboxrun.suite_policy(wt, repo, company_root)
    except sandboxrun.SandboxUnavailable as exc:
        log.append(make_event(
            event="TASK_BLOCKED", actor=actor, project=task["project"], task=task["id"],
            data={"stage": "integration", "reason": str(exc)}))
        return {**result, "merged": False, "reason": str(exc)}

    merge = _git(repo, "merge", "--no-ff", "--no-edit",
                 "-m", f"Integrate {task['id']}: {task.get('title', '')}",
                 target, cwd=wt)
    if merge.returncode != 0:
        _git(repo, "merge", "--abort", cwd=wt)
        log.append(make_event(
            event="TASK_BLOCKED", actor=actor, project=task["project"], task=task["id"],
            data={"stage": "integration", "reason": "merge conflict",
                  "detail": merge.stderr.strip()[:500]}))
        return {**result, "merged": False, "reason": "merge conflict",
                "detail": merge.stderr.strip()[:500]}

    # The merged tree is what the suite runs in: a symlink the branch carried
    # in is checked there. Refuse and undo, as for a red suite.
    refused, more = _split_links(escaping_symlinks(wt, repo))
    result["warnings"] += [w for w in more if w not in result["warnings"]]
    if refused:
        _git(repo, "reset", "--hard", "HEAD~1", cwd=wt)
        return _refuse_links(log, result, task, actor, refused, wt, merge_reverted=True)

    # The suite that decides is the one that runs here, after the merge. Uses
    # baseline.measure() rather than a bare subprocess.run(..., shell=True,
    # timeout=...) call — that pattern only kills the shell process on
    # timeout, not any children it spawned, which is the exact runaway-
    # process incident CTO reproduced against `company baseline`. Same bug
    # class, same fix: process-group tracking and kill.
    import baseline as baseline_mod
    measured = baseline_mod.measure(wt, test_command, policy=policy)
    log_path = Path(company_root) / "state" / "workers" / actor
    log_path.mkdir(parents=True, exist_ok=True)
    out_file = log_path / f"integration-{task['id']}.log"
    out_file.write_text(measured["output_tail"], encoding="utf-8")

    failures = measured["failures"]
    log.append(make_event(
        event="TEST_RUN", actor=actor, project=task["project"], task=task["id"],
        data={"cmd": test_command, "exit_code": measured["exit_code"], "failures": failures,
              "stage": "integration", "sandbox": sandbox_mode},
        evidence={"log": str(out_file)}))

    # On a repo that was already red, "green" means "added no failures". The
    # comparison is against the recorded baseline, never against a worker's claim.
    acceptable, why = baseline_mod.compare(
        baseline, {"exit_code": measured["exit_code"], "failures": failures})

    if not acceptable:
        # Undo the merge: integration must never carry a regression.
        _git(repo, "reset", "--hard", "HEAD~1", cwd=wt)
        log.append(make_event(
            event="TASK_BLOCKED", actor=actor, project=task["project"], task=task["id"],
            data={"stage": "integration", "reason": why, "merge_reverted": True}))
        return {**result, "merged": False, "reason": why, "test_log": str(out_file)}

    sha = _git(repo, "rev-parse", "HEAD", cwd=wt).stdout.strip()
    import gatesig
    log.append(make_event(
        event="MERGED", actor=actor, project=task["project"], task=task["id"],
        data={"into": INTEGRATION_BRANCH, "test_exit_code": measured["exit_code"],
              "failures": failures, "accepted_because": why},
        evidence={"commit": sha}), finalize=gatesig.pm_signer(company_root))

    return {**result, "merged": True, "commit": sha,
            "test_exit_code": measured["exit_code"], "accepted_because": why,
            "test_log": str(out_file)}


def paths_the_merge_changes(repo: Path, branch: str, base: str = INTEGRATION_BRANCH,
                            cwd: Path | None = None) -> list[str]:
    """The files merging `branch` into `base` would actually change: the diff
    between `base` and the merged tree (git merge-tree, which touches no
    worktree). A three-dot diff answers a different question. With several
    merge bases git picks one, and an older one reports a dependency's file,
    or a file `base` already moved past, as this branch's change: refactor-v3
    (23 Nov) refused RF-08 for tests/test_cliutil.py (identical on both sides)
    and RF-10 for tools/company/cli.py (the merge changes nothing in it). If
    the merge conflicts or merge-tree fails, fall back to the three-dot list."""
    paths = changed_paths(repo, branch, base, cwd=cwd)
    if not paths:
        return paths
    r = _git(repo, "merge-tree", "--write-tree", "--no-messages", base, branch, cwd=cwd)
    tree = r.stdout.splitlines()[0].strip() if r.returncode == 0 and r.stdout else ""
    if not tree:
        return paths
    d = _git(repo, "diff", "--name-only", "--no-renames", base, tree, cwd=cwd)
    if d.returncode != 0:
        return paths
    return [line for line in d.stdout.splitlines() if line]
