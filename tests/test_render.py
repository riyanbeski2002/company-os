"""Operator view honesty (§12).

Both bugs here shipped briefly and were caught reading real output:
- workers that exited cleanly were reported STALLED, because a finished worker
  leaves the same dead pid file as a crashed one;
- a gate that was reviewed and REJECTED rendered identically to one never
  reviewed, which are opposite situations for whoever is reading.
"""

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import render  # noqa: E402
import taskstate  # noqa: E402
from eventlog import EventLog, make_event  # noqa: E402


class TestCleanExitIsNotAStall(unittest.TestCase):
    def test_worker_with_terminal_event_is_not_stalled(self):
        events = [
            {"event": "WORKER_STARTED", "actor": "w1"},
            {"event": "WORKER_EXITED", "actor": "w1"},
        ]
        self.assertIn("w1", render.workers_that_ended_cleanly(events))

    def test_worker_without_terminal_event_is_a_candidate(self):
        events = [{"event": "WORKER_STARTED", "actor": "w1"}]
        self.assertNotIn("w1", render.workers_that_ended_cleanly(events))

    def test_restarted_worker_is_a_candidate_again(self):
        events = [
            {"event": "WORKER_STARTED", "actor": "w1"},
            {"event": "WORKER_EXITED", "actor": "w1"},
            {"event": "WORKER_STARTED", "actor": "w1"},   # retry, still running
        ]
        self.assertNotIn("w1", render.workers_that_ended_cleanly(events))

    def test_dead_pid_with_clean_exit_is_not_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wdir = root / "state" / "workers" / "w1"
            wdir.mkdir(parents=True)
            (wdir / "pid").write_text("999999")          # long dead
            tasks = [{"id": "T-1", "status": "IN_PROGRESS", "owner": "w1"}]

            crashed = render.detect_stalls(root, tasks, [
                {"event": "WORKER_STARTED", "actor": "w1"}])
            self.assertIn("T-1", crashed)

            finished = render.detect_stalls(root, tasks, [
                {"event": "WORKER_STARTED", "actor": "w1"},
                {"event": "WORKER_EXITED", "actor": "w1"}])
            self.assertEqual(finished, {})


