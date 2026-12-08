"""TC2-07: `company run` treats a MERGED dependency as met (its code is on
main), and an evidenced TASK_COMPLETED after MERGED upgrades the task to DONE.
TC2-05 was refused with DEPENDENCY_WAITING on TC2-04 while TC2-04 was MERGED."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "tools" / "company" / "cli.py"
sys.path.insert(0, str(ROOT / "tools" / "company"))

import taskstate  # noqa: E402
from eventlog import EventLog, make_event  # noqa: E402


def ev(seq, event, task="T-1", data=None, actor="pm"):
    return {"seq": seq, "ts": "2026-12-08T00:00:00Z", "event": event,
            "actor": actor, "project": "p", "task": task, "data": data or {}}


def status_of(*events):
    return taskstate.fold([ev(1, "TASK_CREATED", data={"title": "t"}), *events])["T-1"]["status"]


class TestTaskCompletedAfterMerged(unittest.TestCase):
    def test_task_completed_after_merged_moves_to_done(self):
        self.assertEqual(status_of(ev(2, "MERGED"), ev(3, "TASK_COMPLETED")), "DONE")

    def test_merged_after_done_stays_done(self):
        self.assertEqual(status_of(ev(2, "TASK_COMPLETED"), ev(3, "MERGED")), "DONE")

    def test_merged_without_task_completed_stays_merged(self):
        self.assertEqual(status_of(ev(2, "MERGED"), ev(3, "WORKER_STARTED",
                                   data={"role": "backend-engineer"})), "MERGED")

    def test_task_completed_does_not_reopen_abandoned(self):
        self.assertEqual(status_of(ev(2, "STATUS_CHANGED", data={"to": "ABANDONED"}),
                                   ev(3, "TASK_COMPLETED")), "ABANDONED")

    def test_done_is_not_reached_without_task_completed(self):
        self.assertNotEqual(status_of(ev(2, "MERGED"), ev(3, "MERGED")), "DONE")


class TestRunDependencyMet(unittest.TestCase):
    def run_b(self, dep_events):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name) / ".company"
        # A worker's shell carries COMPANY_OUTBOX, which makes append() spool
        # to the launcher's outbox instead of this log (B was then never
        # created: "no such task", exit 1). Same strip as the subprocess env.
        env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        log = EventLog(root)
        for e in (make_event(event="TASK_CREATED", actor="pm", project="p", task="A",
                             data={"title": "a", "tier": 2}),
                  make_event(event="TASK_CREATED", actor="pm", project="p", task="B",
                             data={"title": "b", "tier": 2, "depends_on": ["A"]}),
                  *dep_events):
            log.append(e)
        return subprocess.run([sys.executable, str(CLI), "--root", str(root), "run", "B",
                               "--role", "backend-engineer", "--dry-run",
                               "--verify", "true"],
                              cwd=d.name, env=env, capture_output=True, text=True, timeout=60)

    def test_merged_dependency_launches_without_force(self):
        r = self.run_b([make_event(event="MERGED", actor="pm", project="p", task="A",
                                   evidence={"commit": "abc1234"})])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("waiting_on", r.stdout)

    def test_unmerged_dependency_still_refuses(self):
        r = self.run_b([])
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["waiting_on"], ["A"])


if __name__ == "__main__":
    unittest.main()
