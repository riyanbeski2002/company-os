"""WV-01: history.py folds one repo's events.jsonl into per-day counters, task
transitions and worker spans. Synthetic logs, written by hand."""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

import history  # noqa: E402

NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)


def ev(seq, ts, name, task=None, actor="company-pm", **data):
    return {"seq": seq, "project": "p", "ts": ts, "event": name, "actor": actor,
            "task": task, "data": data}


class Base(unittest.TestCase):
    def setUp(self):
        history._cache.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "myrepo"
        self.company = self.repo / ".company"
        (self.company / "events").mkdir(parents=True)

    def log(self, events, raw=()):
        lines = [json.dumps(e) for e in events] + list(raw)
        (self.company / "events" / "events.jsonl").write_text("\n".join(lines) + "\n")

    def hist(self, days=14):
        return history.history(self.company, days, now=NOW)

    def row(self, date, days=14):
        return next(d for d in self.hist(days)["days"] if d["date"] == date)


class Buckets(Base):
    def test_one_row_per_utc_day_oldest_first_zero_filled(self):
        self.log([])
        rows = self.hist(3)["days"]
        self.assertEqual([r["date"] for r in rows], ["2026-12-13", "2026-12-14", "2026-12-15"])
        self.assertEqual(rows[0], {"date": "2026-12-13", "repo": "myrepo", "done": 0, "started": 0,
                                   "gate_pass": 0, "gate_fail": 0, "spend_settled": 0.0,
                                   "worker_minutes": 0.0})

    def test_days_are_utc_not_local(self):
        self.log([ev(1, "2026-12-14T23:59:59Z", "REVIEW_PASSED", "T-1"),
                  ev(2, "2026-12-15T00:00:00Z", "REVIEW_FAILED", "T-1")])
        self.assertEqual((self.row("2026-12-14")["gate_pass"], self.row("2026-12-14")["gate_fail"]), (1, 0))
        self.assertEqual((self.row("2026-12-15")["gate_pass"], self.row("2026-12-15")["gate_fail"]), (0, 1))

    def test_gate_verdicts_counted_for_every_gate(self):
        self.log([ev(1, "2026-12-15T01:00:00Z", n, "T-1") for n in
                  ("REVIEW_PASSED", "QA_PASSED", "SECURITY_REVIEW_PASSED", "QA_FAILED",
                   "SECURITY_REVIEW_FAILED", "REVIEW_REQUESTED")])
        row = self.row("2026-12-15")
        self.assertEqual((row["gate_pass"], row["gate_fail"]), (3, 2))

    def test_done_and_started_count_distinct_tasks_moving_state(self):
        self.log([ev(1, "2026-12-15T01:00:00Z", "WORKER_STARTED", "T-1", actor="a", role="backend-engineer"),
                  ev(2, "2026-12-15T01:30:00Z", "WORKER_STARTED", "T-1", actor="b", role="backend-engineer"),
                  ev(3, "2026-12-15T02:00:00Z", "WORKER_STARTED", "T-2", actor="c", role="backend-engineer"),
                  ev(4, "2026-12-15T03:00:00Z", "TASK_COMPLETED", "T-1"),
                  ev(5, "2026-12-15T03:00:01Z", "TASK_COMPLETED", "T-1")])
        row = self.row("2026-12-15")
        self.assertEqual((row["started"], row["done"]), (2, 1))

    def test_a_gate_reviewers_launch_does_not_start_the_task(self):
        self.log([ev(1, "2026-12-15T01:00:00Z", "IMPLEMENTATION_READY", "T-1"),
                  ev(2, "2026-12-15T02:00:00Z", "WORKER_STARTED", "T-1", actor="r", role="code-reviewer")])
        self.assertEqual(self.row("2026-12-15")["started"], 0)

    def test_spend_only_from_worker_exited_cost_usd_estimate(self):
        self.log([
            ev(1, "2026-12-15T01:00:00Z", "WORKER_EXITED", "T-1", actor="a", cost_usd_estimate=0.25),
            ev(2, "2026-12-15T02:00:00Z", "WORKER_EXITED", "T-1", actor="b", cost_usd_estimate=0.5),
            ev(3, "2026-12-15T03:00:00Z", "WORKER_EXITED", "T-1", actor="c", cost_usd=9.0),
            ev(4, "2026-12-15T04:00:00Z", "WORKER_EXITED", "T-1", actor="d", cost_usd_estimate=True),
            ev(5, "2026-12-15T05:00:00Z", "COST_RECORDED", "T-1", cost_usd_estimate=7.0),
            ev(6, "2026-12-14T05:00:00Z", "WORKER_STARTED", "T-1", actor="e", cost_usd_estimate=7.0,
               role="backend-engineer"),
            ev(7, "2026-12-14T06:00:00Z", "WORKER_EXITED", "T-1", actor="e", cost_usd_estimate="3"),
        ])
        self.assertEqual(self.row("2026-12-15")["spend_settled"], 0.75)
        self.assertEqual(self.row("2026-12-14")["spend_settled"], 0.0)

    def test_a_non_finite_negative_or_oversized_cost_is_not_spend(self):
        # security finding: NaN / Infinity / 1e999 summed into spend_settled made the
        # payload invalid JSON; a negative cost would understate spend
        bad = ["NaN", "Infinity", "-Infinity", "1e999", "-0.5", "1" + "0" * 400]
        self.log([ev(1, "2026-12-15T00:30:00Z", "WORKER_STARTED", "T-1", actor="w0",
                     role="backend-engineer"),
                  ev(2, "2026-12-15T01:00:00Z", "WORKER_EXITED", "T-1", actor="ok",
                     cost_usd_estimate=0.25)],
                 raw=['{"seq": %d, "project": "p", "ts": "2026-12-15T02:00:00Z", '
                      '"event": "WORKER_EXITED", "actor": "w%d", "task": "T-1", '
                      '"data": {"cost_usd_estimate": %s}}' % (10 + i, i, cost)
                      for i, cost in enumerate(bad)])
        out = self.hist()
        self.assertEqual(self.row("2026-12-15")["spend_settled"], 0.25)
        self.assertEqual([w["usd"] for w in out["workers"]], [None])
        json.dumps(out, allow_nan=False)  # raises on any NaN / Infinity left in the payload

    def test_settled_spend_never_overflows_to_infinity(self):
        self.log([ev(i, "2026-12-15T01:00:00Z", "WORKER_EXITED", "T-1", actor=f"w{i}",
                     cost_usd_estimate=sys.float_info.max) for i in (1, 2)])
        self.assertEqual(self.row("2026-12-15")["spend_settled"], sys.float_info.max)

    def test_a_session_exited_twice_is_settled_once(self):
        self.log([ev(1, "2026-12-15T01:00:00Z", "WORKER_EXITED", "T-1", actor="a",
                     session_id="s", cost_usd_estimate=1.0),
                  ev(2, "2026-12-15T01:00:05Z", "WORKER_EXITED", "T-1", actor="a",
                     session_id="s", cost_usd_estimate=1.5)])
        self.assertEqual(self.row("2026-12-15")["spend_settled"], 1.5)

    def test_days_is_capped_to_1_through_90(self):
        self.log([])
        self.assertEqual(len(self.hist(500)["days"]), history.MAX_DAYS)
        self.assertEqual(len(self.hist(0)["days"]), 1)
        self.assertEqual(len(self.hist(-4)["days"]), 1)
        self.assertEqual(self.hist(1)["days"][0]["date"], "2026-12-15")

    def test_events_before_the_window_are_not_listed(self):
        self.log([ev(1, "2026-12-01T01:00:00Z", "TASK_CREATED", "T-1"),
                  ev(2, "2026-12-15T01:00:00Z", "TASK_ASSIGNED", "T-1")])
        h = self.hist(2)
        self.assertEqual([t["to"] for t in h["transitions"]], ["READY"])


