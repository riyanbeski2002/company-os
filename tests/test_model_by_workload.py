"""Staffed workers pick their model by workload (Riyan, 2026-11-19): the
plan is made on opus and covers everything, so a build starts on sonnet;
only a rebuild after a failed gate or run moves up to the tier2_retry row.
The PM's own inline session is never governed here."""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import staffing  # noqa: E402
import worker  # noqa: E402
from eventlog import make_event  # noqa: E402
from test_launch_regressions import FakeHarnessCase  # noqa: E402

SP = staffing.load_config(Path("/nonexistent"), "staffing.yaml")


def _ev(name, task="T-1", seq=1):
    return {"event": name, "task": task, "seq": seq}


class TestRetryPolicy(unittest.TestCase):
    def test_first_build_has_no_retry_row(self):
        self.assertIsNone(staffing.retry_policy(SP, [], "T-1"))
        self.assertIsNone(staffing.retry_policy(SP, [_ev("REVIEW_PASSED")], "T-1"))

    def test_each_failed_gate_or_run_triggers_it(self):
        for name in staffing.BUILD_FAILURE_EVENTS:
            row, why = staffing.retry_policy(SP, [_ev(name, seq=7)], "T-1")
            self.assertEqual(row["model"], "opus", name)
            self.assertIn(name, why)

    def test_another_tasks_failure_does_not_count(self):
        self.assertIsNone(staffing.retry_policy(SP, [_ev("QA_FAILED", task="T-2")], "T-1"))

    def test_gate_no_verdict_is_the_reviewers_failure_not_the_builds(self):
        self.assertIsNone(staffing.retry_policy(SP, [_ev("GATE_NO_VERDICT")], "T-1"))

    def test_old_repo_copy_without_the_row_inherits_the_plugin_row(self):
        old = {"policy": {"tier2_ungated": {"model": "sonnet"}}}
        row, _ = staffing.retry_policy(old, [_ev("REVIEW_FAILED")], "T-1")
        self.assertEqual(row["model"], "opus")

    def test_repo_can_turn_it_off(self):
        for off in (None, {}):
            cfg = {"policy": {"tier2_retry": off}}
            self.assertIsNone(staffing.retry_policy(cfg, [_ev("REVIEW_FAILED")], "T-1"))

    def test_first_builds_and_gates_stay_on_sonnet(self):
        for gated in (False, True):
            self.assertEqual(staffing.model_policy(SP, 2, gated)["model"], "sonnet")
        for role in ("code-reviewer", "qa-engineer", "security-reviewer"):
            self.assertEqual(staffing.model_policy(SP, 2, True, role)["model"], "sonnet")


class TestLaunchUsesIt(FakeHarnessCase):
    def _started(self):
        return self._events("WORKER_STARTED")[-1]["data"]

    def _fail(self, name):
        self.log.append(make_event(event=name, actor="code-reviewer-1", project="p",
                                   task="T-1", data={}, evidence={"notes": "review-notes.md"}))

    def test_first_build_is_sonnet(self):
        self._harness()
        worker.launch(self.repo, self.root, self._task(), "packet", "backend-engineer",
                      "be-1", timeout=30)
        d = self._started()
        self.assertEqual((d["model"], d["model_reason"]), ("sonnet", "first build"))

    def test_rebuild_after_failed_review_is_opus_high(self):
        self._harness()
        self._fail("REVIEW_FAILED")
        worker.launch(self.repo, self.root, self._task(), "packet", "backend-engineer",
                      "be-1", timeout=30)
        d = self._started()
        self.assertEqual((d["model"], d["effort"]), ("opus", "high"))
        self.assertIn("REVIEW_FAILED", d["model_reason"])

    def test_re_review_after_a_failure_stays_on_the_gate_row(self):
        self._harness(verdict="REVIEW_PASSED")
        self._fail("REVIEW_FAILED")
        worker.launch(self.repo, self.root, self._task(), "packet", "code-reviewer",
                      "cr-1", timeout=30)
        self.assertEqual(self._started()["model"], "sonnet")

    def test_explicit_model_override_still_wins(self):
        self._harness()
        self._fail("QA_FAILED")
        worker.launch(self.repo, self.root, self._task(), "packet", "backend-engineer",
                      "be-1", timeout=30, model_override="sonnet", override_reason="cost")
        self.assertEqual(self._started()["model"], "sonnet")


if __name__ == "__main__":
    unittest.main()