class TestFailedGateIsDistinct(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / ".company"
        (self.root / "events").mkdir(parents=True)
        self.log = EventLog(self.root)
        self.log.append(make_event(
            event="TASK_CREATED", actor="pm", project="p", task="T-1",
            data={"title": "t", "owner": "b1", "gates": ["security"]}))

    def tearDown(self):
        self.tmp.cleanup()

    def _task(self):
        return taskstate.fold(self.log.read())["T-1"]

    def test_rejection_is_recorded_with_findings(self):
        self.log.append(make_event(
            event="SECURITY_REVIEW_FAILED", actor="sec-1", project="p", task="T-1",
            data={"findings": [{"issue": "self-approval"}, {"issue": "no audit"}]}))
        failed = self._task()["gates_failed"]
        self.assertEqual(failed["security"]["actor"], "sec-1")
        self.assertEqual(len(failed["security"]["findings"]), 2)

    def test_unreviewed_gate_has_no_failure_record(self):
        self.assertEqual(self._task().get("gates_failed", {}), {})

    def _signed_pass(self, actor):
        """What worker.launch records for a security gate that passed."""
        import gatesig
        import worker
        key = gatesig.load_key(self.root, create=True)
        ws = self.log.append(make_event(
            event="WORKER_STARTED", actor=actor, project="p", task="T-1",
            data={"role": "security-reviewer"}),
            finalize=gatesig.sign_started(key, ["T-1"], {"T-1": "a" * 40}))
        worker.record_verdicts(self.log, key, "security-reviewer", actor, "p", ws["seq"],
                               [{"id": "T-1"}], {"structured_output": {"verdict": "pass", "findings": ["tools/x.py:12 — checked the boundary"]}},
                               0, self.root / "out.json", {"T-1": "a" * 40})
        return key

    def test_later_pass_clears_the_failure(self):
        self.log.append(make_event(
            event="SECURITY_REVIEW_FAILED", actor="sec-1", project="p", task="T-1",
            data={"findings": [{"issue": "x"}]}))
        key = self._signed_pass("sec-2")
        task = self._task()
        self.assertEqual(task.get("gates_failed", {}), {})
        self.assertIn("security", task["evidence"])
        self.assertIn("✓ security by sec-2", render.status("p", [task], [], gate_key=key))

    def test_an_unsigned_pass_neither_shows_nor_clears_the_failure(self):
        """ESC-002: only a launcher-signed pass is shown as one."""
        self.log.append(make_event(
            event="SECURITY_REVIEW_FAILED", actor="sec-1", project="p", task="T-1",
            data={"findings": [{"issue": "x"}]}))
        self.log.append(make_event(
            event="SECURITY_REVIEW_PASSED", actor="sec-2", project="p", task="T-1",
            evidence={"log": "findings.md"}))
        task = self._task()
        self.assertIn("security", task["gates_failed"])
        text = render.status("p", [task], [])
        self.assertIn("FAILED by sec-1", text)
        self.assertNotIn("security by sec-2", text)

    def test_a_signed_pass_shows_only_with_the_key(self):
        self._signed_pass("sec-2")
        task = self._task()
        self.assertNotIn("✓ security", render.status("p", [task], []))
        self.assertNotIn("✓ security", render.status("p", [task], [], gate_key=b"other"))

    def test_next_action_points_at_the_findings(self):
        self.log.append(make_event(
            event="SECURITY_REVIEW_FAILED", actor="sec-1", project="p", task="T-1",
            data={"findings": [{"issue": "x"}, {"issue": "y"}]}))
        text = render.status("p", [self._task()], [])
        self.assertIn("FAILED by sec-1", text)
        self.assertIn("fix 2 security findings", text)

    def test_failed_gate_still_blocks_done(self):
        self.log.append(make_event(
            event="SECURITY_REVIEW_FAILED", actor="sec-1", project="p", task="T-1",
            data={"findings": [{"issue": "x"}]}))
        reasons = taskstate.check_done(self._task())
        self.assertTrue(any("security" in r for r in reasons))


class TestProgressIsEvidenceBased(unittest.TestCase):
    def test_unknown_when_no_criteria(self):
        self.assertIsNone(render.progress({"id": "T", "status": "IN_PROGRESS"}))
        self.assertEqual(render.project_progress([{"id": "T", "status": "IN_PROGRESS"}]),
                         "unknown")
        self.assertIsNone(render.project_progress_pct([{"id": "T", "status": "IN_PROGRESS"}]))

    def test_project_pct_is_the_number_behind_the_string(self):
        tasks = [{"id": "A", "status": "IN_PROGRESS",
                  "acceptance_criteria": ["a", "b", "c", "d"], "criteria_met": ["a"]},
                 {"id": "B", "status": "IN_PROGRESS",
                  "acceptance_criteria": ["a", "b"], "criteria_met": ["a"]},
                 {"id": "C", "status": "IN_PROGRESS"}]  # unknown: left out of the mean
        self.assertEqual(render.project_progress_pct(tasks), 38)
        self.assertEqual(render.project_progress(tasks), "38%")

    def test_partial_credit_only_for_verified_criteria(self):
        task = {"id": "T", "status": "IN_PROGRESS",
                "acceptance_criteria": ["a", "b", "c", "d"], "criteria_met": ["a"]}
        self.assertEqual(render.progress(task), 0.25)

    def test_no_credit_before_verification(self):
        task = {"id": "T", "status": "IN_PROGRESS",
                "acceptance_criteria": ["a", "b"], "criteria_met": []}
        self.assertEqual(render.progress(task), 0.0)


class TestGatesWithNoVerdict(unittest.TestCase):
    def test_surfaces_a_gate_no_verdict_event(self):
        events = [{"event": "GATE_NO_VERDICT", "task": "T-1", "actor": "code-reviewer-1",
                  "data": {"role": "code-reviewer",
                          "expected_one_of": ["REVIEW_PASSED", "REVIEW_FAILED"]}}]
        out = render.gates_with_no_verdict(events)
        self.assertIn("T-1", out)
        self.assertIn("code-reviewer-1", out["T-1"])
        self.assertIn("REVIEW_PASSED", out["T-1"])

    def test_no_events_no_findings(self):
        self.assertEqual(render.gates_with_no_verdict([]), {})

    def test_resolved_task_stops_being_flagged(self):
        """12 Sep 2026: a real from-scratch ledger audit found all 37 tasks
        `company status` showed STALLED were in fact already merged to main —
        every one traced back to this exact bug. A GATE_NO_VERDICT from a
        worker that exited without a verdict must stop being surfaced once
        the task it belongs to later resolved (a clean re-run, or landing via
        a different gate entirely) rather than flagging it forever."""
        events = [
            {"event": "GATE_NO_VERDICT", "task": "T-1", "actor": "security-reviewer-1",
             "data": {"role": "security-reviewer",
                      "expected_one_of": ["SECURITY_REVIEW_PASSED", "SECURITY_REVIEW_FAILED"]}},
            {"event": "SECURITY_REVIEW_PASSED", "task": "T-1", "actor": "security-reviewer-2"},
        ]
        still_active = [{"id": "T-1", "status": "SECURITY_REVIEW"}]
        merged = [{"id": "T-1", "status": "MERGED"}]
        done = [{"id": "T-1", "status": "DONE"}]

        # A raw PASSED, which anyone can append, answers nothing...
        self.assertIn("T-1", render.gates_with_no_verdict(events, still_active))
        # ...a later FAILED does: latest per gate wins.
        failed = events + [{"event": "SECURITY_REVIEW_FAILED", "task": "T-1",
                            "actor": "security-reviewer-3"}]
        self.assertNotIn("T-1", render.gates_with_no_verdict(failed))
        self.assertNotIn("T-1", render.gates_with_no_verdict(failed, still_active))
        # Without that verdict, an in-flight task is still surfaced...
        self.assertIn("T-1", render.gates_with_no_verdict(events[:1], still_active))
        # ...and a resolved one isn't.
        self.assertNotIn("T-1", render.gates_with_no_verdict(events[:1], merged))
        self.assertNotIn("T-1", render.gates_with_no_verdict(events[:1], done))


class TestDetectStaleTasks(unittest.TestCase):
    """Cost audit, 2026-09-14: finos-52 found 7 of 10 IN_PROGRESS tasks
    untouched for 3 weeks, none caught by the pid-based detect_stalls()
    because that check needs a pid file this checkout may not still have.
    This is the age-only fallback — no process check required."""

    @staticmethod
    def _iso(hours_ago: float) -> str:
        from datetime import datetime, timedelta, timezone
        then = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
        return then.strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_flags_an_old_untouched_in_progress_task(self):
        tasks = [{"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(3 * 24)}]
        self.assertIn("T-1", render.detect_stale_tasks(tasks))

    def test_does_not_flag_a_recently_touched_task(self):
        tasks = [{"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(1)}]
        self.assertNotIn("T-1", render.detect_stale_tasks(tasks))

    def test_does_not_flag_a_terminal_task_regardless_of_age(self):
        tasks = [{"id": "T-1", "status": "DONE", "updated_at": self._iso(30 * 24)}]
        self.assertNotIn("T-1", render.detect_stale_tasks(tasks))

    def test_does_not_flag_an_off_path_task_like_waiting(self):
        """WAITING/BLOCKED aren't "in flight" the same way — a dependency
        can legitimately sit unmet for a long time without being a dead
        worker; that's a different signal than this one."""
        tasks = [{"id": "T-1", "status": "WAITING", "updated_at": self._iso(30 * 24)}]
        self.assertNotIn("T-1", render.detect_stale_tasks(tasks))

    def test_missing_or_malformed_updated_at_is_skipped_not_crashed(self):
        tasks = [{"id": "T-1", "status": "IN_PROGRESS"},
                 {"id": "T-2", "status": "IN_PROGRESS", "updated_at": "not-a-timestamp"}]
        self.assertEqual(render.detect_stale_tasks(tasks), {})

    def test_custom_threshold_is_respected(self):
        tasks = [{"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(2)}]
        self.assertIn("T-1", render.detect_stale_tasks(tasks, max_age_s=3600))
        self.assertNotIn("T-1", render.detect_stale_tasks(tasks, max_age_s=10 * 3600))


class TestDetectRestingTasks(unittest.TestCase):
    """The deliberate complement of TestDetectStaleTasks: BLOCKED/WAITING/
    ESCALATED/FAILED are explicitly excluded there (reaching one of them can
    be correct), but excluding them everywhere means a task that stops there
    and is never revisited has no detector at all — paperclip calls this
    failure mode a task watchdog's job."""

    @staticmethod
    def _iso(hours_ago: float) -> str:
        from datetime import datetime, timedelta, timezone
        then = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
        return then.strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_flags_an_old_untouched_blocked_task(self):
        tasks = [{"id": "T-1", "status": "BLOCKED", "updated_at": self._iso(3 * 24)}]
        self.assertIn("T-1", render.detect_resting_tasks(tasks))

    def test_does_not_flag_a_recently_touched_blocked_task(self):
        tasks = [{"id": "T-1", "status": "BLOCKED", "updated_at": self._iso(1)}]
        self.assertNotIn("T-1", render.detect_resting_tasks(tasks))

    def test_does_not_flag_a_terminal_task_regardless_of_age(self):
        tasks = [{"id": "T-1", "status": "DONE", "updated_at": self._iso(30 * 24)}]
        self.assertNotIn("T-1", render.detect_resting_tasks(tasks))

    def test_does_not_flag_an_in_progress_task(self):
        """That's detect_stale_tasks's job, not this one's — the two are
        deliberately disjoint on status."""
        tasks = [{"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(30 * 24)}]
        self.assertNotIn("T-1", render.detect_resting_tasks(tasks))

    def test_covers_all_four_resting_statuses(self):
        for status in ("BLOCKED", "WAITING", "ESCALATED", "FAILED"):
            tasks = [{"id": "T-1", "status": status, "updated_at": self._iso(3 * 24)}]
            self.assertIn("T-1", render.detect_resting_tasks(tasks), status)

    def test_missing_or_malformed_updated_at_is_skipped_not_crashed(self):
        tasks = [{"id": "T-1", "status": "BLOCKED"},
                 {"id": "T-2", "status": "BLOCKED", "updated_at": "not-a-timestamp"}]
        self.assertEqual(render.detect_resting_tasks(tasks), {})

    def test_custom_threshold_is_respected(self):
        tasks = [{"id": "T-1", "status": "BLOCKED", "updated_at": self._iso(2)}]
        self.assertIn("T-1", render.detect_resting_tasks(tasks, max_age_s=3600))
        self.assertNotIn("T-1", render.detect_resting_tasks(tasks, max_age_s=10 * 3600))


class TestClassifyStaleness(unittest.TestCase):
    """Paperclip donation (2026-10-21): tiered silence-since-last-event
    classification, sitting between "fine" and detect_stale_tasks' own
    "critical" cutoff."""

    @staticmethod
    def _iso(hours_ago: float) -> str:
        from datetime import datetime, timedelta, timezone
        then = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
        return then.strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _now():
        from datetime import datetime, timezone
        return datetime.now(timezone.utc)

    def test_recent_activity_is_ok(self):
        task = {"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(1)}
        self.assertEqual(render.classify_staleness(task, self._now()), "ok")

    def test_one_day_silent_is_suspicious_not_critical(self):
        task = {"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(30)}
        self.assertEqual(render.classify_staleness(task, self._now()), "suspicious")

    def test_two_days_silent_is_critical(self):
        task = {"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(50)}
        self.assertEqual(render.classify_staleness(task, self._now()), "critical")

    def test_off_path_status_is_always_ok(self):
        task = {"id": "T-1", "status": "DONE", "updated_at": self._iso(100 * 24)}
        self.assertEqual(render.classify_staleness(task, self._now()), "ok")

    def test_an_open_blocking_escalation_suppresses_critical_to_suspicious(self):
        """Silent because it's legitimately waiting on a human decision is
        not the same failure as silent because nobody noticed."""
        task = {"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(50)}
        blocker = {"id": "ESC-1", "task": "T-1", "blocking": True}
        self.assertEqual(render.classify_staleness(task, self._now(), blocking_escalation=blocker),
                          "suspicious")

    def test_suppression_never_hides_a_task_that_is_still_actually_ok(self):
        task = {"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(1)}
        blocker = {"id": "ESC-1", "task": "T-1", "blocking": True}
        self.assertEqual(render.classify_staleness(task, self._now(), blocking_escalation=blocker), "ok")


class TestDetectEarlyWarningTasks(unittest.TestCase):
    @staticmethod
    def _iso(hours_ago: float) -> str:
        from datetime import datetime, timedelta, timezone
        then = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
        return then.strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_flags_a_suspicious_but_not_yet_critical_task(self):
        tasks = [{"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(30)}]
        self.assertIn("T-1", render.detect_early_warning_tasks(tasks, {}))

    def test_does_not_flag_an_already_critical_task(self):
        """That's detect_stale_tasks' job -- cmd_status filters this overlap
        out itself, but the function stays correct even called standalone."""
        tasks = [{"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(50)}]
        self.assertNotIn("T-1", render.detect_early_warning_tasks(tasks, {}))

    def test_does_not_flag_a_fresh_task(self):
        tasks = [{"id": "T-1", "status": "IN_PROGRESS", "updated_at": self._iso(1)}]
        self.assertNotIn("T-1", render.detect_early_warning_tasks(tasks, {}))


if __name__ == "__main__":
    unittest.main()
