"""tools/test.sh runs the TUI tests under the machine's tui-venv, as well as the
main suite. Each test runs a copy of the script in a scratch repo holding two
trivial tests (one a TUI test), with a stand-in for the venv's python, so it never recurses into
the real suite.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "test.sh"

PASSING = "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): pass\n"
FAILING = "import unittest\nclass T(unittest.TestCase):\n    def test_bad(self): self.fail('x')\n"
NOTE = "TUI tests were not run"

# What the venv's python is asked: `-c "import textual"` (exit 0 when `has_textual`
# exists), else a unittest run, whose arguments it records and whose exit code is
# the number in `tui_exit`.
FAKE_PYTHON = """#!/bin/sh
here=$(dirname "$0")/..
if [ "$1" = "-c" ]; then [ -e "$here/has_textual" ]; exit; fi
echo "$@" > "$here/ran"
exit $(cat "$here/tui_exit")
"""


class TestSh(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-sh."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.home = self.tmp / "repo", self.tmp / "home"
        (self.repo / "tools").mkdir(parents=True)
        (self.repo / "tests").mkdir()
        shutil.copy(SCRIPT, self.repo / "tools" / "test.sh")
        (self.repo / "tests" / "test_main.py").write_text(PASSING)
        (self.repo / "tests" / "test_tui_x.py").write_text(PASSING)
        (self.home / "tui-venv" / "bin").mkdir(parents=True)

    def venv(self, textual=True, tui_exit=0):
        python = self.home / "tui-venv" / "bin" / "python"
        python.write_text(FAKE_PYTHON)
        python.chmod(0o755)
        if textual:
            (self.home / "tui-venv" / "has_textual").touch()
        (self.home / "tui-venv" / "tui_exit").write_text(str(tui_exit))

    def run_script(self, *args, home=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
        env["COMPANY_HOME"] = str(self.home if home is None else home)
        return subprocess.run(["sh", str(self.repo / "tools" / "test.sh"), *args],
                              env=env, capture_output=True, text=True)

    def ran(self):
        path = self.home / "tui-venv" / "ran"
        return path.read_text().strip() if path.exists() else None

    def test_runs_the_tui_tests_under_the_venv_after_the_main_suite(self):
        self.venv()
        done = self.run_script()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn(NOTE, done.stdout + done.stderr)
        self.assertEqual(self.ran(), '-m unittest discover -q tests -p test_tui_*.py')

    def test_a_tui_failure_fails_the_script(self):
        self.venv(tui_exit=1)
        self.assertEqual(self.run_script().returncode, 1)

    def test_a_main_failure_fails_before_the_tui_tests_run(self):
        self.venv()
        (self.repo / "tests" / "test_bad.py").write_text(FAILING)
        self.assertNotEqual(self.run_script().returncode, 0)
        self.assertIsNone(self.ran())

    def test_no_venv_says_once_that_the_tui_tests_were_not_run(self):
        done = self.run_script(home=self.tmp / "no-such-home")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((done.stdout + done.stderr).count(NOTE), 1)

    def test_a_venv_without_textual_is_the_same_as_none(self):
        self.venv(textual=False)
        done = self.run_script()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((done.stdout + done.stderr).count(NOTE), 1)
        self.assertIsNone(self.ran())

    def test_smoke_never_runs_the_tui_tests(self):
        self.venv()
        # --smoke names its own modules, which the scratch repo does not have.
        self.run_script("--smoke")
        self.assertIsNone(self.ran())


if __name__ == "__main__":
    unittest.main()
