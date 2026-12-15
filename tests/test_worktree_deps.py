"""worktree_deps: a new worktree gets the main checkout's node_modules cloned in
when its lockfile is identical. Real temp git repos — the worktree layout is
the thing under test."""

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import gategroup  # noqa: E402
import worker  # noqa: E402
import worktree_deps  # noqa: E402


def _git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class WorktreeDepsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name).resolve()
        self.repo = base / "repo"
        self.root = self.repo / ".company"
        self.wt = base / "wt"
        self.repo.mkdir()
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "config", "user.email", "t@example.com")
        _git(self.repo, "config", "user.name", "t")
        _write(self.repo / ".gitignore", "node_modules/\n.company/\n")

    def _commit_and_add_worktree(self):
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "init")
        _git(self.repo, "worktree", "add", "-q", str(self.wt), "-b", "task/x", "main")

    def _install(self, rel=".", lock="package-lock.json", text="lock-v1\n"):
        d = self.repo / rel
        _write(d / lock, text)
        _write(d / "node_modules" / "dep" / "index.js", "module.exports = 1\n")

    def _by_dir(self, records):
        return {r["dir"]: r for r in records}

    def test_identical_lock_clones(self):
        self._install()
        self._commit_and_add_worktree()
        records = worktree_deps.provision(self.repo, self.wt)
        self.assertEqual([r["action"] for r in records], ["cloned"])
        self.assertEqual(records[0]["dir"], ".")
        self.assertEqual((self.wt / "node_modules/dep/index.js").read_text(), "module.exports = 1\n")
        self.assertFalse((self.wt / "node_modules").is_symlink())

    def test_nested_package_dir_clones(self):
        self._install("web/app", "yarn.lock")
        self._commit_and_add_worktree()
        records = self._by_dir(worktree_deps.provision(self.repo, self.wt))
        self.assertEqual(records["web/app"]["action"], "cloned")
        self.assertTrue((self.wt / "web/app/node_modules/dep/index.js").is_file())

    def test_different_lock_skips_naming_the_lockfile(self):
        self._install()
        self._commit_and_add_worktree()
        _write(self.wt / "package-lock.json", "lock-v2\n")
        (rec,) = worktree_deps.provision(self.repo, self.wt)
        self.assertEqual(rec["action"], "skipped")
        self.assertIn("package-lock.json", rec["reason"])
        self.assertFalse((self.wt / "node_modules").exists())

    def test_lock_missing_in_worktree_skips(self):
        _write(self.repo / ".gitignore", "node_modules/\n.company/\nyarn.lock\n")
        self._install(lock="yarn.lock")  # gitignored: never reaches the worktree
        self._commit_and_add_worktree()
        (rec,) = worktree_deps.provision(self.repo, self.wt)
        self.assertEqual(rec["action"], "skipped")
        self.assertIn("yarn.lock", rec["reason"])

    def test_no_lockfile_is_not_a_package_dir(self):
        _write(self.repo / "node_modules" / "dep" / "index.js", "x\n")
        _write(self.repo / "README.md", "hi\n")
        self._commit_and_add_worktree()
        self.assertEqual(worktree_deps.provision(self.repo, self.wt), [])

    def test_nested_node_modules_not_scanned(self):
        self._install()
        # a package inside node_modules, .git-like and .company dirs, and one too deep
        self._install("node_modules/dep", "package-lock.json")
        self._install(".company/x")
        self._install("a/b/c/d")
        self._commit_and_add_worktree()
        dirs = [d.as_posix() for d, _ in worktree_deps.package_dirs(self.repo)]
        self.assertEqual(dirs, ["."])
        self._install("a/b/c")  # three levels down is still scanned
        dirs = [d.as_posix() for d, _ in worktree_deps.package_dirs(self.repo)]
        self.assertEqual(dirs, [".", "a/b/c"])

    def test_existing_node_modules_untouched(self):
        self._install()
        self._commit_and_add_worktree()
        _write(self.wt / "node_modules" / "mine.js", "mine\n")
        (rec,) = worktree_deps.provision(self.repo, self.wt)
        self.assertEqual(rec["action"], "skipped")
        self.assertEqual([p.name for p in (self.wt / "node_modules").iterdir()], ["mine.js"])

    def test_clone_is_independent_of_main(self):
        self._install()
        self._commit_and_add_worktree()
        worktree_deps.provision(self.repo, self.wt)
        (self.wt / "node_modules/dep/index.js").write_text("changed\n")
        _write(self.wt / "node_modules/dep/new.js", "new\n")
        self.assertEqual((self.repo / "node_modules/dep/index.js").read_text(), "module.exports = 1\n")
        self.assertFalse((self.repo / "node_modules/dep/new.js").exists())

    def test_injected_copy_and_failure_cleanup(self):
        self._install()
        self._commit_and_add_worktree()
        calls = []

        def boom(src, dst):
            calls.append((src, dst))
            dst.mkdir()
            raise OSError("no cow here")

        (rec,) = worktree_deps.provision(self.repo, self.wt, copy=boom)
        self.assertEqual(calls, [(self.repo / "node_modules", self.wt / "node_modules")])
        self.assertEqual(rec["action"], "skipped")
        self.assertIn("clone failed", rec["reason"])
        self.assertFalse((self.wt / "node_modules").exists())

    def test_symlinked_package_dir_pointing_outside_writes_nothing_outside(self):
        self._install("app")
        outside = Path(self._tmp.name) / "outside"
        _write(outside / "package-lock.json", "lock-v1\n")  # would pass the lock compare
        self._commit_and_add_worktree()
        _git(self.wt, "rm", "-rq", "app")
        (self.wt / "app").symlink_to(outside)
        recs = worktree_deps.provision(self.repo, self.wt)
        self.assertEqual(self._by_dir(recs)["app"]["action"], "skipped")
        self.assertEqual(self._by_dir(recs)["app"]["reason"], "path escapes the worktree")
        self.assertFalse((outside / "node_modules").exists())
        self.assertEqual(sorted(p.name for p in outside.iterdir()), ["package-lock.json"])

    def test_dangling_node_modules_symlink_is_skipped(self):
        self._install()
        self._commit_and_add_worktree()
        outside = Path(self._tmp.name) / "nowhere"
        (self.wt / "node_modules").symlink_to(outside)
        (rec,) = worktree_deps.provision(self.repo, self.wt)
        self.assertEqual(rec["action"], "skipped")
        self.assertIn("symlink", rec["reason"])
        self.assertTrue((self.wt / "node_modules").is_symlink())
        self.assertFalse(outside.exists())

    def test_symlinked_lockfile_is_not_followed(self):
        self._install()
        self._commit_and_add_worktree()
        target = Path(self._tmp.name) / "elsewhere-lock"
        target.write_text("lock-v1\n")  # same bytes: only the symlink check can refuse it
        (self.wt / "package-lock.json").unlink()
        (self.wt / "package-lock.json").symlink_to(target)
        (rec,) = worktree_deps.provision(self.repo, self.wt)
        self.assertEqual(rec["action"], "skipped")
        self.assertIn("package-lock.json", rec["reason"])
        self.assertIn("symlink", rec["reason"])
        self.assertFalse((self.wt / "node_modules").exists())

    def test_failed_clone_does_not_delete_through_a_symlink(self):
        self._install()
        self._commit_and_add_worktree()
        victim = Path(self._tmp.name) / "victim"
        _write(victim / "keep.txt", "x\n")

        def boom(src, dst):  # leaves a symlink where the clone should be
            dst.symlink_to(victim)
            raise OSError("boom")

        (rec,) = worktree_deps.provision(self.repo, self.wt, copy=boom)
        self.assertIn("clone failed", rec["reason"])
        self.assertTrue((victim / "keep.txt").is_file())

    def test_provision_worktree_reports_and_never_raises(self):
        self._install()
        self._install("pkg", text="lock-a\n")
        self._commit_and_add_worktree()
        _write(self.wt / "pkg/package-lock.json", "lock-b\n")

        def boom(src, dst):
            raise OSError("no cow here")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            records = worktree_deps.provision_worktree(self.repo, self.root, self.wt, copy=boom)
        self.assertEqual({r["action"] for r in records}, {"skipped"})
        self.assertIn("pkg (package-lock.json differs", err.getvalue())
        self.assertIn("clone failed: no cow here", err.getvalue())

    def test_opt_out(self):
        self._install()
        self._commit_and_add_worktree()
        _write(self.root / "config/project.yaml", "worktree_deps: false\n")
        self.assertEqual(worktree_deps.provision_worktree(self.repo, self.root, self.wt), [])
        self.assertFalse((self.wt / "node_modules").exists())
        _write(self.root / "config/project.yaml", "worktree_deps: true\n")
        (rec,) = worktree_deps.provision_worktree(self.repo, self.root, self.wt)
        self.assertEqual(rec["action"], "cloned")

    def test_ensure_worktree_new_and_reused(self):
        self._install()
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "init")
        task = {"id": "T-01", "title": "x"}
        wt, _ = worker.ensure_worktree(self.repo, self.root, task)
        self.assertTrue((wt / "node_modules/dep/index.js").is_file())
        import shutil
        shutil.rmtree(wt / "node_modules")
        again, _ = worker.ensure_worktree(self.repo, self.root, task)
        self.assertEqual(again, wt)
        self.assertTrue((wt / "node_modules/dep/index.js").is_file())

    def test_group_review_worktree_gets_node_modules(self):
        self._install()
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "init")
        wt = gategroup.build_group_review(self.repo, self.root, "g", [], "main", role="qa")
        self.assertTrue((wt / "node_modules/dep/index.js").is_file())

    def test_group_review_skips_clone_when_a_merged_task_changes_the_lockfile(self):
        self._install()
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "init")
        _git(self.repo, "checkout", "-q", "-b", "task/lock")
        _write(self.repo / "package-lock.json", "lock-v2\n")
        _git(self.repo, "commit", "-qam", "bump")
        _git(self.repo, "checkout", "-q", "main")
        wt = gategroup.build_group_review(self.repo, self.root, "g",
                                          [{"id": "T", "branch": "task/lock"}], "main", role="qa")
        self.assertFalse((wt / "node_modules").exists())


if __name__ == "__main__":
    unittest.main()
