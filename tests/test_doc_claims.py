"""Docs that state a checkable fact are checked against the thing they describe.

RF-07 corrected docs that had drifted: advisors "ran unprompted" (they run on
demand via `company advise`), the README listed an Escalation CLI as unbuilt
after `company escalate` shipped, and its role count was stale. A claim that
only lives in prose comes back; a claim pinned to a computed value does not.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADVISORS = ["cfo-advisor", "ciso-advisor", "coo-advisor", "cto-advisor"]


def description(role: str) -> str:
    text = (ROOT / "agents" / f"{role}.md").read_text(encoding="utf-8")
    for line in text.split("---", 2)[1].splitlines():
        if line.startswith("description:"):
            return line.partition(":")[2].strip()
    return ""


class TestDocClaims(unittest.TestCase):
    def test_no_advisor_description_says_unprompted(self):
        for role in ADVISORS:
            desc = description(role)
            self.assertTrue(desc, f"{role} has no description")
            self.assertNotIn("unprompted", desc.lower(), role)
            self.assertIn("company advise", desc, role)

    def test_readme_does_not_list_built_features_as_not_built(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        not_built = readme.split("## Not built yet", 1)[1].split("\n## ", 1)[0]
        self.assertNotIn("Escalation CLI", not_built)
        self.assertNotIn("Tier-1 as true subagents", not_built)

    def test_readme_layout_counts_match_the_tree(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        roles = re.search(r"^agents/\s+(\d+) roles", readme, re.M)
        self.assertTrue(roles, "README Layout states no role count")
        self.assertEqual(int(roles.group(1)),
                         len(list((ROOT / "agents").glob("*.md"))))
        hooks = re.search(r"^hooks/\s+(\d+) scripts", readme, re.M)
        self.assertTrue(hooks, "README Layout states no hook script count")
        self.assertEqual(int(hooks.group(1)),
                         len(list((ROOT / "hooks").glob("*.py"))))


if __name__ == "__main__":
    unittest.main()
