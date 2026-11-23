"""The capability index is generated, so it goes stale the moment a first-party
skill is added or its frontmatter edited without rebuilding. `ae-builder` sat
unfindable that way. These tests fail when that happens, and pin the CLI
contract of tools/build_capability_index.py (--help and --check never write)."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_capability_index as bci  # noqa: E402

SCRIPT = ROOT / "tools" / "build_capability_index.py"
INDEX = ROOT / "config" / "capability-index.yaml"
COMPANY_INDEX = ROOT / ".company" / "config" / "capability-index.yaml"


def run_script(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args],
                          capture_output=True, text=True, cwd=ROOT)


class TestIndexIsFresh(unittest.TestCase):
    def test_every_first_party_skill_is_indexed_with_its_frontmatter(self):
        units = {u["unit_id"]: u for u in yaml.safe_load(INDEX.read_text())["units"]}
        skills = bci.load_first_party_skill_entries()
        self.assertTrue(skills, "registry lists no first-party skills")
        for id_ in skills:
            with self.subTest(skill=id_):
                self.assertIn(id_, units, f"skills/{id_} is not in the index; "
                              "run tools/build_capability_index.py --first-party-only")
                fm = bci.parse_frontmatter(ROOT / "skills" / id_ / "SKILL.md")
                self.assertEqual(units[id_]["name"], fm.get("name", id_))
                self.assertEqual(units[id_]["description"], fm.get("description"))

    def test_both_index_copies_are_byte_identical(self):
        self.assertEqual(INDEX.read_bytes(), COMPANY_INDEX.read_bytes())


class TestBuildCapabilityIndexCli(unittest.TestCase):
    def test_help_writes_nothing(self):
        before = INDEX.read_bytes()
        r = run_script("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("--check", r.stdout)
        self.assertEqual(INDEX.read_bytes(), before)

    def test_check_exits_0_on_a_matching_output_and_1_on_a_modified_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "index.yaml"
            out.write_bytes(INDEX.read_bytes())
            before = INDEX.read_bytes()

            r = run_script("--check", "--first-party-only", "--output", str(out))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

            # Drop a first-party unit: --check must name it and leave the file alone.
            index = yaml.safe_load(out.read_text())
            index["units"] = [u for u in index["units"] if u["unit_id"] != "ae-builder"]
            out.write_text(bci.render(index["units"]))
            stale = out.read_bytes()

            r = run_script("--check", "--first-party-only", "--output", str(out))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("ae-builder", r.stdout)
            self.assertEqual(out.read_bytes(), stale)
            self.assertEqual(INDEX.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
