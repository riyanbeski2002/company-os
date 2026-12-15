"""Setup reports a silent vendor download's progress, so it does not look hung."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "install"))
sys.path.insert(0, str(ROOT / "tools" / "company"))

import setup  # noqa: E402
from engines import claude  # noqa: E402


class DownloadProgress(unittest.TestCase):
    def test_reports_the_growing_download_then_stops(self):
        lines = []
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with setup.download_progress(folder, every=0.05,
                                         out=lambda s, **_: lines.append(s)):
                (folder / "claude-x").write_bytes(b"\0" * 3_000_000)
                time.sleep(0.3)
            seen = len(lines)
            time.sleep(0.2)
        self.assertTrue(any("downloading: 3 MB so far" in s for s in lines), lines)
        self.assertEqual(len(lines), seen, "kept printing after the command finished")

    def test_silent_while_nothing_has_arrived_and_without_a_folder(self):
        lines = []
        with tempfile.TemporaryDirectory() as tmp:
            with setup.download_progress(Path(tmp), every=0.05,
                                         out=lambda s, **_: lines.append(s)):
                time.sleep(0.2)
        with setup.download_progress(None, every=0.05, out=lambda s, **_: lines.append(s)):
            time.sleep(0.1)
        self.assertEqual(lines, [])

    def test_watches_the_folder_the_vendor_installer_downloads_into(self):
        self.assertEqual(claude.download_dir(Path("/h")), Path("/h/.claude/downloads"))


if __name__ == "__main__":
    unittest.main()
