"""`task advance --to DONE` for a task that has a branch needs the MERGED
event `company integrate` writes. Gates and tests alone said "done" for work
that was never merged: the task closed, its branch was cleaned up, and main
never got the change. A task with no branch (tier 0/1) has nothing to merge."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import gatesig  # noqa: E402
import taskstate  # noqa: E402
from eventlog import EventLog, make_event  # noqa: E402

CLI = HERE.parent / "tools" / "company" / "cli.py"


class TestDoneNeedsMerged(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / ".company"
        for d in ("events", "tasks", "projects"):
            (self.root / d).mkdir(parents=True)
        self.log = EventLog(self.root)
        self.sign = gatesig.pm_signer(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def _define(self, tid, **data):
        self.log.append(make_event(event="TASK_CREATED", actor="company-pm", project="p",
                                   task=tid, data={"title": "x", "owner": "be-1",
                                                   "gates": [], **data}),
                        finalize=self.sign)
        self.log.append(make_event(event="IMPLEMENTATION_READY", actor="be-1", project="p",
                                   task=tid, evidence={"commit": "abc1234"}))
        self.log.append(make_event(event="TEST_RUN", actor="be-1", project="p", task=tid,
                                   data={"exit_code": 0}, evidence={"log": "t"}))

    def _merged(self, tid):
        self.log.append(make_event(event="MERGED", actor="integration", project="p", task=tid,
                                   data={"into": "integration"}, evidence={"commit": "def5678"}),
                        finalize=self.sign)

    def _advance(self, tid):
        env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
        env["COMPANY_PROJECT"] = "p"
        r = subprocess.run([sys.executable, str(CLI), "--root", str(self.root),
                            "task", "advance", tid, "--to", "DONE"],
                           capture_output=True, text=True, env=env)
        return r, taskstate.load(self.root)[tid]

    def _blocked(self):
        return [e for e in self.log.read() if e["event"] == "TASK_BLOCKED"]

    def test_a_branch_task_never_merged_is_refused_naming_integrate(self):
        self._define("T-1", branch="task/1-x")
        r, task = self._advance("T-1")
        self.assertEqual(r.returncode, 3, r.stderr)
        reasons = json.loads(r.stdout)["reasons"]
        self.assertTrue(any("integrate" in x for x in reasons), reasons)
        [blocked] = self._blocked()
        self.assertEqual(blocked["data"]["attempted_transition"], "DONE")
        self.assertTrue(any("integrate" in x for x in blocked["data"]["reasons"]))
        self.assertNotEqual(task["status"], "DONE")

    def test_a_worktree_alone_also_counts_as_a_branch_task(self):
        self._define("T-1", worktree="/nowhere/T-1")
        r, _ = self._advance("T-1")
        self.assertEqual(r.returncode, 3, r.stderr)

    def test_integrate_then_advance_still_reaches_done(self):
        self._define("T-1", branch="task/1-x")
        self._merged("T-1")
        r, task = self._advance("T-1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(task["status"], "DONE")
        self.assertFalse(self._blocked())

    def test_a_task_without_a_branch_is_unaffected(self):
        self._define("T-0")
        r, task = self._advance("T-0")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(task["status"], "DONE")

    def test_an_unsigned_merged_event_does_not_count(self):
        self._define("T-1", branch="task/1-x")
        with open(self.log.path, "a") as fh:
            fh.write(json.dumps({"ts": "t", "event": "MERGED", "actor": "be-1", "project": "p",
                                 "task": "T-1", "seq": len(self.log.read()) + 1,
                                 "data": {}, "evidence": {"commit": "forged"}}) + "\n")
        r, _ = self._advance("T-1")
        self.assertEqual(r.returncode, 3, r.stderr)


if __name__ == "__main__":
    unittest.main()
