"""`company status --json` carries running_workers and last_activity, and the
fields it already had are unchanged."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

from eventlog import EventLog, make_event  # noqa: E402

CLI = ROOT / "tools" / "company" / "cli.py"
OLD_KEYS = {"project", "progress", "progress_pct", "tasks", "escalations", "stalled",
            "early_warning", "branch_moved_after_ready"}


class StatusJson(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / ".company"
        (self.root / "events").mkdir(parents=True)
        self.log = EventLog(self.root)

    def add(self, event, actor, project="p", task=None, data=None):
        self.log.append(make_event(event=event, actor=actor, project=project, task=task,
                                   data=data))

    def status(self, *args) -> dict:
        env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
        r = subprocess.run([sys.executable, str(CLI), "--root", str(self.root), "status",
                            "--json", *args], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_an_empty_log_has_no_workers_and_no_activity(self):
        out = self.status()
        self.assertEqual((out["running_workers"], out["last_activity"]), ([], None))
        self.assertLessEqual(OLD_KEYS, set(out))

    def test_running_workers_are_started_minus_exited(self):
        self.add("TASK_CREATED", "company-pm", task="T-1", data={"title": "one"})
        self.add("WORKER_STARTED", "w1", task="T-1", data={"role": "backend-engineer"})
        self.add("WORKER_STARTED", "w2", task="T-1", data={"role": "code-reviewer"})
        self.add("WORKER_EXITED", "w1", task="T-1", data={"exit_code": 0})
        out = self.status()
        self.assertEqual([(w["actor"], w["role"], w["task"]) for w in out["running_workers"]],
                         [("w2", "code-reviewer", "T-1")])
        self.assertEqual(set(out["running_workers"][0]),
                         {"actor", "role", "task", "started_at"})
        self.assertEqual(out["last_activity"], self.log.read()[-1]["ts"])
        self.assertLessEqual(OLD_KEYS, set(out))

    def test_running_workers_follow_the_project_filter(self):
        self.add("WORKER_STARTED", "w1", project="p", data={"role": "a"})
        self.add("WORKER_STARTED", "w2", project="q", data={"role": "b"})
        self.assertEqual([w["actor"] for w in self.status("--project", "q")["running_workers"]],
                         ["w2"])


if __name__ == "__main__":
    unittest.main()
