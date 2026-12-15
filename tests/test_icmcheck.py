"""company doctor's context-map (ICM) check: present, routes somewhere, not stale."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

import icmcheck  # noqa: E402

MAP = """# routing catalog
| Task | Read first |
|---|---|
| API change | `src/api/CONTEXT.md` |
| Docs | [index](docs/README.md) |
| Migrations | `db/migrations/` (append-only) |
Placeholders are not paths: `src/<name>/`, `docs/DEPLOY-*.md`, `git show main:<path>`.
Commands are not paths: `python _tools/index.py`, `https://example.com/a.md`.
"""


class ContextMap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, text="x\n"):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        subprocess.run(["git", "-C", str(self.repo), "add", rel], check=True)

    def test_no_agents_md_is_a_warning_that_names_the_fix(self):
        ok, detail = icmcheck.check(self.repo)
        self.assertFalse(ok)
        self.assertIn("icm-architect", detail)

    def test_an_agents_md_that_routes_nowhere_is_not_a_map(self):
        self.write("AGENTS.md", "Read `CLAUDE.md` first.\n")
        self.write("CLAUDE.md")
        ok, detail = icmcheck.check(self.repo)
        self.assertFalse(ok)
        self.assertIn("names 1 path", detail)

    def test_a_map_whose_paths_exist_passes_and_counts_context_files(self):
        self.write("AGENTS.md", MAP)
        self.write("src/api/CONTEXT.md", "Entry: `handler.py`\n")
        self.write("src/api/handler.py")
        self.write("docs/README.md")
        self.write("db/migrations/001.sql")
        ok, detail = icmcheck.check(self.repo)
        self.assertTrue(ok, detail)
        self.assertIn("1 CONTEXT.md", detail)

    def test_a_named_path_that_is_gone_makes_the_map_stale(self):
        self.write("AGENTS.md", MAP)
        self.write("src/api/CONTEXT.md", "Entry: `handler.py`\n")  # handler.py missing
        self.write("docs/README.md")
        ok, detail = icmcheck.check(self.repo)
        self.assertFalse(ok)
        self.assertIn("stale", detail)
        self.assertIn("db/migrations", detail)
        self.assertIn("src/api/CONTEXT.md: handler.py", detail)

    def test_placeholders_globs_commands_and_urls_are_not_checked(self):
        found = icmcheck._paths(MAP)
        self.assertEqual(found, {"src/api/CONTEXT.md", "docs/README.md", "db/migrations/"})


if __name__ == "__main__":
    unittest.main()
