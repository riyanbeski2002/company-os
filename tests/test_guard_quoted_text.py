"""W-60: the force-push and secret-read rules judged the whole command line,
so text quoted as an argument (a commit message, a `company run --why` note
describing what a probe tried) was blocked as if it ran. 27 Nov: three PM
launches and three worker commands. Text that the shell would execute still
counts."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "hooks"))

import policy  # noqa: E402

ENV = ".e" + "nv"  # keep this file's own text out of the guard's way

BLOCKED = (
    "git push --force origin main",
    "git push origin :old-branch",
    "git push --delete origin tag1",
    "cd x && git push -f",
    f"cat {ENV}",
    f'cat "{ENV}"',
    f"cat '{ENV}'",
    f"head -5 config/{ENV}.local",
    f'bash -c "cat {ENV}"',
    f"sh -c 'git push --force'",
    f'eval "cat {ENV}"',
    f'echo "$(cat {ENV})"',
    f'echo "`cat {ENV}`"',
    f'echo "cat {ENV}" | sh',
    f"echo 'git push --force' | bash",
    f'python3 -c "import os; os.system(\'cat {ENV}\')"',
    f'ssh host "cat {ENV}"',
    f'sudo cat {ENV}',
    f'x=1 cat {ENV}',
)

ALLOWED = (
    'git commit -m "never git push --force to main"',
    f"git commit -m 'stop printing {ENV} with cat {ENV}'",
    'company run TA-01 --role backend-engineer --why "the probe tried git push --force and was refused"',
    f'company run TA-01 --why "the model ran cat {ENV} through the shell"',
    f"echo 'cat {ENV} is blocked'",
    f'grep -rn "cat {ENV}" docs',
    'git log --grep "push --force"',
)


class QuotedTextIsNotACommand(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("COMPANY_TASK", None)
        os.environ["COMPANY_ROOT"] = str(ROOT / "tests" / "fixtures" / "no-such-root")

    def test_real_commands_still_blocked(self):
        for cmd in BLOCKED:
            with mock.patch.object(policy, "_record_command"):
                self.assertIsNotNone(policy.check_command(cmd), cmd)

    def test_quoted_mentions_are_allowed(self):
        for cmd in ALLOWED:
            with mock.patch.object(policy, "_record_command"):
                self.assertIsNone(policy.check_command(cmd), cmd)


if __name__ == "__main__":
    unittest.main()
