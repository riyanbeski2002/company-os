"""RF-12: `company amend` — a PM-signed TASK_AMENDED changes a staffed task's
definition in place without touching its status, gates or evidence; an
unsigned one is ignored."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "company"))

import cli  # noqa: E402
import gatesig  # noqa: E402
import integrate  # noqa: E402
import taskstate  # noqa: E402
from eventlog import EventLog, make_event  # noqa: E402


class AmendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / ".company"
        (self.root / "events").mkdir(parents=True)
        gatesig.load_key(self.root, create=True)
        self.sign = gatesig.pm_signer(self.root)
        self.create("T-1", owned_globs=["src/a/**"])
        self.create("T-2", owned_globs=["src/b/**"])

    def create(self, tid, **fields):
        data = {"title": tid, "gates": ["review"], "acceptance_criteria": ["works"], **fields}
        EventLog(self.root).append(make_event(
            event="TASK_CREATED", actor="company-pm", project="p", task=tid, data=data),
            finalize=self.sign)
        taskstate.rebuild(self.root)

    def task(self, tid="T-1"):
        return taskstate.load(self.root)[tid]

    def amend(self, *argv, env=None):
        """Run `company amend` in-process: (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        args = cli.build_parser().parse_args(["--root", str(self.root), "amend", *argv])
        code = 0
        with mock.patch.dict(os.environ, env or {}), redirect_stdout(out), redirect_stderr(err):
            if not env:
                os.environ.pop("COMPANY_ACTOR", None)
            try:
                args.fn(args)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    # --- the amendment -------------------------------------------------------

    def test_new_owned_glob_is_accepted_by_the_ownership_check(self):
        self.assertEqual(
            len(integrate.paths_outside_ownership(["docs/x.md"], self.task())), 1)
        code, out, _ = self.amend("T-1", "--reason", "needs docs",
                                  "--owned-globs", "src/a/**,docs/**")
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["changes"], {"owned_globs": ["src/a/**", "docs/**"]})
        self.assertEqual(integrate.paths_outside_ownership(["docs/x.md"], self.task()), [])

    def test_amendment_is_recorded_and_status_and_evidence_untouched(self):
        EventLog(self.root).append(make_event(
            event="TEST_RUN", actor="be-1", project="p", task="T-1",
            data={"exit_code": 0}, evidence={"exit": 0}))
        before = self.task()
        code, out, _ = self.amend(
            "T-1", "--reason", "re-scoped", "--depends-on", "T-2", "--gate-group", "G",
            "--origin", "ESC-020", "--forbidden-globs", "secrets/**")
        self.assertEqual(code, 0)
        after = self.task()
        self.assertEqual((after["depends_on"], after["gate_group"], after["origin"],
                          after["forbidden_globs"]),
                         (["T-2"], "G", "ESC-020", ["secrets/**"]))
        for kept in ("status", "evidence", "gates", "criteria_met"):
            self.assertEqual(after[kept], before[kept], kept)
        self.assertEqual(after["amendments"], [
            {"seq": json.loads(out)["seq"], "reason": "re-scoped",
             "fields": ["depends_on", "forbidden_globs", "gate_group", "origin"]}])

    def test_acceptance_criteria_file_replaces_the_criteria(self):
        f = Path(self.tmp.name) / "criteria.json"
        f.write_text(json.dumps(["a", "b"]))
        code, _, _ = self.amend("T-1", "--reason", "sharper", "--acceptance-criteria-file", str(f))
        self.assertEqual(code, 0)
        self.assertEqual(self.task()["acceptance_criteria"], ["a", "b"])

    def test_fold_ignores_keys_outside_amendable(self):
        EventLog(self.root).append(make_event(
            event="TASK_AMENDED", actor="company-pm", project="p", task="T-1",
            data={"reason": "x", "changes": {"status": "DONE", "gates": [], "title": "t",
                                             "origin": "ESC-1"}}), finalize=self.sign)
        task = self.task()
        self.assertEqual((task["status"], task["gates"], task["title"]),
                         ("PLANNED", ["review"], "T-1"))
        self.assertEqual(task["amendments"][0]["fields"], ["origin"])

    def test_unsigned_amendment_is_ignored(self):
        EventLog(self.root).append(make_event(
            event="TASK_AMENDED", actor="be-1", project="p", task="T-1",
            data={"reason": "mine", "changes": {"owned_globs": ["**"]}}))
        task = self.task()
        self.assertEqual(task["owned_globs"], ["src/a/**"])
        self.assertNotIn("amendments", task)

    def test_amended_is_a_pm_event(self):
        self.assertIn("TASK_AMENDED", gatesig.PM_EVENTS)
        self.assertIn("origin", taskstate.FIELDS_FROM_DATA)

    # --- refusals ------------------------------------------------------------

    def assertRefused(self, result, text, code=1):
        got, out, err = result
        self.assertEqual(got, code, out + err)
        self.assertIn(text, out + err)
        self.assertNotIn("amendments", self.task())

    def test_refuses_inside_a_worker(self):
        self.assertRefused(self.amend("T-1", "--reason", "r", "--origin", "ESC-1",
                                      env={"COMPANY_ACTOR": "be-1"}),
                           "refuses to run inside a launched worker", 2)

    def test_refuses_empty_reason(self):
        self.assertRefused(self.amend("T-1", "--reason", "  ", "--origin", "ESC-1"), "reason")

    def test_refuses_unknown_task(self):
        got, _, err = self.amend("T-9", "--reason", "r", "--origin", "ESC-1")
        self.assertEqual(got, 1)
        self.assertIn("no such task", err)

    def test_refuses_a_done_task(self):
        EventLog(self.root).append(make_event(
            event="STATUS_CHANGED", actor="company-pm", project="p", task="T-1",
            data={"to": "DONE"}), finalize=self.sign)
        got, _, err = self.amend("T-1", "--reason", "r", "--origin", "ESC-1")
        self.assertEqual(got, 1)
        self.assertIn("is DONE", err)

    def test_refuses_when_no_field_is_given(self):
        self.assertRefused(self.amend("T-1", "--reason", "r"), "nothing to amend")

    def test_refuses_without_a_signing_key(self):
        with mock.patch.object(gatesig, "pm_signer", return_value=None):
            self.assertRefused(self.amend("T-1", "--reason", "r", "--origin", "ESC-1"),
                               "no signing key", 2)

    def test_refuses_owned_globs_overlapping_an_open_task(self):
        self.assertRefused(self.amend("T-1", "--reason", "r", "--owned-globs", "src/b/**"),
                           "overlap")

    def test_allow_overlap_overrides_the_refusal(self):
        code, _, _ = self.amend("T-1", "--reason", "r", "--owned-globs", "src/b/**",
                                "--allow-overlap")
        self.assertEqual(code, 0)
        self.assertEqual(self.task()["owned_globs"], ["src/b/**"])

    def test_overlap_with_a_finished_task_is_fine(self):
        EventLog(self.root).append(make_event(
            event="STATUS_CHANGED", actor="company-pm", project="p", task="T-2",
            data={"to": "ABANDONED"}), finalize=self.sign)
        code, _, _ = self.amend("T-1", "--reason", "r", "--owned-globs", "src/b/**")
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
