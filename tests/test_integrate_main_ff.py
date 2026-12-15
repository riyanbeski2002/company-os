"""W-74, Phase A (28 Nov): main moved past an older integration branch (a doc
commit, a hotfix), and a task branch cut from the new main was refused for
main's own files, which against the stale integration look like its change.
`company integrate` now fast-forwards integration to main first."""

import contextlib
import io
import json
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


class TestIntegrateFastForwardsToMain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.root = self.repo / ".company"
        (self.root / "events").mkdir(parents=True)
        self.log = EventLog(self.root)
        _git(self.repo, "init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text(".company/\n")
        (self.repo / "api").mkdir()
        (self.repo / "api" / "app.py").write_text("orig\n")
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "notes.md").write_text("v1\n")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-qm", "init")
        # integration exists at the old main, as after an earlier merge.
        _git(self.repo, "branch", "integration")

    def tearDown(self):
        self.tmp.cleanup()

    def _main_commit(self, rel, text):
        (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / rel).write_text(text)
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", f"main: {rel}")

    def _task_branch(self, rel="api/app.py", text="work\n"):
        """A task branch cut from the CURRENT main, one commit touching `rel`."""
        _git(self.repo, "checkout", "-qb", "task/1-x")
        (self.repo / rel).write_text(text)
        _git(self.repo, "commit", "-qam", "work")
        tip = _git(self.repo, "rev-parse", "HEAD")
        _git(self.repo, "checkout", "-q", "main")
        self.log.append(make_event(event="TASK_CREATED", actor="pm", project="p", task="T-1",
                                   data={"title": "x", "owner": "be-1", "branch": "task/1-x",
                                         "owned_globs": ["api/**"], "gates": []}),
                        finalize=gatesig.pm_signer(self.root))
        self.log.append(make_event(event="IMPLEMENTATION_READY", actor="be-1", project="p",
                                   task="T-1", evidence={"commit": tip}))
        self.log.append(make_event(event="TEST_RUN", actor="be-1", project="p", task="T-1",
                                   data={"exit_code": 0}, evidence={"log": "t"}))
        return tip

    def _integrate(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.cmd_integrate(Args(root=str(self.root), task="T-1"))
        [result] = json.loads(out.getvalue())["results"]
        return result

    def test_a_branch_past_an_older_integration_is_not_refused_for_mains_files(self):
        self._main_commit("docs/notes.md", "v2\n")  # main moves; integration does not
        tip = self._task_branch()
        result = self._integrate()
        self.assertTrue(result["merged"], result)
        self.assertEqual(result["integration_vs_main"], "fast-forwarded")
        _git(self.repo, "merge-base", "--is-ancestor", "main", "integration")
        _git(self.repo, "merge-base", "--is-ancestor", tip, "integration")

    def test_the_same_scenario_was_refused_without_the_fast_forward(self):
        """The bug itself: against the stale integration, main's own file is
        part of what the task appears to change."""
        self._main_commit("docs/notes.md", "v2\n")
        self._task_branch()
        wt = integrate.ensure_integration_worktree(self.repo, self.root)
        self.assertIn("docs/notes.md", integrate.paths_the_merge_changes(self.repo, "task/1-x", cwd=wt))
        integrate.bring_integration_up_to_main(self.repo, wt)
        self.assertEqual(integrate.paths_the_merge_changes(self.repo, "task/1-x", cwd=wt),
                         ["api/app.py"])

    def test_a_task_that_really_changes_a_file_outside_its_globs_is_still_refused(self):
        self._main_commit("docs/notes.md", "v2\n")
        self._task_branch(rel="docs/notes.md", text="mine\n")
        result = self._integrate()
        self.assertFalse(result["merged"], result)
        self.assertEqual(result["reason"], "diff outside owned globs")
        self.assertEqual([d["path"] for d in result["detail"]], ["docs/notes.md"])

    def test_integration_already_at_main_is_left_alone(self):
        self._task_branch()
        result = self._integrate()
        self.assertTrue(result["merged"], result)
        self.assertEqual(result["integration_vs_main"], "current")

    def test_a_diverged_integration_is_unchanged_and_the_result_says_so(self):
        # integration holds a merge main lacks, and main holds a commit integration lacks.
        _git(self.repo, "checkout", "-q", "integration")
        self._main_commit("api/other.py", "only on integration\n")
        _git(self.repo, "checkout", "-q", "main")
        self._main_commit("docs/notes.md", "v2\n")
        before = _git(self.repo, "rev-parse", "integration")
        self._task_branch()
        result = self._integrate()
        self.assertEqual(result["integration_vs_main"], "diverged")
        # Behaviour as before W-74: nothing is moved, and with integration
        # behind on main's file the task is still judged against it.
        self.assertFalse(result["merged"], result)
        self.assertEqual(result["reason"], "diff outside owned globs")
        self.assertEqual(_git(self.repo, "rev-parse", "integration"), before)


if __name__ == "__main__":
    unittest.main()
