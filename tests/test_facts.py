"""RF-21: scoped facts (project/machine/global) with D-10 precedence."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import cli  # noqa: E402
import knowledge  # noqa: E402
from eventlog import EventLog  # noqa: E402


class FactsTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root = base / ".company"
        (self.root / "events").mkdir(parents=True)
        self.home = base / "knowledge"
        env = mock.patch.dict(os.environ, {"COMPANY_KNOWLEDGE_HOME": str(self.home),
                                           "HOME": str(base)})
        env.start()
        self.addCleanup(env.stop)
        for name in ("COMPANY_ACTOR", "COMPANY_PROJECT", "COMPANY_ROOT"):
            os.environ.pop(name, None)

    def run_cli(self, *argv):
        """(exit code, stdout, stderr) of `company --root R fact ...` in-process."""
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main(["--root", str(self.root), "fact", *argv])
            except SystemExit as exc:
                code = exc.code or 0
        return code, out.getvalue(), err.getvalue()

    def add(self, scope, key, value, verified, *extra, source=None):
        code, out, err = self.run_cli(
            "add", "--scope", scope, "--key", key, "--value", value,
            "--source", source or f"{scope}-src", "--verified", verified,
            "--project", "p", *extra)
        self.assertEqual(code, 0, err)

    def get(self, key):
        code, out, err = self.run_cli("get", key, "--project", "p")
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def listing(self, *extra):
        code, out, err = self.run_cli("list", "--json", "--project", "p", *extra)
        self.assertEqual(code, 0, err)
        return json.loads(out)


class AddTests(FactsTestCase):
    def test_project_fact_is_a_fact_recorded_event(self):
        self.add("project", "deploy.region", "eu", "2026-01-02", "--overrides-global")
        (ev,) = EventLog(self.root).read()
        self.assertEqual(ev["event"], "FACT_RECORDED")
        self.assertEqual(ev["project"], "p")
        self.assertEqual(ev["data"], {
            "key": "deploy.region", "value": "eu", "scope": "project",
            "source": "project-src", "verified": "2026-01-02", "overrides_global": True})
        self.assertFalse((self.home / "facts.jsonl").exists())

    def test_machine_and_global_facts_are_lines_in_the_knowledge_home(self):
        self.add("machine", "tool.python", "3.12", "2026-01-02")
        self.add("global", "tool.python", "3.11", "2026-01-01")
        lines = [json.loads(l) for l in (self.home / "facts.jsonl").read_text().splitlines()]
        self.assertEqual([l["scope"] for l in lines], ["machine", "global"])
        self.assertEqual(lines[0], {
            "key": "tool.python", "value": "3.12", "scope": "machine",
            "source": "machine-src", "verified": "2026-01-02", "recorded_by": "company-pm"})
        self.assertEqual(EventLog(self.root).read(), [])

    def test_default_knowledge_home_is_under_home(self):
        del os.environ["COMPANY_KNOWLEDGE_HOME"]
        self.assertEqual(knowledge.knowledge_home(),
                         Path(os.environ["HOME"]) / ".company" / "knowledge")

    def test_verified_defaults_to_today(self):
        code, out, _ = self.run_cli("add", "--scope", "machine", "--key", "a.b",
                                    "--value", "1", "--source", "s")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["verified"], date.today().isoformat())

    def test_rejects_bad_input(self):
        base = ["add", "--scope", "machine", "--key", "a.b", "--value", "1", "--source", "s"]
        cases = {
            "key": ["--key", "Not A Slug"],
            "verified": ["--verified", "yesterday"],
            "future": ["--verified", (date.today() + timedelta(days=1)).isoformat()],
            "compact date": ["--verified", "20260101"],
            "empty source": ["--source", " "],
            "override on machine": ["--overrides-global"],
        }
        for name, extra in cases.items():
            code, _, err = self.run_cli(*base, *extra)
            self.assertEqual(code, 2, name)
            self.assertTrue(err.startswith("error:"), name)
        self.assertFalse((self.home / "facts.jsonl").exists())

    def test_refused_inside_a_worker(self):
        with mock.patch.dict(os.environ, {"COMPANY_ACTOR": "backend-engineer-01"}):
            code, _, err = self.run_cli(
                "add", "--scope", "project", "--key", "a.b", "--value", "1",
                "--source", "s", "--project", "p")
        self.assertEqual(code, 2)
        self.assertIn("company fact add", err)
        self.assertIn("inside a launched worker", err)
        self.assertEqual(EventLog(self.root).read(), [])
        # Reading stays open to a worker.
        with mock.patch.dict(os.environ, {"COMPANY_ACTOR": "backend-engineer-01"}):
            self.assertEqual(self.run_cli("list", "--project", "p")[0], 0)

    def test_recorded_by_follows_actor(self):
        self.run_cli("add", "--scope", "global", "--key", "a.b", "--value", "1",
                     "--source", "s", "--actor", "riyan")
        self.assertEqual(self.get("a.b")["fact"]["recorded_by"], "riyan")


class PrecedenceTests(FactsTestCase):
    def test_machine_beats_global(self):
        self.add("global", "k.x", "g", "2026-05-01")
        self.add("machine", "k.x", "m", "2026-01-01")
        fact = self.get("k.x")["fact"]
        self.assertEqual((fact["value"], fact["scope"]), ("m", "machine"))
        self.assertEqual(self.get("k.x")["contradictions"], [])

    def test_project_beats_global_when_it_overrides_and_is_not_older(self):
        self.add("global", "k.x", "g", "2026-03-01")
        self.add("project", "k.x", "p", "2026-03-01", "--overrides-global")
        fact = self.get("k.x")["fact"]
        self.assertEqual((fact["value"], fact["scope"]), ("p", "project"))
        self.assertEqual(self.get("k.x")["contradictions"], [])

    def test_project_beats_machine_when_newer(self):
        self.add("machine", "k.x", "m", "2026-03-01")
        self.add("global", "k.x", "g", "2026-09-01")
        self.add("project", "k.x", "p", "2026-04-01", "--overrides-global")
        self.assertEqual(self.get("k.x")["fact"]["value"], "p")

    def test_project_older_than_the_machine_fact_loses_and_contradicts(self):
        self.add("machine", "k.x", "m", "2026-03-02", source="/etc/m")
        self.add("project", "k.x", "p", "2026-03-01", "--overrides-global", source="docs/p.md")
        got = self.get("k.x")
        self.assertEqual(got["fact"]["value"], "m")
        (c,) = got["contradictions"]
        self.assertEqual(c["sources"], ["/etc/m", "docs/p.md"])
        self.assertEqual((c["kept"]["value"], c["ignored"]["value"]), ("m", "p"))
        self.assertIn("older", c["reason"])

    def test_project_without_the_flag_loses_even_when_newer(self):
        self.add("global", "k.x", "g", "2026-03-01", source="gsrc")
        self.add("project", "k.x", "p", "2026-06-01", source="psrc")
        got = self.get("k.x")
        self.assertEqual(got["fact"]["value"], "g")
        (c,) = got["contradictions"]
        self.assertEqual(c["sources"], ["gsrc", "psrc"])
        self.assertIn("overrides_global", c["reason"])

    def test_losing_project_fact_with_the_same_value_is_no_contradiction(self):
        self.add("global", "k.x", "same", "2026-03-01")
        self.add("project", "k.x", "same", "2026-06-01")
        self.assertEqual(self.listing()["contradictions"], [])

    def test_project_only_and_host_only_keys_resolve_as_they_are(self):
        self.add("project", "only.p", "1", "2026-03-01")
        self.add("global", "only.g", "2", "2026-03-01")
        scopes = {f["key"]: f["scope"] for f in self.listing()["facts"]}
        self.assertEqual(scopes, {"only.g": "global", "only.p": "project"})

    def test_latest_record_for_a_scope_and_key_wins(self):
        self.add("machine", "k.x", "old", "2026-01-01")
        self.add("machine", "k.x", "new", "2026-02-01")
        self.assertEqual(self.get("k.x")["fact"]["value"], "new")

    def test_another_projects_facts_are_not_visible(self):
        self.add("project", "k.x", "p", "2026-03-01")
        code, out, _ = self.run_cli("list", "--json", "--project", "other")
        self.assertEqual(json.loads(out)["facts"], [])

    def test_unknown_key_exits_1(self):
        code, _, err = self.run_cli("get", "no.such", "--project", "p")
        self.assertEqual(code, 1)
        self.assertIn("no.such", err)

    def test_a_torn_line_in_the_knowledge_file_is_skipped(self):
        self.add("global", "k.x", "g", "2026-03-01")
        with open(self.home / "facts.jsonl", "a") as fh:
            fh.write('{"key": "k.y", "scope": "glo')
        self.assertEqual([f["key"] for f in self.listing()["facts"]], ["k.x"])


class StalenessTests(FactsTestCase):
    def test_stale_flag_follows_stale_days(self):
        old = (date.today() - timedelta(days=31)).isoformat()
        fresh = (date.today() - timedelta(days=29)).isoformat()
        self.add("global", "old.fact", "1", old)
        self.add("project", "fresh.fact", "1", fresh)
        by_key = {f["key"]: f["stale"] for f in self.listing()["facts"]}
        self.assertEqual(by_key, {"old.fact": True, "fresh.fact": False})
        by_key = {f["key"]: f["stale"] for f in self.listing("--stale-days", "60")["facts"]}
        self.assertEqual(by_key, {"old.fact": False, "fresh.fact": False})
        by_key = {f["key"]: f["stale"] for f in self.listing("--stale-days", "10")["facts"]}
        self.assertEqual(by_key, {"old.fact": True, "fresh.fact": True})

    def test_get_reports_stale(self):
        self.add("machine", "old.fact", "1", "2020-01-01")
        self.assertTrue(self.get("old.fact")["fact"]["stale"])

    def test_text_listing_marks_stale_and_contradictions(self):
        self.add("global", "k.x", "g", "2020-01-01")
        self.add("project", "k.x", "p", "2026-06-01")
        code, out, _ = self.run_cli("list", "--project", "p")
        self.assertEqual(code, 0)
        self.assertIn("k.x = g", out)
        self.assertIn("[stale]", out)
        self.assertIn("CONTRADICTION k.x", out)


if __name__ == "__main__":
    unittest.main()
