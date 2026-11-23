"""A worker may not create a symlink that leaves its worktree (RF-23): a link
from <worktree>/node_modules to the main checkout's would let a later install
purge the main checkout's packages."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "hooks"))

import policy  # noqa: E402

REASON = "symlink leaving the worktree"

DENIED = (
    "ln -s /Users/x/main/node_modules node_modules",
    "ln -sf /abs/node_modules node_modules",
    "ln -sfn /abs/node_modules node_modules",
    "ln -fs /abs/node_modules node_modules",
    "ln -s -f /abs/node_modules node_modules",
    "ln --symbolic /abs/node_modules node_modules",
    "ln -s ~/proj/node_modules node_modules",
    "ln -s ../main/node_modules node_modules",
    "ln -s sub/../../x link",
    "ln -s .. link",
    'ln -s "/abs/node_modules" node_modules',
    "ln -s /abs/node_modules",
    "ln -s -t dir /abs/node_modules",
    "cd app && ln -sf /abs/node_modules node_modules",
    "pnpm i || ln -s /abs/node_modules node_modules",
    "true | ln -s /abs/node_modules node_modules",
    "(ln -s /abs/node_modules node_modules)",
    "if true; then ln -s /abs/node_modules node_modules; fi",
    "FOO=1 ln -s /abs/node_modules node_modules",
    "/bin/ln -s /abs/node_modules node_modules",
    "sudo ln -s /abs/node_modules node_modules",
    "bash -c 'ln -s /abs/node_modules node_modules'",
    "cp -s /abs/node_modules node_modules",
    "cp --symbolic-link /abs/node_modules node_modules",
    "cp -rs /abs/node_modules node_modules",
    "python3 -c \"import os; os.symlink('/abs/node_modules', 'node_modules')\"",
    "python -c 'import os; os.symlink(\"/abs/venv\", \".venv\")'",
    "python3 -c \"import os; os.symlink('~/venv', '.venv')\"",
    "python3 -c \"from pathlib import Path; Path('l').symlink_to('/abs/x')\"",
    "node -e \"require('fs').symlinkSync('/abs/node_modules', 'node_modules')\"",
    "node -e \"fs.symlink('/abs/node_modules', 'node_modules', () => {})\"",
)

ALLOWED = (
    "ln -s ./dist/cli.js bin/cli",
    "ln -s sub/file link",
    "ln -sf sub/file link",
    "ln -s node_modules/.bin/tsc bin/tsc",
    "ln -s ..foo link",
    "ln file hardlink",
    "ln /abs/file hardlink",
    "ls -s /abs/dir",
    "cp /abs/file here",
    "cp -r sub other",
    "python3 -c \"import os; os.symlink('sub/file', 'link')\"",
    "python3 -c \"print('/abs/path')\"",
    "node -e \"require('fs').symlinkSync('./dist/cli.js', 'bin/cli')\"",
    "node -e \"console.log('/abs')\"",
    "bash -c 'ln -s sub/file link'",
    # quoted text is not a command
    "grep 'ln -s /x' README.md",
    'grep -rn "ln -s /abs/node_modules" docs',
    "echo 'ln -s /x y'",
    'git commit -m "ban ln -s /x links"',
    "git commit -m 'never ln -sf ../main/node_modules node_modules'",
    "echo ln -s /x y",
)


class WorkerSession(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"COMPANY_TASK": "T-RF23-NONE",
                                               "COMPANY_ROOT": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_escaping_symlinks_are_denied(self):
        for cmd in DENIED:
            reason = policy.check_command(cmd)
            self.assertIsNotNone(reason, cmd)
            self.assertIn(REASON, reason, cmd)
            self.assertIn("report blocked", reason, cmd)

    def test_in_tree_links_and_quoted_text_are_allowed(self):
        for cmd in ALLOWED:
            self.assertIsNone(policy.check_command(cmd), cmd)

    def test_unbalanced_quote_is_still_judged(self):
        self.assertIsNotNone(policy.check_command("ln -s /abs/x it's"))


class OutsideAWorkerSession(unittest.TestCase):
    """The PM is not restricted."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("COMPANY_TASK", None)

    def test_every_symlink_command_is_allowed(self):
        for cmd in DENIED + ALLOWED:
            self.assertIsNone(policy.check_command(cmd), cmd)


class AgentPrompts(unittest.TestCase):
    def test_engineers_are_told_not_to_symlink_out(self):
        for name in ("backend-engineer", "frontend-engineer"):
            text = (ROOT / "agents" / f"{name}.md").read_text(encoding="utf-8")
            self.assertIn("Never symlink `node_modules`", text, name)
            self.assertIn("report blocked with the exact failing command", text, name)


if __name__ == "__main__":
    unittest.main()
