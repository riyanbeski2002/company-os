"""RF-19: `company metrics` — exact numbers on a synthetic log with known
timestamps, cost deduped over doubled WORKER_EXITED, launches from
WORKER_STARTED, and the read-only verb."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))
sys.path.insert(0, str(HERE.parent / "tools"))

import lead_time  # noqa: E402
import metrics  # noqa: E402
import cli  # noqa: E402
import gatesig  # noqa: E402
from eventlog import EventLog  # noqa: E402

NOW = lead_time.ts("2026-11-23T00:00:00Z")


def log(*rows):
    """rows: (ts, event, actor, task, data[, project]) -> seq-numbered events."""
    out = []
    for i, r in enumerate(sorted(rows, key=lambda r: r[0]), 1):
        ts, name, actor, task, data = r[:5]
        out.append({"seq": i, "ts": ts, "event": name, "actor": actor,
                    "project": r[5] if len(r) > 5 else "p",
                    "task": task, "data": data})
    return out


def exited(ts, actor, session, cost=None, task="A", project="p"):
    data = {"session_id": session}
    if cost is not None:
        data["cost_usd_estimate"] = cost
    return (ts, "WORKER_EXITED", actor, task, data, project)


def started(ts, actor, role, task="A"):
    return (ts, "WORKER_STARTED", actor, task, {"role": role})


# Task A (created 11-01 00:00, merged 10:00, lead 10h):
#   busy 02-04 (impl), 05-06 (gate), 08-09 (impl) = 4h; riyan 06-08 = 2h;
#   nobody 4h. 2 impl launches, 1 gate, 1 failed verdict, 1 escalation.
#   The first impl session's exit is doubled: a bare one, then the real one.
# Task B (created 11-01 00:00, merged 04:00, lead 4h):
#   nobody 00-01, dependency 01-03, busy 03-04. 1 impl launch.
# Task C: created, never merged. Task D: merged in September, outside 30 days.
# Task X: another project, merged, must vanish under --project p.
EVENTS = log(
    ("2026-11-01T00:00:00Z", "TASK_CREATED", "pm", "A", {}),
    ("2026-11-01T00:00:00Z", "TASK_CREATED", "pm", "B", {}),
    ("2026-11-01T00:00:00Z", "TASK_CREATED", "pm", "C", {}),
    started("2026-11-01T02:00:00Z", "eng-A1", "backend-engineer"),
    exited("2026-11-01T04:00:00Z", "eng-A1", "s1"),
    exited("2026-11-01T04:00:00Z", "eng-A1", "s1", cost=1.5),
    started("2026-11-01T05:00:00Z", "rev-A", "code-reviewer"),
    exited("2026-11-01T06:00:00Z", "rev-A", "s2", cost=0.5),
    ("2026-11-01T06:00:00Z", "REVIEW_FAILED", "rev-A", "A", {}),
    ("2026-11-01T06:00:00Z", "ESCALATION_RAISED", "eng-A1", "A", {"id": "ESC-1"}),
    ("2026-11-01T08:00:00Z", "ESCALATION_RESOLVED", "pm", "A", {"id": "ESC-1"}),
    started("2026-11-01T08:00:00Z", "eng-A2", "backend-engineer"),
    exited("2026-11-01T09:00:00Z", "eng-A2", "s3", cost=0.25),
    ("2026-11-01T10:00:00Z", "MERGED", "pm", "A", {}),
    ("2026-11-01T01:00:00Z", "DEPENDENCY_WAITING", "pm", "B", {}),
    started("2026-11-01T03:00:00Z", "eng-B", "backend-engineer", "B"),
    exited("2026-11-01T04:00:00Z", "eng-B", "s4", cost=1.0, task="B"),
    ("2026-11-01T04:00:00Z", "MERGED", "pm", "B", {}),
    ("2026-09-01T00:00:00Z", "TASK_CREATED", "pm", "D", {}),
    started("2026-09-01T01:00:00Z", "eng-D", "backend-engineer", "D"),
    exited("2026-09-01T02:00:00Z", "eng-D", "s5", cost=2.0, task="D"),
    ("2026-09-01T02:00:00Z", "MERGED", "pm", "D", {}),
    ("2026-11-02T00:00:00Z", "TASK_CREATED", "pm", "X", {}, "other"),
    exited("2026-11-02T01:00:00Z", "eng-X", "s6", cost=9.0, task="X", project="other"),
    ("2026-11-02T02:00:00Z", "MERGED", "pm", "X", {}, "other"),
)


def rows_by_task(report):
    return {r["task"]: r for r in report["tasks"]}


class ComputeTests(unittest.TestCase):
    def setUp(self):
        self.report = metrics.compute(EVENTS, "p", now=NOW)
        self.rows = rows_by_task(self.report)

    def test_lead_time_and_idle_split_per_task(self):
        a, b = self.rows["A"], self.rows["B"]
        self.assertEqual(
            (a["lead_s"], a["busy_s"], a["riyan_s"], a["dependency_s"], a["nobody_s"]),
            (10 * 3600, 4 * 3600, 2 * 3600, 0, 4 * 3600))
        self.assertEqual(
            (b["lead_s"], b["busy_s"], b["riyan_s"], b["dependency_s"], b["nobody_s"]),
            (4 * 3600, 1 * 3600, 0, 2 * 3600, 1 * 3600))

    def test_unmerged_and_other_project_tasks_are_excluded(self):
        self.assertEqual(sorted(self.rows), ["A", "B", "D"])

    def test_launches_failures_and_escalations_per_task(self):
        a, b = self.rows["A"], self.rows["B"]
        self.assertEqual((a["impl_launches"], a["gate_launches"],
                          a["failed_verdicts"], a["escalations"]), (2, 1, 1, 1))
        self.assertEqual((b["impl_launches"], b["gate_launches"],
                          b["failed_verdicts"], b["escalations"]), (1, 0, 0, 0))

    def test_total_summary_is_exact(self):
        t = self.report["total"]
        self.assertEqual(t["merges"], 3)
        self.assertEqual(t["lead_h_median"], 4.0)          # 10h, 4h, 2h -> 4
        self.assertEqual(t["impl_launches_per_merge"], 1.33)   # (2+1+1)/3
        self.assertEqual(t["gate_launches_per_merge"], 0.33)
        self.assertEqual(t["failed_verdicts_per_merge"], 0.33)
        self.assertEqual(t["escalations_per_merge"], 0.33)
        self.assertEqual(t["impl_launches_median"], 1)
        self.assertEqual(t["cost_usd_total"], 5.25)         # 1.5+.5+.25+1+2
        self.assertEqual(t["cost_usd_per_merge"], 1.75)

    def test_last_30_days_cohort_drops_the_old_merge_and_its_cost(self):
        c = self.report["last_30_days"]
        self.assertEqual(c["merges"], 2)
        self.assertEqual(c["lead_h_median"], 7.0)           # 10h, 4h
        self.assertEqual(c["cost_usd_total"], 3.25)
        self.assertEqual(c["cost_usd_per_merge"], 1.625)

    def test_since_windows_merges_and_costs(self):
        r = metrics.compute(EVENTS, "p", since="2026-10-01", now=NOW)
        self.assertEqual(sorted(rows_by_task(r)), ["A", "B"])
        self.assertEqual(r["total"]["cost_usd_per_merge"], 1.625)
        self.assertEqual(r["since"], "2026-10-01")

    def test_bad_since_raises_value_error(self):
        with self.assertRaises(ValueError):
            metrics.compute(EVENTS, "p", since="yesterday", now=NOW)

    def test_no_project_includes_every_project(self):
        r = metrics.compute(EVENTS, now=NOW)
        self.assertEqual(sorted(rows_by_task(r)), ["A", "B", "D", "X"])
        self.assertEqual(r["total"]["cost_usd_total"], 14.25)

    def test_shares_agree_with_lead_time_analyse(self):
        nov = [e for e in EVENTS if e["project"] == "p" and e.get("task") != "D"]
        theirs = lead_time.analyse(nov)["2026-11"]
        ours = metrics.compute(nov, "p", now=NOW)["total"]
        for k in ("busy", "riyan", "dependency", "nobody"):
            self.assertEqual(ours[f"share_{k}_pct"], theirs[f"share_{k}_pct"], k)

    def test_empty_log(self):
        r = metrics.compute([], now=NOW)
        self.assertEqual(r["total"], {"merges": 0, "cost_usd_total": 0})
        self.assertEqual(r["tasks"], [])


class CostAndLaunchTests(unittest.TestCase):
    def test_a_duplicated_worker_exited_does_not_change_cost(self):
        base = [e for e in EVENTS if e["project"] == "p"]
        once = metrics.compute(base, "p", now=NOW)["total"]["cost_usd_total"]
        dup = base + [dict(e, seq=100 + i) for i, e in enumerate(base)
                      if e["event"] == "WORKER_EXITED"
                      and (e["data"] or {}).get("cost_usd_estimate")]
        again = metrics.compute(dup, "p", now=NOW)["total"]["cost_usd_total"]
        self.assertEqual(once, again)

    def test_launches_come_from_worker_started_not_worker_exited(self):
        ev = log(
            ("2026-11-01T00:00:00Z", "TASK_CREATED", "pm", "A", {}),
            started("2026-11-01T01:00:00Z", "eng", "backend-engineer"),
            exited("2026-11-01T02:00:00Z", "eng", "s1"),
            exited("2026-11-01T02:00:00Z", "eng", "s1", cost=1.0),
            exited("2026-11-01T02:30:00Z", "ghost", "s9", cost=1.0),  # no start
            ("2026-11-01T03:00:00Z", "MERGED", "pm", "A", {}),
        )
        row = metrics.compute(ev, "p", now=NOW)["tasks"][0]
        self.assertEqual(row["impl_launches"], 1)

    def test_gate_group_launch_counts_once_per_task_it_covers(self):
        ev = log(
            ("2026-11-01T00:00:00Z", "TASK_CREATED", "pm", "A", {}),
            ("2026-11-01T00:00:00Z", "TASK_CREATED", "pm", "B", {}),
            ("2026-11-01T01:00:00Z", "WORKER_STARTED", "qa", None,
             {"role": "qa-engineer", "tasks": ["A", "B"]}),
            ("2026-11-01T02:00:00Z", "MERGED", "pm", "A", {}),
            ("2026-11-01T02:00:00Z", "MERGED", "pm", "B", {}),
        )
        rows = rows_by_task(metrics.compute(ev, "p", now=NOW))
        self.assertEqual((rows["A"]["gate_launches"], rows["B"]["gate_launches"]), (1, 1))


class VerbTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / ".company"
        (self.root / "events").mkdir(parents=True)
        with open(self.root / "events" / "events.jsonl", "w") as f:
            for e in EVENTS:
                f.write(json.dumps(e, sort_keys=True) + "\n")
        # The first command on a project bootstraps signing (appends to the
        # log, for every verb); do it here so the tests see only the verb.
        gatesig.load_key(self.root, create=True)

    def run_verb(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main(["--root", str(self.root), "metrics", *argv])
                code = 0
            except SystemExit as e:
                code = e.code or 0
        return code, out.getvalue(), err.getvalue()

    def test_registered_with_flags(self):
        import argparse
        import verbs
        p = argparse.ArgumentParser()
        verbs.register_all(p.add_subparsers(dest="cmd"))
        a = p.parse_args(["metrics", "--project", "p", "--since", "2026-10-01", "--json"])
        self.assertEqual((a.project, a.since, a.json), ("p", "2026-10-01", True))

    def test_json_output_has_the_report(self):
        code, out, _ = self.run_verb("--project", "p", "--json")
        self.assertEqual(code, 0)
        rep = json.loads(out)
        self.assertEqual(rep["total"]["merges"], 3)
        self.assertEqual(sorted(rep), ["last_30_days", "project", "since", "tasks", "total"])

    def test_text_output_and_bad_since(self):
        code, out, _ = self.run_verb("--project", "p")
        self.assertEqual(code, 0)
        self.assertIn("cost_usd_per_merge", out)
        code, _, err = self.run_verb("--since", "nope")
        self.assertEqual(code, 1)
        self.assertIn("--since must be YYYY-MM-DD", err)

    def test_verb_does_not_modify_the_log(self):
        path = self.root / "events" / "events.jsonl"
        before = path.read_bytes()
        self.run_verb("--project", "p", "--json")
        self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