class Transitions(Base):
    def test_status_changes_in_log_order_with_from_and_to(self):
        self.log([ev(1, "2026-12-15T01:00:00Z", "TASK_CREATED", "T-1"),
                  ev(2, "2026-12-15T01:01:00Z", "TASK_ASSIGNED", "T-1"),
                  ev(3, "2026-12-15T01:02:00Z", "WORKER_STARTED", "T-1", actor="a", role="backend-engineer"),
                  ev(4, "2026-12-15T01:03:00Z", "NOTE", "T-1"),
                  ev(5, "2026-12-15T01:04:00Z", "IMPLEMENTATION_READY", "T-1"),
                  ev(6, "2026-12-15T01:05:00Z", "IMPLEMENTATION_READY", "T-1")])
        got = [(t["task"], t["from"], t["to"], t["at"]) for t in self.hist()["transitions"]]
        self.assertEqual(got, [
            ("T-1", "DRAFT", "PLANNED", "2026-12-15T01:00:00Z"),
            ("T-1", "PLANNED", "READY", "2026-12-15T01:01:00Z"),
            ("T-1", "READY", "IN_PROGRESS", "2026-12-15T01:02:00Z"),
            ("T-1", "IN_PROGRESS", "IMPLEMENTATION_READY", "2026-12-15T01:04:00Z")])

    def test_follows_taskstate_rules_for_terminal_and_status_changed(self):
        self.log([ev(1, "2026-12-15T01:00:00Z", "TASK_COMPLETED", "T-1"),
                  ev(2, "2026-12-15T01:01:00Z", "ESCALATION_RAISED", "T-1"),  # terminal: stays
                  ev(3, "2026-12-15T01:02:00Z", "STATUS_CHANGED", "T-1", to="BLOCKED"),
                  ev(4, "2026-12-15T01:03:00Z", "TASK_BLOCKED", "T-1", attempted_transition="DONE")])
        self.assertEqual([t["to"] for t in self.hist()["transitions"]], ["DONE", "BLOCKED"])

    def test_agrees_with_taskstate_fold_on_the_final_status(self):
        import taskstate
        events = [ev(1, "2026-12-15T01:00:00Z", "TASK_CREATED", "T-1"),
                  ev(2, "2026-12-15T01:01:00Z", "TASK_ASSIGNED", "T-1"),
                  ev(3, "2026-12-15T01:02:00Z", "WORKER_STARTED", "T-1", actor="a", role="backend-engineer"),
                  ev(4, "2026-12-15T01:03:00Z", "TASK_BLOCKED", "T-1", stage="integration"),
                  ev(5, "2026-12-15T01:04:00Z", "MERGED", "T-1"),
                  ev(6, "2026-12-15T01:05:00Z", "TASK_COMPLETED", "T-1"),
                  ev(7, "2026-12-15T01:06:00Z", "TASK_FAILED", "T-1")]
        self.log(events)
        self.assertEqual(self.hist()["transitions"][-1]["to"], taskstate.fold(events)["T-1"]["status"])


