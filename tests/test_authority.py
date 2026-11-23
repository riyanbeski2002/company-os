"""RF-11: the authority table (D-9) rendered into Claude Code permissions."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import authority  # noqa: E402
import cli  # noqa: E402
import worker  # noqa: E402

REQUIRED = [
    "Bash(git push:*)", "Bash(gh pr merge:*)", "Bash(vercel deploy:*)",
    "Bash(vercel --prod:*)", "Bash(npm publish:*)", "Bash(gh release create:*)",
    "Bash(gh pr comment:*)", "Bash(gh issue comment:*)",
]


class AuthorityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / ".company"
        (self.root / "config").mkdir(parents=True)

    def _project_file(self, text):
        (self.root / "config" / "authority.yaml").write_text(text, encoding="utf-8")

    def test_plugin_table_has_every_ask_pattern(self):
        self.assertEqual(authority.load(self.root)["ask"], REQUIRED)

    def test_pm_asks_and_worker_denies(self):
        table = authority.load(self.root)
        self.assertEqual(authority.claude_permissions(table, "pm"),
                         {"ask": REQUIRED, "deny": []})
        self.assertEqual(authority.claude_permissions(table, "worker"),
                         {"ask": [], "deny": REQUIRED})

    def test_unknown_audience_is_refused(self):
        with self.assertRaises(ValueError):
            authority.claude_permissions({"ask": []}, "human")

    def test_project_can_add_a_pattern(self):
        self._project_file('tiers:\n  ask:\n    - "Bash(terraform apply:*)"\n')
        ask = authority.load(self.root)["ask"]
        self.assertEqual(ask, REQUIRED + ["Bash(terraform apply:*)"])

    def test_project_cannot_drop_an_entry(self):
        # Omitting entries, listing only one, or emptying the tier changes nothing.
        for text in ('tiers:\n  ask:\n    - "Bash(git push:*)"\n', "tiers:\n  ask: []\n",
                     "tiers: {}\n", ""):
            self._project_file(text)
            self.assertEqual(authority.load(self.root)["ask"], REQUIRED, text)

    def test_a_duplicate_addition_is_not_repeated(self):
        self._project_file('tiers:\n  ask:\n    - "Bash(git push:*)"\n')
        ask = authority.load(self.root)["ask"]
        self.assertEqual(ask.count("Bash(git push:*)"), 1)

    def test_worker_settings_deny_git_push_for_every_role(self):
        wt = self.root.parent / "wt"
        wt.mkdir()
        for role in (None, "backend-engineer", "qa", "company-pm"):
            perms = worker.sandbox_settings(self.root, wt, role)["permissions"]
            self.assertIn("Bash(git push:*)", perms["deny"], role)
            self.assertEqual(perms["ask"], [], role)

    def test_worker_settings_carry_a_project_addition(self):
        self._project_file('tiers:\n  ask:\n    - "Bash(terraform apply:*)"\n')
        wt = self.root.parent / "wt"
        wt.mkdir()
        perms = worker.sandbox_settings(self.root, wt)["permissions"]
        self.assertIn("Bash(terraform apply:*)", perms["deny"])


class AuthorityVerbTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / ".company"
        self.root.mkdir()

    def _run(self, *argv):
        out = io.StringIO()
        env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
        with mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
            cli.main(["--root", str(self.root), "authority", "settings", *argv])
        return cm.exception.code, json.loads(out.getvalue())

    def test_pm_is_the_default_and_asks(self):
        code, out = self._run()
        self.assertEqual(code, 0)
        self.assertEqual(out, {"permissions": {"ask": REQUIRED, "deny": []}})

    def test_worker_audience_denies(self):
        code, out = self._run("--audience", "worker")
        self.assertEqual(code, 0)
        self.assertEqual(out, {"permissions": {"ask": [], "deny": REQUIRED}})

    def test_the_verb_writes_nothing(self):
        before = sorted(self.root.parent.rglob("*"))
        self._run("--audience", "worker")
        self.assertEqual(sorted(self.root.parent.rglob("*")), before)


if __name__ == "__main__":
    unittest.main()
