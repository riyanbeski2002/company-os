"""ESC-025 (Riyan, 22 Nov, option A): .worktreeinclude never hands a worker a
secret file. finos listed .env there, so every task worktree got a copy its
test code could read, even though the guard blocks agents reading it."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "company"))
sys.path.insert(0, str(ROOT / "hooks"))

import pathrules  # noqa: E402
import policy  # noqa: E402
import worker  # noqa: E402


class WorktreeIncludesSkipSecrets(unittest.TestCase):
    def test_secrets_are_skipped_and_plain_config_is_copied(self):
        with tempfile.TemporaryDirectory() as d:
            repo, wt = Path(d) / "repo", Path(d) / "wt"
            (repo / "config").mkdir(parents=True)
            wt.mkdir()
            for name in (".env", ".env.local", "config/app.local.json", "config/id_rsa"):
                (repo / name).write_text("x")
            (repo / ".worktreeinclude").write_text(
                ".env\n.env.local\nconfig/app.local.json\nconfig/id_rsa\n")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                skipped = worker._copy_worktree_includes(repo, wt)
            self.assertEqual(sorted(skipped), [".env", ".env.local", "config/id_rsa"])
            self.assertTrue((wt / "config" / "app.local.json").exists())
            for name in (".env", ".env.local", "config/id_rsa"):
                self.assertFalse((wt / name).exists(), name)
            self.assertIn("ESC-025", err.getvalue())

    def test_guard_and_worktree_setup_agree_on_what_a_secret_is(self):
        self.assertEqual(pathrules.SECRET_GLOBS, policy.SECRET_GLOBS)


if __name__ == "__main__":
    unittest.main()
