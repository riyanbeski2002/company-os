"""TA-08: LICENSE is the vendored PolyForm Noncommercial text, its first line is
the one place the licence's name comes from, and no release may be built while
the commercial contact is still the placeholder (ESC-031)."""

import contextlib
import hashlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "install"))

import setup  # noqa: E402

VENDORED = ROOT / "docs" / "terminal-app" / "vendor" / "PolyForm-Noncommercial-1.0.0.md"
SHA256 = "c0ea4a896d2c8c394b29f9427589996db826cd501c512279ff0ed3ef48fabbe5"
NAME = "PolyForm Noncommercial License 1.0.0"


def ships(env) -> bool:
    """Whether this run guards something users get: get.sh clones main, so CI
    on main (.github/workflows/tests.yml), on a PR into it, or on a tag does,
    as does RELEASE_BUILD=1. A developer's or a user's own run does not."""
    ref = env.get("GITHUB_REF", "")
    return (env.get("RELEASE_BUILD") == "1" or env.get("GITHUB_BASE_REF") == "main"
            or ref == "refs/heads/main" or ref.startswith("refs/tags/"))


class TestLicense(unittest.TestCase):
    def test_license_starts_with_the_vendored_official_bytes(self):
        vendored = VENDORED.read_bytes()
        self.assertEqual(hashlib.sha256(vendored).hexdigest(), SHA256)
        license_bytes = (ROOT / "LICENSE").read_bytes()
        self.assertTrue(license_bytes.startswith(vendored))
        self.assertTrue(license_bytes[len(vendored):].startswith(
            b"\n---\n\nRequired Notice: Copyright (c) 2026 Riyan\n"))

    def test_name_comes_from_the_first_line(self):
        self.assertEqual(setup.license_name(), NAME)

    def test_contact_line_is_present(self):
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("\nCommercial licence: available on request from ", text)
        self.assertTrue(setup.licence_contact())

    def test_the_name_is_hard_coded_nowhere_in_the_installer(self):
        for path in [*(ROOT / "tools").rglob("*.py"), *(ROOT / "tools").rglob("*.txt"),
                     ROOT / "install.sh", ROOT / "get.sh"]:
            self.assertNotIn("PolyForm", path.read_text(encoding="utf-8"), path)

    def test_readme_states_the_licence_and_the_terms_as_shown(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.split("## Licence\n", 1)[1]
        for phrase in ("non-commercial", "commercial licence", "no warranty", "liability",
                       "](LICENSE)"):
            self.assertIn(phrase, section)
        self.assertNotIn("All Rights Reserved", readme)
        self.assertIn(setup.terms_text(), readme)
        self.assertIn((ROOT / "tools" / "company" / "notices" / "free-tier.txt")
                      .read_text(encoding="utf-8"), readme)


class TestReleaseRefusal(unittest.TestCase):
    def license_with(self, body: str) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "LICENSE"
        path.write_text(body, encoding="utf-8")
        patch = mock.patch.object(setup, "LICENSE_PATH", path)
        patch.start()
        self.addCleanup(patch.stop)

    def release_check(self) -> int:
        with contextlib.redirect_stdout(io.StringIO()):
            return setup.main(["--release-check"])

    def test_placeholder_refuses_a_release(self):
        self.license_with(f"# X\n\nCommercial licence: available on request from "
                          f"{setup.CONTACT_PLACEHOLDER}\n")
        self.assertIn(setup.CONTACT_PLACEHOLDER, setup.release_problems()[0])
        self.assertEqual(self.release_check(), 1)

    def test_a_missing_contact_refuses_a_release(self):
        self.license_with("# X\n")
        self.assertEqual(self.release_check(), 1)

    def test_a_decided_contact_releases(self):
        self.license_with("# X\n\nCommercial licence: available on request from "
                          "licensing@example.com\n")
        self.assertEqual(setup.release_problems(), [])
        self.assertEqual(self.release_check(), 0)

    def test_the_shipped_license_is_refused_exactly_while_it_holds_the_placeholder(self):
        held = setup.CONTACT_PLACEHOLDER in (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertEqual(self.release_check(), 1 if held else 0)

    @unittest.skipUnless(ships(os.environ),
                         "only what ships (main, a PR to it, a tag, RELEASE_BUILD=1) "
                         "must be releasable")
    def test_release_build_is_releasable(self):
        self.assertEqual(setup.release_problems(), [])

    def test_ci_on_main_prs_to_it_and_tags_counts_as_shipping(self):
        for env in ({"RELEASE_BUILD": "1"}, {"GITHUB_REF": "refs/heads/main"},
                    {"GITHUB_REF": "refs/tags/v1"}, {"GITHUB_BASE_REF": "main"}):
            self.assertTrue(ships(env), env)
        for env in ({}, {"GITHUB_REF": "refs/pull/1/merge", "GITHUB_BASE_REF": "dev"},
                    {"GITHUB_REF": "refs/heads/task/ta-08"}):
            self.assertFalse(ships(env), env)

    def test_get_sh_looks_for_the_same_placeholder(self):
        self.assertIn(setup.CONTACT_PLACEHOLDER,
                      (ROOT / "get.sh").read_text(encoding="utf-8"))

    def test_a_license_without_a_title_line_is_named(self):
        self.license_with("PolyForm\n")
        with self.assertRaisesRegex(setup.SetupError, "LICENSE"):
            setup.license_name()


if __name__ == "__main__":
    unittest.main()
