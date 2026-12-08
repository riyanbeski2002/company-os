"""TC2-04: get.sh stops without git, but no longer without python3: the Python
decision is install.sh's."""

import os
import shutil
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "install"))

import deps  # noqa: E402

BASH = shutil.which("bash")


class TestGetShPrereqs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        self.bin = self.base / "bin"
        self.bin.mkdir()
        # git and what it needs; no python3 anywhere on this PATH.
        for tool in ("git", "curl", "grep", "sh", "mkdir", "cat", "rm"):
            found = shutil.which(tool)
            if found:
                (self.bin / tool).symlink_to(found)

    def get(self, *tools_removed):
        for tool in tools_removed:
            (self.bin / tool).unlink()
        return subprocess.run(
            [BASH, str(ROOT / "get.sh")], capture_output=True, text=True,
            stdin=subprocess.DEVNULL, start_new_session=True,
            env={"PATH": str(self.bin), "HOME": str(self.base),
                 "COMPANY_OS_DIR": str(self.base / "checkout"),
                 "COMPANY_OS_REPO": str(self.base / "no-such-repo")})

    def test_a_missing_python3_does_not_stop_get_sh(self):
        r = self.get()
        # It got as far as the clone (which fails: no such repo), not a python3 refusal.
        self.assertNotIn("python3", r.stderr)
        self.assertIn("no-such-repo", r.stderr)

    def test_a_missing_git_is_still_a_hard_stop_with_its_fix(self):
        r = self.get("git")
        self.assertEqual(r.returncode, 1)
        self.assertIn("git is not installed", r.stderr)
        self.assertIn("xcode-select --install", r.stderr)
        self.assertFalse((self.base / "checkout").exists())

    def test_a_missing_curl_is_a_hard_stop_with_the_manifests_words(self):
        r = self.get("curl")
        self.assertEqual(r.returncode, 1)
        self.assertIn(deps.STOP_MESSAGES["curl"], r.stderr)
        self.assertFalse((self.base / "checkout").exists())

    def test_the_git_message_uses_the_manifests_words_too(self):
        self.assertIn(deps.STOP_MESSAGES["git"], self.get("git").stderr)


if __name__ == "__main__":
    unittest.main()
