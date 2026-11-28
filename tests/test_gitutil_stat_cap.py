"""A diff too large to embed falls back to --stat, capped at STAT_MAX_FILES
files plus the summary line. Uncapped, a branch carrying merged dependencies
listed every file and alone pushed TA-08's gate packet over budget (27 Nov)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "company"))

import gitutil  # noqa: E402


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
                   cwd=repo, check=True, capture_output=True, env=env)


class StatIsCapped(unittest.TestCase):
    def test_many_files_keep_summary_and_cap(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            git(repo, "init", "-q", "-b", "main")
            (repo / "seed").write_text("x\n")
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "seed")
            git(repo, "checkout", "-qb", "task/big")
            n = gitutil.STAT_MAX_FILES + 25
            for i in range(n):
                (repo / f"f{i:03d}.txt").write_text("line\n" * 400)
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "big")
            out = gitutil.diff_patch_or_stat(repo, "main", "task/big", cap=1000)
            self.assertIsNotNone(out)
            file_lines = [l for l in out.splitlines() if "|" in l]
            self.assertLessEqual(len(file_lines), gitutil.STAT_MAX_FILES)
            self.assertIn(f"{n} files changed", out)
            self.assertIn("full patch too large to embed", out)


if __name__ == "__main__":
    unittest.main()
