"""`company integrate` judges overlap by files, and won't run a suite in a
worktree that links out of itself.

Overlap (eden, 22 Nov): tests/**/staff/** vs tests/**/svg/** was refused though
neither task's real changes intersect. The check now compares what each branch
actually changed (cmd_integrate, with integrate.detect_concurrent_glob_conflicts).

Links: a `node_modules -> <main checkout>` link lets the verify command write
through it into a tree no gate looked at, so a directory link out of the
worktree is refused before anything runs. A file link (.env) is only a warning;
links company-os itself creates (skills/<id>, external/) are exempt.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import cli  # noqa: E402
import gatesig  # noqa: E402
import integrate  # noqa: E402
from eventlog import EventLog, make_event  # noqa: E402


class Args:
    def __init__(self, **kw):
        self.root = None
        self.task = None
        self.test_command = "true"
        self.force = False
        self.actor = "pm"
        self.json = True
        self.__dict__.update(kw)


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


class _Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(os.path.realpath(self.tmp.name)) / "repo"
        self.outside = Path(os.path.realpath(self.tmp.name)) / "outside"
        self.outside.mkdir()
        self.repo.mkdir()
        self.root = self.repo / ".company"
        (self.root / "events").mkdir(parents=True)
        self.log = EventLog(self.root)
        _git(self.repo, "init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text(".company/\nwt-*/\n")
        for rel in ("tests/a/staff/s.py", "tests/a/svg/v.py"):
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text("orig\n")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-qm", "init")

    def tearDown(self):
        self.tmp.cleanup()

    def _task(self, tid, branch, globs, started=False):
        """An ungated, PM-signed task whose branch changes nothing yet."""
        _git(self.repo, "branch", branch)
        self.log.append(make_event(
            event="TASK_CREATED", actor="pm", project="p", task=tid,
            data={"title": tid, "owner": "be", "branch": branch, "owned_globs": globs,
                  "gates": []}), finalize=gatesig.pm_signer(self.root))
        if started:
            self.log.append(make_event(event="WORKER_STARTED", actor="be", project="p",
                                       task=tid, data={"role": "backend-engineer"}))

    def _commit(self, branch, rel, text="changed\n"):
        wt = self.repo / f"wt-{branch.replace('/', '-')}"
        if not wt.exists():
            _git(self.repo, "worktree", "add", "-q", str(wt), branch)
        (wt / rel).parent.mkdir(parents=True, exist_ok=True)
        (wt / rel).write_text(text)
        _git(wt, "add", "-A")
        _git(wt, "commit", "-qm", f"touch {rel}")
        return _git(wt, "rev-parse", "HEAD")

    def _ready(self, tid, sha):
        self.log.append(make_event(event="IMPLEMENTATION_READY", actor="be", project="p",
                                   task=tid, evidence={"commit": sha}))
        self.log.append(make_event(event="TEST_RUN", actor="be", project="p", task=tid,
                                   data={"exit_code": 0}, evidence={"log": "t"}))

    def _integrate(self, tid, test_command="true"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            cli.cmd_integrate(Args(root=str(self.root), task=tid, test_command=test_command))
        [result] = json.loads(out.getvalue())["results"]
        return result, ctx.exception.code


class TestOverlapIsJudgedByChangedFiles(_Repo):
    def _pair(self, a_file, b_file):
        self._task("T-A", "task/a", ["tests/**/staff/**"])
        self._task("T-B", "task/b", ["tests/**/svg/**"], started=True)
        self._ready("T-A", self._commit("task/a", a_file))
        self._commit("task/b", b_file)

    def test_pattern_overlapping_but_file_disjoint_tasks_integrate(self):
        self._pair("tests/a/staff/s.py", "tests/a/svg/v.py")
        result, code = self._integrate("T-A")
        self.assertTrue(result["merged"], result)
        self.assertEqual(code, 0)

    def test_truly_overlapping_files_are_refused_with_the_file_named(self):
        # T-B's glob doesn't cover s.py; it's the one file both branches changed.
        self._task("T-A", "task/a", ["tests/**/staff/**"])
        self._task("T-B", "task/b", ["tests/**/svg/**", "tests/a/staff/**"], started=True)
        self._ready("T-A", self._commit("task/a", "tests/a/staff/s.py", "a\n"))
        self._commit("task/b", "tests/a/staff/s.py", "b\n")
        result, code = self._integrate("T-A")
        self.assertFalse(result["merged"])
        self.assertEqual(code, 3)
        self.assertEqual(result["reason"],
                         "another task is still active in an overlapping owned path")
        self.assertEqual(result["detail"][0]["task"], "T-B")
        self.assertEqual(result["detail"][0]["files"], ["tests/a/staff/s.py"])

    def test_a_file_inside_the_other_tasks_globs_is_refused(self):
        # No shared file, but T-B changed a file T-A owns.
        self._pair("tests/a/staff/s.py", "tests/a/staff/new.py")
        result, _ = self._integrate("T-A")
        self.assertFalse(result["merged"])
        self.assertEqual(result["detail"][0]["files"], ["tests/a/staff/new.py"])


class TestEscapingSymlinks(_Repo):
    def _wt(self):
        wt = self.repo / "wt-scan"
        wt.mkdir()
        return wt

    def test_internal_relative_symlink_is_fine(self):
        wt = self._wt()
        (wt / "real").mkdir()
        (wt / "real" / "f.txt").write_text("x")
        (wt / "alias").symlink_to("real")
        (wt / "real" / "up").symlink_to("../real/f.txt")
        self.assertEqual(integrate.escaping_symlinks(wt, self.repo), [])

    def test_directory_and_file_links_out_are_listed_with_their_kind(self):
        wt = self._wt()
        (self.outside / "env").write_text("S=1")
        (wt / "node_modules").symlink_to(self.outside)
        (wt / ".env").symlink_to(self.outside / "env")
        found = integrate.escaping_symlinks(wt, self.repo)
        self.assertEqual([(e["path"], e["target"], e["kind"]) for e in found],
                         [(".env", str(self.outside / "env"), "file"),
                          ("node_modules", str(self.outside), "dir")])

    def test_a_link_inside_a_linked_directory_is_not_followed(self):
        wt = self._wt()
        (self.outside / "deep").mkdir()
        (self.outside / "deep" / "back").symlink_to("/")
        (wt / "vendor").symlink_to(self.outside)
        self.assertEqual([e["path"] for e in integrate.escaping_symlinks(wt, self.repo)],
                         ["vendor"])

    def test_git_dir_is_not_scanned(self):
        wt = self._wt()
        (wt / ".git").mkdir()
        (wt / ".git" / "link").symlink_to(self.outside)
        self.assertEqual(integrate.escaping_symlinks(wt, self.repo), [])

    def test_the_links_company_os_creates_are_exempt(self):
        ext = self.repo / "external" / "skill-a"
        ext.mkdir(parents=True)
        (self.repo / "skills").mkdir()
        (self.repo / "skills" / "skill-a").symlink_to(ext)
        wt = self._wt()
        (wt / "skills").mkdir()
        (wt / "skills" / "skill-a").symlink_to(ext)
        (wt / "external").symlink_to(self.repo / "external")
        self.assertEqual(integrate.escaping_symlinks(wt, self.repo), [])

    def test_a_skills_link_the_main_repo_does_not_have_is_not_exempt(self):
        (self.repo / "skills").mkdir()
        wt = self._wt()
        (wt / "skills").mkdir()
        (wt / "skills" / "mine").symlink_to(self.outside)
        self.assertEqual([e["path"] for e in integrate.escaping_symlinks(wt, self.repo)],
                         ["skills/mine"])


class TestIntegrateRefusesEscapingLinks(_Repo):
    def setUp(self):
        super().setUp()
        self.marker = self.repo / "ran"
        self._task("T-A", "task/a", ["tests/**", "vendor"])
        self.sha = self._commit("task/a", "tests/a/staff/s.py")
        self._ready("T-A", self.sha)

    def _task_worktree(self):
        wt = self.root / "worktrees" / "T-A"
        wt.parent.mkdir(exist_ok=True)
        _git(self.repo, "worktree", "move", str(self.repo / "wt-task-a"), str(wt))
        return wt

    def _run(self):
        return self._integrate("T-A", f"touch {self.marker}")

    def test_a_directory_link_out_of_the_task_worktree_is_refused_and_nothing_runs(self):
        (self._task_worktree() / "node_modules").symlink_to(self.outside)
        result, code = self._run()
        self.assertFalse(result["merged"])
        self.assertEqual(code, 3)
        self.assertEqual(result["reason"], "worktree holds a symlink that escapes it")
        self.assertEqual(result["detail"], [f"node_modules -> {self.outside}"])
        self.assertFalse(self.marker.exists())
        blocked = [e for e in self.log.read() if e["event"] == "TASK_BLOCKED"]
        self.assertEqual(blocked[-1]["data"]["reason"], "worktree holds a symlink that escapes it")
        self.assertFalse([e for e in self.log.read() if e["event"] == "MERGED"])

    def test_a_file_link_out_only_warns(self):
        (self.outside / "env").write_text("S=1")
        (self._task_worktree() / ".env").symlink_to(self.outside / "env")
        result, code = self._run()
        self.assertTrue(result["merged"], result)
        self.assertEqual(code, 0)
        self.assertEqual([(w["path"], w["target"]) for w in result["warnings"]],
                         [(".env", str(self.outside / "env"))])
        self.assertTrue(self.marker.exists())

    def test_an_internal_link_in_the_task_worktree_is_fine(self):
        wt = self._task_worktree()
        (wt / "alias").symlink_to("tests")
        result, _ = self._run()
        self.assertTrue(result["merged"], result)
        self.assertEqual(result["warnings"], [])

    def test_a_link_the_branch_carries_in_is_caught_in_the_integration_worktree(self):
        # Committed to the branch, so it only exists once merged: the merge is undone.
        wt = self.repo / "wt-task-a"
        (wt / "vendor").symlink_to(self.outside)
        _git(wt, "add", "-A")
        _git(wt, "commit", "-qm", "vendor link")
        self.log.append(make_event(event="IMPLEMENTATION_READY", actor="be", project="p",
                                   task="T-A", evidence={"commit": _git(wt, "rev-parse", "HEAD")}))
        result, _ = self._run()
        self.assertFalse(result["merged"])
        self.assertEqual(result["detail"], [f"vendor -> {self.outside}"])
        self.assertFalse(self.marker.exists())
        self.assertEqual(_git(self.repo, "rev-parse", "integration"),
                         _git(self.repo, "rev-parse", "main"))  # the merge was undone
        self.assertFalse((self.root / "worktrees" / "_integration" / "vendor").exists())


if __name__ == "__main__":
    unittest.main()
