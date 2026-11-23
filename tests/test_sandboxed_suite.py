"""ESC-019: integrate and baseline run the project's suite inside a Seatbelt
sandbox, so a suite cannot read the gate key or ~/.ssh, or rewrite .git."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import baseline  # noqa: E402
import integrate  # noqa: E402
import sandboxrun  # noqa: E402
from eventlog import EventLog  # noqa: E402


class TestProfile(unittest.TestCase):
    def test_denies_come_after_the_allows_because_the_last_match_wins(self):
        text = sandboxrun.profile(["/tmp/w"], ["/tmp/dw"], ["/tmp/dr"])
        lines = text.splitlines()
        self.assertEqual(lines[:3], ["(version 1)", "(allow default)", "(deny file-write*)"])
        last_allow = max(i for i, l in enumerate(lines) if l.startswith("(allow file-write*"))
        deny_write = next(i for i, l in enumerate(lines) if l.startswith("(deny file-write* (subpath"))
        deny_read = next(i for i, l in enumerate(lines) if l.startswith("(deny file-read*"))
        self.assertLess(last_allow, deny_write)
        self.assertLess(deny_write, deny_read)

    def test_scratch_and_tempdir_are_writable(self):
        text = sandboxrun.profile([])
        for path in ("/dev", "/private/tmp", "/private/var/folders",
                     os.path.realpath(tempfile.gettempdir())):
            self.assertIn(f'(allow file-write* (subpath "{path}"))', text)

    def test_paths_are_realpathed(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "link"
            link.symlink_to(tmp)
            text = sandboxrun.profile([link], deny_read=[link / "secrets"])
            self.assertIn(f'(subpath "{os.path.realpath(tmp)}")', text)
            self.assertNotIn(str(link), text)

    def test_quote_backslash_and_newline_are_rejected(self):
        for bad in ('/tmp/a"b', "/tmp/a\nb", "/tmp/a\\b"):
            for kwargs in ({"writable": [bad]}, {"writable": [], "deny_write": [bad]},
                           {"writable": [], "deny_read": [bad]}):
                with self.assertRaises(ValueError):
                    sandboxrun.profile(**kwargs)

    def test_a_writable_dir_inside_a_denied_one_stays_writable(self):
        text = sandboxrun.profile(["/x/company/worktrees/wt"], deny_write=["/x/company"])
        allow = '(allow file-write* (subpath "/x/company/worktrees/wt"))'
        self.assertEqual(text.splitlines()[-1], allow)

    def test_wrap(self):
        self.assertEqual(sandboxrun.wrap("echo hi", "P"),
                         ["/usr/bin/sandbox-exec", "-p", "P", "/bin/sh", "-c", "echo hi"])


class TestMode(unittest.TestCase):
    def test_none_when_sandbox_exec_is_absent(self):
        with mock.patch.object(sandboxrun.os.path, "exists", return_value=False):
            self.assertEqual(sandboxrun.mode(), "none")

    def test_outer_when_the_probe_fails(self):
        with mock.patch.object(sandboxrun.os.path, "exists", return_value=True), \
             mock.patch.object(sandboxrun.subprocess, "run",
                               return_value=mock.Mock(returncode=71)):
            self.assertEqual(sandboxrun.mode(), "outer")

    def test_seatbelt_when_the_probe_passes(self):
        with mock.patch.object(sandboxrun.os.path, "exists", return_value=True), \
             mock.patch.object(sandboxrun.subprocess, "run",
                               return_value=mock.Mock(returncode=0)):
            self.assertEqual(sandboxrun.mode(), "seatbelt")


class TestMeasure(unittest.TestCase):
    def test_no_sandbox_runs_the_command_as_before(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(sandboxrun, "wrap") as wrap:
            result = baseline.measure(Path(tmp), "echo hi; exit 3")
        wrap.assert_not_called()
        self.assertEqual(result["exit_code"], 3)
        self.assertIn("hi", result["output_tail"])

    def test_a_profile_runs_the_wrapped_command(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(baseline.sandboxrun, "wrap",
                               return_value=["/bin/sh", "-c", "echo wrapped"]) as wrap:
            result = baseline.measure(Path(tmp), "true", sandbox="PROFILE")
        wrap.assert_called_once_with("true", "PROFILE")
        self.assertIn("wrapped", result["output_tail"])


class TestSuiteSandbox(unittest.TestCase):
    def test_seatbelt_profile_confines_the_suite(self):
        with mock.patch.object(sandboxrun, "mode", return_value="seatbelt"):
            found, text = sandboxrun.suite_sandbox(Path("/r/wt"), Path("/r"), Path("/r/.company"))
        self.assertEqual(found, "seatbelt")
        self.assertIn('(deny file-write* (subpath "/r/.git"))', text)
        self.assertIn('(deny file-write* (subpath "/r/.company"))', text)
        self.assertIn('(deny file-read* (subpath "/r/.company/secrets"))', text)
        for rel in (".ssh", ".aws", ".gnupg", ".config/gh"):
            self.assertIn(f'(deny file-read* (subpath "{os.path.realpath(Path.home() / rel)}"))', text)

    def test_outer_runs_bare(self):
        with mock.patch.object(sandboxrun, "mode", return_value="outer"):
            self.assertEqual(sandboxrun.suite_sandbox(Path("/r"), Path("/r"), Path("/r/.company")),
                             ("outer", None))

    def test_none_is_refused_unless_opted_in(self):
        args = (Path("/r"), Path("/r"), Path("/r/.company"))
        with mock.patch.object(sandboxrun, "mode", return_value="none"):
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop(sandboxrun.ALLOW_ENV, None)
                with self.assertRaises(sandboxrun.SandboxUnavailable):
                    sandboxrun.suite_sandbox(*args)
            with mock.patch.dict(os.environ, {sandboxrun.ALLOW_ENV: "1"}):
                self.assertEqual(sandboxrun.suite_sandbox(*args), ("none", None))


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                   check=True, capture_output=True, text=True)


class TestIntegrateSandbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.root = self.repo / ".company"
        (self.root / "events").mkdir(parents=True)
        _git(self.repo, "init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text(".company/\n")
        (self.repo / "api").mkdir()
        (self.repo / "api" / "app.py").write_text("orig\n")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-qm", "init")
        _git(self.repo, "checkout", "-qb", "task/1-x")
        (self.repo / "api" / "app.py").write_text("changed\n")
        _git(self.repo, "commit", "-qam", "change")
        _git(self.repo, "checkout", "-q", "main")
        self.task = {"id": "T-1", "project": "p", "branch": "task/1-x",
                     "owned_globs": ["api/**"], "forbidden_globs": []}

    def tearDown(self):
        self.tmp.cleanup()

    def _events(self, name):
        return [e for e in EventLog(self.root).read() if e["event"] == name]

    def test_refuses_when_there_is_no_sandbox(self):
        with mock.patch.object(sandboxrun, "mode", return_value="none"), \
             mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(sandboxrun.ALLOW_ENV, None)
            result = integrate.integrate(self.repo, self.root, self.task, "true")
        self.assertFalse(result["merged"])
        self.assertEqual(result["reason"], "test sandbox unavailable")
        self.assertEqual(self._events("TASK_BLOCKED")[-1]["data"]["reason"],
                         "test sandbox unavailable")
        self.assertFalse(self._events("TEST_RUN"))
        self.assertFalse(self._events("MERGED"))

    def test_opt_in_runs_unsandboxed_and_records_the_mode(self):
        with mock.patch.object(sandboxrun, "mode", return_value="none"), \
             mock.patch.dict(os.environ, {sandboxrun.ALLOW_ENV: "1"}):
            result = integrate.integrate(self.repo, self.root, self.task, "true")
        self.assertTrue(result["merged"], result)
        self.assertEqual(self._events("TEST_RUN")[-1]["data"]["sandbox"], "none")

    def test_outer_runs_bare_and_records_the_mode(self):
        with mock.patch.object(sandboxrun, "mode", return_value="outer"):
            result = integrate.integrate(self.repo, self.root, self.task, "true")
        self.assertTrue(result["merged"], result)
        self.assertEqual(self._events("TEST_RUN")[-1]["data"]["sandbox"], "outer")

    def test_baseline_record_refuses_without_a_sandbox(self):
        with mock.patch.object(sandboxrun, "mode", return_value="none"), \
             mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(sandboxrun.ALLOW_ENV, None)
            with self.assertRaises(baseline.BaselineSandboxUnavailable):
                baseline.record(self.root, self.repo, project="p", verify="true")
        self.assertFalse(self._events("BASELINE_RECORDED"))

    def test_baseline_record_notes_the_mode(self):
        with mock.patch.object(sandboxrun, "mode", return_value="outer"):
            result = baseline.record(self.root, self.repo, project="p", verify="true")
        self.assertEqual(result["sandbox"], "outer")
        self.assertEqual(self._events("BASELINE_RECORDED")[-1]["data"]["sandbox"], "outer")


@unittest.skipUnless(sandboxrun.mode() == "seatbelt", "needs a usable sandbox-exec")
class TestSeatbeltConfinement(unittest.TestCase):
    def test_reads_and_writes_are_confined(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(os.path.realpath(tmp))
            writable, no_write, no_read = tmp / "w", tmp / "dw", tmp / "dr"
            for d in (writable, no_write, no_read):
                d.mkdir()
            (no_read / "gate.key").write_text("secret\n")
            text = sandboxrun.profile([writable], [no_write], [no_read])

            def run(cmd):
                return subprocess.run(sandboxrun.wrap(cmd, text), capture_output=True, text=True)

            read = run(f"cat '{no_read / 'gate.key'}'")
            self.assertNotEqual(read.returncode, 0)
            self.assertNotIn("secret", read.stdout)
            self.assertEqual(run(f"echo ok > '{writable / 'f'}'").returncode, 0)
            self.assertEqual((writable / "f").read_text(), "ok\n")
            self.assertNotEqual(run(f"echo no > '{no_write / 'f'}'").returncode, 0)
            self.assertFalse((no_write / "f").exists())


if __name__ == "__main__":
    unittest.main()