class Workers(Base):
    def test_closed_span_has_end_and_usd(self):
        self.log([ev(1, "2026-12-15T10:00:00Z", "WORKER_STARTED", "T-1", actor="a", role="backend-engineer"),
                  ev(2, "2026-12-15T10:30:00Z", "WORKER_EXITED", "T-1", actor="a", cost_usd_estimate=0.34)])
        self.assertEqual(self.hist()["workers"], [
            {"repo": "myrepo", "actor": "a", "role": "backend-engineer", "task": "T-1",
             "start": "2026-12-15T10:00:00Z", "end": "2026-12-15T10:30:00Z", "usd": 0.34}])
        self.assertEqual(self.row("2026-12-15")["worker_minutes"], 30.0)

    def test_running_worker_has_null_end_and_usd_and_counts_to_now(self):
        self.log([ev(1, "2026-12-15T11:00:00Z", "WORKER_STARTED", "T-1", actor="a", role="backend-engineer")])
        (span,) = self.hist()["workers"]
        self.assertIsNone(span["end"])
        self.assertIsNone(span["usd"])
        self.assertEqual(self.row("2026-12-15")["worker_minutes"], 60.0)

    def test_span_across_midnight_splits_minutes_by_utc_day(self):
        self.log([ev(1, "2026-12-14T23:30:00Z", "WORKER_STARTED", "T-1", actor="a", role="backend-engineer"),
                  ev(2, "2026-12-15T00:45:00Z", "WORKER_EXITED", "T-1", actor="a")])
        self.assertEqual(self.row("2026-12-14")["worker_minutes"], 30.0)
        self.assertEqual(self.row("2026-12-15")["worker_minutes"], 45.0)
        self.assertIsNone(self.hist()["workers"][0]["usd"])

    def test_relaunch_under_the_same_actor_closes_the_earlier_span(self):
        self.log([ev(1, "2026-12-15T09:00:00Z", "WORKER_STARTED", "T-1", actor="a", role="backend-engineer"),
                  ev(2, "2026-12-15T10:00:00Z", "WORKER_STARTED", "T-1", actor="a", role="backend-engineer")])
        first, second = self.hist()["workers"]
        self.assertEqual(first["end"], "2026-12-15T10:00:00Z")
        self.assertIsNone(second["end"])

    def test_exit_without_a_start_makes_no_span(self):
        self.log([ev(1, "2026-12-15T09:00:00Z", "WORKER_EXITED", "T-1", actor="a", cost_usd_estimate=1)])
        self.assertEqual(self.hist()["workers"], [])
        self.assertEqual(self.row("2026-12-15")["spend_settled"], 1)

    def test_spans_that_ended_before_the_window_are_dropped(self):
        self.log([ev(1, "2026-12-01T09:00:00Z", "WORKER_STARTED", "T-1", actor="a", role="x"),
                  ev(2, "2026-12-01T09:10:00Z", "WORKER_EXITED", "T-1", actor="a"),
                  ev(3, "2026-12-01T09:00:00Z", "WORKER_STARTED", "T-2", actor="b", role="x")])
        self.assertEqual([s["actor"] for s in self.hist(2)["workers"]], ["b"])


