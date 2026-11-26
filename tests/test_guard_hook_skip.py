"""W-07: a worker may not skip the repo's git hooks. TA-02 (26 Nov) committed
with --no-verify when the pre-commit suite failed in its sandbox."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "hooks"))

import policy  # noqa: E402

REASON = "skipping the repo's git hooks"

DENIED = (
    "git commit --no-verify -m wip",
    "git commit -n -m wip",
    "git commit -nm wip",
    "git commit -anm wip",
    "git commit -m wip --no-verify",
    "git add -A && git commit --no-verify -m 'x'",
    "cd sub; git commit -n",
    "git -C /x commit --no-verify",
    "git -c core.hooksPath=/dev/null commit -m wip",
    "git -c core.hooksPath= commit -m wip",
    "git -ccore.hooksPath=/dev/null commit",
    "git config core.hooksPath /dev/null",
    "git config --local core.hooksPath .nohooks",
    "git merge --no-verify main",
    "git rebase --no-verify main",
    "git am --no-verify p.patch",
    "/usr/bin/git commit --no-verify",
    "FOO=1 git commit -n",
)

ALLOWED = (
    "git commit -m wip",
    "git commit -am wip",
    "git commit -m 'skip -n tests'",
    "git commit -m \"don't use --no-verify\"",
    "git commit -mn",          # message "n"
    "git commit -m -n",        # message "-n"
    "git commit -F msg.txt",
    "git log -n 5",
    "git merge -n main",       # merge -n is --no-stat
    "git config user.name x",
    "grep -- --no-verify docs/x.md",
    "echo 'git commit --no-verify'",
)


class WorkerSession(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.dict(os.environ, {"COMPANY_TASK": "T-W07-NONE", "COMPANY_ROOT": tmp.name})
        p.start()
        self.addCleanup(p.stop)

    def test_hook_skips_are_denied(self):
        for cmd in DENIED:
            reason = policy.check_command(cmd)
            self.assertIsNotNone(reason, cmd)
            self.assertIn(REASON, reason, cmd)

    def test_ordinary_git_is_allowed(self):
        for cmd in ALLOWED:
            self.assertIsNone(policy.check_command(cmd), cmd)


class OutsideAWorkerSession(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("COMPANY_TASK", None)

    def test_not_restricted(self):
        for cmd in DENIED:
            self.assertIsNone(policy.check_command(cmd), cmd)


if __name__ == "__main__":
    unittest.main()
