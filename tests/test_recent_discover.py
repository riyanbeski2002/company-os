"""WB-04: the repo registry discovers onboarded repos under the configured roots
(tui/recent.py) next to the recents, and `company repos` manages the list.
Temp roots only; nothing here reads the real ~/dev."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

import portfolio  # noqa: E402
from tui import recent  # noqa: E402

CLI = ROOT / "tools" / "company" / "cli.py"


class Scratch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / "dev"
        self.root.mkdir()
        portfolio._cache.clear()

    def repo(self, name, under=None, onboarded=True) -> Path:
        path = (under or self.root) / name
        (path / ".company" / ("events" if onboarded else "tasks")).mkdir(parents=True)
        return path

    def registry(self, *roots) -> recent.Recents:
        return recent.Recents(self.tmp / "home" / "recent.json", roots=roots or [self.root])

    def paths(self, recents) -> list[str]:
        return [e["path"] for e in recents.entries()]


class Discovery(Scratch):
    def test_direct_children_with_an_events_folder_are_found(self):
        a, b = self.repo("b"), self.repo("a")
        self.repo("bare", onboarded=False)
        (self.root / "plain").mkdir()
        (self.root / "file.txt").write_text("x")
        self.assertEqual(recent.discover([self.root]), [str(b.parent / "a"), str(a.parent / "b")])
        self.assertEqual(self.paths(self.registry()), [str(b.parent / "a"), str(a.parent / "b")])

    def test_it_never_recurses_deeper(self):
        self.repo("nested", under=self.repo("group", onboarded=False).parent / "group")
        self.assertEqual(recent.discover([self.root]), [])

    def test_a_symlink_out_of_the_root_is_ignored(self):
        outside = self.repo("outside", under=self.tmp)
        (self.root / "link").symlink_to(outside)
        self.assertEqual(recent.discover([self.root]), [])

    def test_a_symlinked_company_folder_out_of_the_root_is_ignored(self):
        outside = self.repo("elsewhere", under=self.tmp)
        (self.root / "sneaky").mkdir()
        (self.root / "sneaky" / ".company").symlink_to(outside / ".company")
        self.assertEqual(recent.discover([self.root]), [])

    def test_a_space_in_the_name_works(self):
        spaced = self.repo("my project")
        (spaced / ".company" / "events" / "events.jsonl").write_text("")
        self.assertEqual(self.paths(self.registry()), [str(spaced)])
        row = portfolio.repo_summary(self.registry().entries()[0])
        self.assertEqual((row["name"], row["onboarded"], row["error"]), ("my project", True, None))

    def test_a_missing_root_and_several_roots(self):
        other = self.tmp / "other"
        other.mkdir()
        a, b = self.repo("a"), self.repo("b", under=other)
        self.assertEqual(recent.discover([self.tmp / "nope", self.root, other]), [str(a), str(b)])

    def test_it_reads_no_event_log_and_lists_each_root_once(self):
        self.repo("a")
        self.repo("b")
        with mock.patch("os.scandir", wraps=os.scandir) as scan, \
                mock.patch.object(Path, "read_text", side_effect=AssertionError("read")):
            self.assertEqual(len(recent.discover([self.root])), 2)
        self.assertEqual(scan.call_count, 1)


class Registry(Scratch):
    def test_discovered_repos_join_the_recents_and_are_deduplicated(self):
        a, b, c = self.repo("a"), self.repo("b"), self.repo("c", under=self.tmp)
        recents = self.registry()
        recents.add(c)
        recents.add(b)
        recents.add(self.root / "x" / ".." / "b")  # a second spelling of b
        self.assertEqual(self.paths(recents), [str(b), str(c), str(a)])
        self.assertEqual(recents.read(), [str(b), str(c)])  # discovery is not stored

    def test_the_cap_applies_to_recents_only(self):
        found = [self.repo(f"d{i}") for i in range(recent.MAX + 5)]
        recents = self.registry()
        for i in range(recent.MAX + 2):
            recents.add(self.repo(f"r{i}", under=self.tmp))
        entries = self.paths(recents)
        self.assertEqual(len(recents.read()), recent.MAX)
        self.assertEqual(len(entries), recent.MAX + len(found))
        self.assertTrue(all(str(f) in entries for f in found))

    def test_remove_hides_a_discovered_repo_and_it_persists(self):
        a, b = self.repo("a"), self.repo("b")
        recents = self.registry()
        recents.remove(str(a))
        self.assertEqual(self.paths(recents), [str(b)])
        self.assertEqual(self.paths(self.registry()), [str(b)])  # a fresh object, same file
        self.assertEqual(json.loads(recents.path.read_text())["hidden"], [str(a)])

    def test_remove_hides_a_recent_that_discovery_also_finds(self):
        a = self.repo("a")
        recents = self.registry()
        recents.add(a)
        recents.remove(str(a))
        self.assertEqual(recents.read(), [])
        self.assertEqual(self.paths(recents), [])

    def test_adding_a_hidden_repo_brings_it_back(self):
        a = self.repo("a")
        recents = self.registry()
        recents.remove(str(a))
        recents.add(a, bump=False)
        self.assertEqual(recents.hidden(), [])
        self.assertEqual(self.paths(recents), [str(a)])

    def test_removing_twice_hides_once(self):
        a = self.repo("a")
        recents = self.registry()
        recents.remove(str(a))
        recents.remove(str(a))
        self.assertEqual(recents.hidden(), [str(a)])

    def test_a_file_without_hidden_still_reads(self):
        a = self.repo("a", under=self.tmp)
        recents = self.registry()
        recents.path.parent.mkdir()
        recents.path.write_text(json.dumps({"projects": [str(a)]}))
        self.assertEqual((recents.read(), recents.hidden(), recents.problem), ([str(a)], [], ""))

    def test_a_malformed_hidden_list_is_a_problem_not_a_crash(self):
        recents = self.registry()
        recents.path.parent.mkdir()
        recents.path.write_text(json.dumps({"projects": [], "hidden": "nope"}))
        self.assertEqual(recents.hidden(), [])
        self.assertIn("cannot read", recents.problem)

    def test_a_registry_on_a_given_file_discovers_nothing_by_default(self):
        self.repo("a")
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp)}):
            self.assertEqual(recent.Recents(self.tmp / "r.json").entries(), [])

    def test_the_backends_portfolio_sees_discovered_repos(self):
        from tui.backend import CompanyCLI
        a = self.repo("a")
        backend = CompanyCLI(self.tmp, recents=self.registry())
        self.assertEqual([e["path"] for e in backend.portfolio_entries()], [str(a)])
        self.assertEqual([r["repo"] for r in portfolio.portfolio(backend.portfolio_entries())],
                         [str(a)])


class Roots(Scratch):
    def test_default_is_dev_and_machine_config_overrides_it(self):
        with mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.tmp / "h")}):
            self.assertEqual(recent.default_roots(), [])  # a relocated home: no ~/dev
            (self.tmp / "h").mkdir()
            (self.tmp / "h" / "machine.yaml").write_text(
                f"repo_roots:\n- {self.root}\n- ~/code\n")
            self.assertEqual(recent.default_roots(), [self.root, Path("~/code").expanduser()])
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp)}):
            env = {k: v for k, v in os.environ.items() if k != "COMPANY_HOME"}
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(recent.default_roots(), [self.tmp / "dev"])

    def test_a_bad_repo_roots_value_falls_back(self):
        home = self.tmp / "h"
        home.mkdir()
        (home / "machine.yaml").write_text("repo_roots: nope\n")
        with mock.patch.dict(os.environ, {"COMPANY_HOME": str(home)}):
            self.assertEqual(recent.default_roots(), [])


class Cli(Scratch):
    def run_cli(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
        env["COMPANY_HOME"] = str(self.tmp / "home")
        return subprocess.run([sys.executable, str(CLI), "repos", *args], cwd=self.tmp,
                              capture_output=True, text=True, env=env)

    def setUp(self):
        super().setUp()
        (self.tmp / "home").mkdir()
        (self.tmp / "home" / "machine.yaml").write_text(f"repo_roots:\n- {self.root}\n")

    def listed(self):
        proc = self.run_cli("list", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return [e["path"] for e in json.loads(proc.stdout)]

    def test_list_add_hide_roots(self):
        a, b = self.repo("a"), self.repo("b")
        outside = self.repo("out", under=self.tmp)
        self.assertEqual(self.listed(), [str(a), str(b)])
        self.assertEqual(self.run_cli().returncode, 0)  # bare = list
        self.assertIn("a ", self.run_cli().stdout)

        self.assertEqual(self.run_cli("add", str(outside)).returncode, 0)
        self.assertEqual(self.listed(), [str(outside), str(a), str(b)])

        self.assertEqual(self.run_cli("hide", str(a)).returncode, 0)
        self.assertEqual(self.listed(), [str(outside), str(b)])
        self.assertEqual(self.run_cli("add", str(a)).returncode, 0)
        self.assertEqual(self.listed(), [str(a), str(outside), str(b)])

        roots = self.run_cli("roots", "--json")
        self.assertEqual(json.loads(roots.stdout), [str(self.root)])

    def test_add_needs_a_folder_and_a_path(self):
        self.assertEqual(self.run_cli("add", str(self.tmp / "nope")).returncode, 1)
        self.assertEqual(self.run_cli("add").returncode, 1)

    def test_portfolio_json_includes_discovered_repos(self):
        a = self.repo("my repo")
        env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
        env["COMPANY_HOME"] = str(self.tmp / "home")
        proc = subprocess.run([sys.executable, str(CLI), "portfolio", "--json"], cwd=self.tmp,
                              capture_output=True, text=True, env=env)
        self.assertEqual([r["repo"] for r in json.loads(proc.stdout)], [str(a)])

    def test_names_with_control_characters_never_reach_the_terminal(self):
        evil = self.repo("ev\x1b[31mil\nname")
        for args in ((), ("list",), ("add", str(evil)), ("hide", str(evil))):
            out = self.run_cli(*args).stdout
            self.assertNotIn("\x1b", out, args)
            self.assertEqual(len([l for l in out.splitlines() if "name" in l]), 1, args)
        self.assertIn("ev\\x1b[31mil\\nname", self.run_cli("add", str(evil)).stdout)
        self.assertEqual(recent.clean("a\tb\u202ec"), "a\\tb\\u202ec")


class SymlinkedLog(Scratch):
    def test_a_symlinked_event_log_is_not_read(self):
        repo = self.repo("a")
        real = self.tmp / "elsewhere.jsonl"
        real.write_text("")
        (repo / ".company" / "events" / "events.jsonl").symlink_to(real)
        row = portfolio.repo_summary(recent.describe(str(repo)))
        self.assertIn("symlink", row["error"])
        self.assertEqual(row["counts_by_state"], {})


class HiddenIsCaseInsensitive(Scratch):
    def test_a_hidden_repo_matches_by_inode_not_spelling(self):
        a = self.repo("App")
        alias = self.root / "app"
        if not alias.exists():
            self.skipTest("case-sensitive filesystem")
        reg = self.registry()
        reg.remove(str(alias))
        self.assertEqual(self.paths(reg), [])
        reg.add(str(alias))
        self.assertEqual(self.paths(reg), [str(alias.resolve())])
        reg.remove(str(a))
        reg.remove(str(alias))
        self.assertEqual(len(reg.hidden()), 1)

    def test_same_matches_an_existing_folder_by_inode(self):
        a = self.repo("a")
        link = self.tmp / "link"
        link.symlink_to(a)  # one folder under two spellings, as a case alias is
        self.assertTrue(recent._same(str(a), str(link)))
        self.assertFalse(recent._same(str(a), str(self.tmp / "gone")))


if __name__ == "__main__":
    unittest.main()