class Robustness(Base):
    def test_malformed_events_are_skipped(self):
        good = ev(9, "2026-12-15T01:00:00Z", "REVIEW_PASSED", "T-1")
        self.log([[], "x", 7, None,
                  {"event": ["x"], "ts": "2026-12-15T01:00:00Z"},
                  {"event": "REVIEW_PASSED", "ts": "yesterday", "task": "T-1"},
                  {"event": "REVIEW_PASSED", "task": "T-1"},
                  {"event": "REVIEW_PASSED", "ts": "2026-12-15T01:00:00Z", "actor": ["a"]},
                  {"event": "WORKER_STARTED", "ts": "2026-12-15T01:00:00Z", "data": "str"},
                  {"event": "WORKER_STARTED", "ts": "2026-12-15T01:00:00Z", "data": {"role": ["x"]}},
                  {"event": "STATUS_CHANGED", "ts": "2026-12-15T01:00:00Z", "task": "T-9",
                   "data": {"to": ["BLOCKED"]}},
                  {"event": "WORKER_EXITED", "ts": "2026-12-15T01:00:00Z", "actor": "z",
                   "data": {"session_id": ["s"], "cost_usd_estimate": 1}},
                  {"event": "REVIEW_PASSED", "ts": "2026-12-15T01:00:00Z", "task": ["T"]},
                  good])
        h = self.hist()
        self.assertEqual(self.row("2026-12-15")["gate_pass"], 2)  # good + the task-less-typed one
        self.assertEqual(h["workers"], [])

    def test_unsigned_pm_events_are_not_trusted_once_the_repo_is_keyed(self):
        import gatesig
        key = bytes(range(32))
        (self.company / "secrets").mkdir()
        gatesig.key_path(self.company).write_text(key.hex())
        signed = ev(1, "2026-12-15T01:00:00Z", "TASK_COMPLETED", "T-1")
        signed["data"]["pm_mac"] = gatesig.pm_mac(key, signed)
        forged = ev(2, "2026-12-15T01:00:00Z", "TASK_COMPLETED", "T-2")
        self.log([signed, forged])
        done = self.row("2026-12-15")["done"]
        self.assertEqual(done, 1)

    def test_corrupt_log_raises_value_error(self):
        self.log([], raw=["{not json"])
        with self.assertRaises(ValueError):
            self.hist()

    def test_missing_log_raises_os_error(self):
        with self.assertRaises(OSError):
            self.hist(2)

    def test_symlinked_log_is_refused(self):
        real = self.company / "real.jsonl"
        real.write_text("")
        (self.company / "events" / "events.jsonl").symlink_to(real)
        with self.assertRaises(OSError):
            self.hist()


class Cache(Base):
    def test_refolded_only_when_the_log_changes(self):
        self.log([ev(1, "2026-12-15T01:00:00Z", "REVIEW_PASSED", "T-1")])
        self.hist()
        calls = []
        real = history._fold
        history._fold = lambda root: calls.append(root) or real(root)
        self.addCleanup(setattr, history, "_fold", real)
        self.hist()
        self.assertEqual(calls, [])
        self.log([ev(1, "2026-12-15T01:00:00Z", "REVIEW_PASSED", "T-1"),
                  ev(2, "2026-12-15T01:00:00Z", "REVIEW_PASSED", "T-1")])
        self.assertEqual(self.row("2026-12-15")["gate_pass"], 2)
        self.assertEqual(len(calls), 1)

    def test_a_cached_fold_is_not_mutated_by_the_result(self):
        self.log([ev(1, "2026-12-15T01:00:00Z", "WORKER_STARTED", "T-1", actor="a", role="x")])
        self.hist()["workers"][0]["end"] = "mutated"
        self.assertIsNone(self.hist()["workers"][0]["end"])

    def test_running_minutes_follow_the_clock_not_the_cache(self):
        self.log([ev(1, "2026-12-15T11:00:00Z", "WORKER_STARTED", "T-1", actor="a", role="x")])
        self.assertEqual(self.row("2026-12-15")["worker_minutes"], 60.0)
        later = datetime(2026, 12, 15, 13, 0, 0, tzinfo=timezone.utc)
        today = history.history(self.company, 1, now=later)["days"][0]
        self.assertEqual(today["worker_minutes"], 120.0)


if __name__ == "__main__":
    unittest.main()
