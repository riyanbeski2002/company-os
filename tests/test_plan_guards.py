"""RF-15: `company plan` refuses to overwrite an unstaffed plan (ESC-022), requires
acceptance criteria on tier-2 tasks (R7), and reports triggers that fired on a
keyword alone (R10) — without ever lowering a gate."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "company"))

import cli  # noqa: E402
import gatesig  # noqa: E402
import staffing  # noqa: E402
from eventlog import EventLog, make_event  # noqa: E402

CFG = staffing.load_config(Path("/nonexistent"), "risk-triggers.yaml")


def task(tid, **fields):
    return {"id": tid, "title": f"task {tid}", "tier": 2, "owned_globs": [f"src/{tid}/**"],
            "acceptance_criteria": ["it works"], **fields}


class PlanGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / ".company"
        (self.root / "events").mkdir(parents=True)
        gatesig.load_key(self.root, create=True)

    def plan(self, tasks, *flags, request="r"):
        """Run `company plan` in-process: (exit code, plan JSON)."""
        spec = Path(self.tmp.name) / "spec.json"
        spec.write_text(json.dumps({"project": "p", "request": request, "tasks": tasks}))
        out = io.StringIO()
        code = 0
        with redirect_stdout(out):
            try:
                cli.main(["--root", str(self.root), "plan", "--spec", str(spec), *flags])
            except SystemExit as exc:
                code = exc.code or 0
        return code, json.loads(out.getvalue())

    def saved(self):
        return self.root / "projects" / "p.json"

    def staff(self, tid):
        EventLog(self.root).append(make_event(
            event="TASK_CREATED", actor="company-pm", project="p", task=tid,
            data={"title": tid}), finalize=gatesig.pm_signer(self.root))

    # ESC-022(2)

    def test_unstaffed_saved_plan_is_not_overwritten(self):
        self.assertEqual(self.plan([task("A-1"), task("A-2")])[0], 0)
        before = self.saved().read_text()
        code, plan = self.plan([task("B-1")])
        self.assertEqual(code, 3)
        self.assertEqual(plan["refusal"],
                         "unstaffed plan would be overwritten: A-1, A-2 — "
                         "run `company staff` first or pass --replace-plan")
        self.assertEqual(self.saved().read_text(), before)

    def test_ids_the_new_plan_keeps_or_that_are_staffed_are_not_lost(self):
        self.plan([task("A-1"), task("A-2"), task("A-3")])
        self.staff("A-1")
        code, plan = self.plan([task("A-2", title="reworded"), task("B-1")])
        self.assertEqual(code, 3)
        self.assertIn("overwritten: A-3 —", plan["refusal"])  # A-1 staffed, A-2 kept
        self.assertEqual(self.plan([task("A-2"), task("A-3")])[0], 0)

    def test_replace_plan_overwrites(self):
        self.plan([task("A-1")])
        code, plan = self.plan([task("B-1")], "--replace-plan")
        self.assertEqual(code, 0)
        self.assertEqual([t["id"] for t in json.loads(self.saved().read_text())["tasks"]],
                         ["B-1"])

    def test_fully_staffed_saved_plan_can_be_replaced(self):
        self.plan([task("A-1")])
        self.staff("A-1")
        self.assertEqual(self.plan([task("B-1")])[0], 0)

    # R7

    def test_tier2_without_criteria_refuses_naming_the_ids(self):
        bad = [task("A-1", acceptance_criteria=[]), task("A-2", acceptance_criteria=["  "]),
               task("A-3", acceptance_criteria=None), task("A-4")]
        del bad[3]["acceptance_criteria"]
        bad.append(task("A-5"))
        code, plan = self.plan(bad)
        self.assertEqual(code, 3)
        self.assertIn("A-1, A-2, A-3, A-4", plan["refusal"])
        self.assertNotIn("A-5", plan["refusal"])
        self.assertFalse(self.saved().exists())

    def test_allow_no_criteria_plans_anyway(self):
        code, plan = self.plan([task("A-1", acceptance_criteria=[])], "--allow-no-criteria")
        self.assertEqual((code, plan["ok"]), (0, True))

    def test_lower_tiers_need_no_criteria(self):
        t = task("A-1", tier=0)
        del t["acceptance_criteria"]
        self.assertEqual(self.plan([t], "--allow-tier-escalation")[0], 0)

    def test_plan_spec_default_does_not_require_criteria(self):
        spec = {"project": "p", "request": "r",
                "tasks": [task("A-1", acceptance_criteria=[])]}
        self.assertTrue(cli.plan_spec(self.root, spec)["ok"])
        self.assertFalse(cli.plan_spec(self.root, spec, require_criteria=True)["ok"])

    def test_routine_fire_does_not_require_criteria(self):
        import routines as routines_mod
        spec = {"project": "p", "request": "r", "tasks": [task("A-1", acceptance_criteria=[])]}
        instantiated = routines_mod.instantiate(spec, "2026-01-01T00:00")
        self.assertTrue(cli.plan_spec(self.root, instantiated)["ok"])

    # R10

    def test_evaluate_reports_a_keyword_only_trigger(self):
        r = staffing.evaluate(CFG, "store the stripe payment token", ["lib/**"])
        names = [k["trigger"] for k in r["keyword_only_triggers"]]
        self.assertTrue(names)
        self.assertEqual(names, [t["trigger"] for t in r["triggers_fired"]])
        self.assertIn("security", r["gates"])  # reported, never lowered

    def test_a_path_hit_is_not_keyword_only(self):
        r = staffing.evaluate(CFG, "tidy up some helpers", ["services/auth/**"])
        self.assertTrue(r["triggers_fired"])
        self.assertEqual(r["keyword_only_triggers"], [])

    def test_no_trigger_means_no_keyword_only(self):
        r = staffing.evaluate(CFG, "Fix the typo on the settings screen", ["docs/**"])
        self.assertEqual(r["keyword_only_triggers"], [])

    def test_plan_lists_keyword_only_gates_for_auth_in_a_docs_task(self):
        code, plan = self.plan([task("A-1", title="Document the auth flow",
                                     owned_globs=["notes/**"])])
        self.assertEqual(code, 0)
        t, = plan["tasks"]
        self.assertTrue(t["keyword_only_triggers"])
        hit, = [g for g in plan["keyword_only_gates"] if g["trigger"] == "authentication"]
        self.assertEqual((hit["task"], hit["keyword"]), ("A-1", "auth"))
        self.assertIn("security", hit["gates"])
        self.assertIn("security", t["gates"])  # the gate is still forced

    def test_plan_without_keyword_only_triggers_has_an_empty_list(self):
        code, plan = self.plan([task("A-1", owned_globs=["docs/**"], title="Fix a typo")])
        self.assertEqual((code, plan["keyword_only_gates"]), (0, []))
        self.assertNotIn("keyword_only_triggers", plan["tasks"][0])


if __name__ == "__main__":
    unittest.main()
