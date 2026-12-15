"""`company portfolio` text mode: a repo's folder name and its error text come
from the machine registry and a repo's own files, so control characters in
them must not reach the terminal."""

import contextlib
import io
import sys
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

import portfolio  # noqa: E402
from verbs import portfolio as verb  # noqa: E402

ROW = {"name": "evil\x1b[2Jrepo", "error": "bad\x07log‮line", "counts_by_state": {},
       "blocking_escalations": 0, "open_escalations": 0, "running_workers": 0,
       "settled_spend_today": 0.0, "last_activity": None}


class TextMode(unittest.TestCase):
    def run_verb(self, row) -> str:
        out = io.StringIO()
        with mock.patch.object(verb.portfolio, "portfolio", return_value=[row]), \
                mock.patch.object(verb.recent, "Recents"), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            verb.cmd_portfolio(Namespace(json=False))
        return out.getvalue()

    def test_control_characters_never_reach_the_terminal(self):
        text = self.run_verb(ROW)
        for ch in ("\x1b", "\x07", "‮"):
            self.assertNotIn(ch, text)
        self.assertIn("evil\\x1b[2Jrepo", text)
        self.assertIn("bad\\x07log\\u202eline", text)

    def test_an_ordinary_row_is_unchanged(self):
        text = self.run_verb({**ROW, "name": "my-repo", "error": None,
                              "counts_by_state": {"DONE": 2}})
        self.assertTrue(text.startswith(f"{'my-repo':24} DONE=2  esc 0/0"))


if __name__ == "__main__":
    unittest.main()
