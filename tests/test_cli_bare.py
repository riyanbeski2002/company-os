"""TC2-02: a bare `company`. On a terminal with Textual it opens the app; on a
terminal without, it prints the usage and the line that installs Textual; with
a pipe on either end (workers, scripts, CI) it prints the usage and exits 2, as
it did before. Nothing launches: the app is a recorded call."""

import contextlib
import io
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))
sys.path.insert(0, str(ROOT / "tools" / "install"))

import cli  # noqa: E402
import pyvenv  # noqa: E402
from verbs import tui as tui_verb  # noqa: E402


def plain(text):
    """Python 3.14's argparse colours its output when FORCE_COLOR is set."""
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class Tty(io.StringIO):
    def isatty(self):
        return True


class Bare(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home"
        env = mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        self.opened = mock.Mock()
        for name, value in (("cmd_tui", self.opened), ("textual_version", lambda: "8.2.8"),
                            ("find_venv", lambda: {"ready": False})):
            patch = mock.patch.object(tui_verb, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def company(self, argv, stdin, stdout):
        err = io.StringIO()
        with mock.patch.object(sys, "stdin", stdin), contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stopped:
            cli.main(argv)
        return stopped.exception.code, plain(err.getvalue())

    def assert_usage(self, err):
        self.assertTrue(err.startswith("usage: company "), err)
        self.assertIn("the following arguments are required: cmd", err)

    def test_on_a_terminal_with_textual_it_opens_the_app(self):
        code, err = self.company([], Tty(), Tty())
        self.assertEqual((code, err), (0, ""))
        (args,), _ = self.opened.call_args
        self.assertEqual((args.root, args.check), (None, False))
        self.opened.assert_called_once()

    def test_not_a_terminal_prints_the_usage_and_exits_2(self):
        for name, stdin, stdout in (("stdin", io.StringIO(), Tty()),
                                    ("stdout", Tty(), io.StringIO()),
                                    ("both", io.StringIO(), io.StringIO()),
                                    ("no stdin", None, Tty())):
            with self.subTest(name):
                code, err = self.company([], stdin, stdout)
                self.assertEqual(code, 2)
                self.assert_usage(err)
                self.assertNotIn("Textual", err)
        self.opened.assert_not_called()

    def test_a_terminal_without_textual_gets_usage_and_the_install_line(self):
        out = Tty()
        with mock.patch.object(tui_verb, "textual_version", lambda: None):
            code, err = self.company([], Tty(), out)
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("usage: company "), err)
        want = " && ".join(map(shlex.join, pyvenv.commands("missing")))
        lines = err.rstrip().splitlines()
        self.assertEqual(lines[-1], f"the app needs Textual: {want}")
        self.assertIn(str(self.home / "venv"), want)
        self.assertEqual(out.getvalue(), "")
        self.opened.assert_not_called()

    def test_a_foreign_directory_at_the_venv_path_is_named_not_pip_installed_into(self):
        (self.home / "venv").mkdir(parents=True)
        with mock.patch.object(tui_verb, "textual_version", lambda: None):
            _, err = self.company([], Tty(), Tty())
        self.assertIn("is not a venv: move it aside", err.splitlines()[-1])
        self.assertNotIn("pip", err.splitlines()[-1])

    def test_textual_in_the_private_venv_opens_the_app_through_it(self):
        with mock.patch.object(tui_verb, "textual_version", lambda: None), \
                mock.patch.object(tui_verb, "find_venv", lambda: {"ready": True}):
            self.assertEqual(self.company([], Tty(), Tty())[0], 0)
        self.opened.assert_called_once()

    def test_any_argument_is_never_bare(self):
        with mock.patch.object(tui_verb, "bare") as bare:
            self.company(["status", "--nonsense"], Tty(), Tty())
        bare.assert_not_called()


class Piped(unittest.TestCase):
    def test_the_real_cli_with_no_terminal_exits_2_with_the_usage(self):
        result = subprocess.run([sys.executable, str(ROOT / "tools" / "company" / "cli.py")],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                cwd=ROOT)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        stderr = plain(result.stderr)
        self.assertTrue(stderr.startswith("usage: company "))
        self.assertTrue(stderr.rstrip().endswith("the following arguments are required: cmd"))


if __name__ == "__main__":
    unittest.main()
