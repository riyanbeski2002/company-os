"""The PM prompt is loaded into every PM turn, so its size is a recurring cost
(R9). Prose that code now enforces was cut; these pin the budget and that the
verbs the PM still has to know by name survived, and that the deleted
coordination board (F-2) is not advertised any more."""
import unittest
from pathlib import Path

PROMPT = Path(__file__).resolve().parent.parent / "agents" / "company-pm.md"
WORD_BUDGET = 4500


class TestPmPrompt(unittest.TestCase):
    def setUp(self):
        self.text = PROMPT.read_text(encoding="utf-8")

    def test_prompt_stays_within_its_word_budget(self):
        words = len(self.text.split())
        self.assertLessEqual(words, WORD_BUDGET,
                             f"company-pm.md is {words} words; budget {WORD_BUDGET}")

    def test_prompt_still_names_the_verbs_the_pm_drives(self):
        for verb in ("company plan", "staff", "run", "gate-group", "integrate",
                     "status", "escalate", "waive", "lesson"):
            self.assertIn(verb, self.text, f"the PM prompt no longer names {verb!r}")

    def test_prompt_does_not_advertise_the_deleted_board(self):
        self.assertNotIn("company board", self.text)


if __name__ == "__main__":
    unittest.main()
