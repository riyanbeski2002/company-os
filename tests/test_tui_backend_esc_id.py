"""The terminal app's resolve builds an argv for `company resolve <id>`: an id
that is not an ESC-<n> id (one starting with '-' would parse as an option) is
refused, and nothing is built."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "company"))

from tui import backend  # noqa: E402


class ResolveEscId(unittest.TestCase):
    def company(self):
        return backend.CompanyCLI(Path.cwd(), run=mock.Mock())

    def test_an_id_that_would_parse_as_an_option_is_refused(self):
        for bad in ("--project", "-h", "--resolution=x", "ESC-1 --actor x", "", "esc-001",
                    "ESC-", "ESC-1\n"):
            with self.subTest(bad):
                action = self.company().resolve(bad, "yes")
                self.assertNotIn("argv", action)
                self.assertIn("not an ESC-<n>", action["refusal"])

    def test_refused_with_a_repo_too(self):
        action = self.company().resolve("--project", "yes", repo=Path.cwd())
        self.assertNotIn("argv", action)

    def test_an_escalation_id_still_builds_its_argv(self):
        action = self.company().resolve("ESC-014", "yes")
        self.assertEqual(action["argv"], ["resolve", "ESC-014", "--resolution", "yes"])


if __name__ == "__main__":
    unittest.main()
