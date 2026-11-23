"""22 Nov: all four refactor-v3 workers finished their code and could not
commit. The suite failed inside a worker (inherited COMPANY_ACTOR, sandboxed
port binding), and their `blocked` result never reached the event log, so the
tasks read IN_PROGRESS for 25h."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "company"))

import taskstate  # noqa: E402
import worker  # noqa: E402
from eventlog import EventLog, make_event  # noqa: E402


class ImplementerBlockedIsLogged(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.addCleanup(self._d.cleanup)
        self.root = Path(self._d.name)
        self.log = EventLog(self.root)
        self.log.append(make_event(event="TASK_CREATED", actor="pm", project="p",
                                   task="T-1", data={"title": "t"}))
        self.log.append(make_event(event="WORKER_STARTED", actor="backend-engineer-1",
                                   project="p", task="T-1", data={}))

    def test_blocked_result_records_task_blocked_with_reason(self):
        res = {"structured_output": {"blocked": True, "blocked_reason": "pre-commit fails",
                                     "summary": "s"}}
        self.assertTrue(worker.record_implementer_blocked(
            self.log, "backend-engineer-1", {"id": "T-1", "project": "p"}, res))
        ev = self.log.read()[-1]
        self.assertEqual((ev["event"], ev["data"]["reason"]), ("TASK_BLOCKED", "pre-commit fails"))
        self.assertEqual(taskstate.fold(self.log.read())["T-1"]["status"], "BLOCKED")

    def test_unblocked_or_missing_output_records_nothing(self):
        for res in ({"structured_output": {"blocked": False, "summary": "s"}},
                    {"structured_output": None}, {}):
            self.assertFalse(worker.record_implementer_blocked(
                self.log, "backend-engineer-1", {"id": "T-1", "project": "p"}, res))
        self.assertEqual(len(self.log.read()), 2)


class TestRunnerHasNoAmbientIdentity(unittest.TestCase):
    def test_company_vars_are_cleared_before_the_suite_runs(self):
        with tempfile.TemporaryDirectory() as d:
            tools, tests = Path(d) / "tools", Path(d) / "tests"
            tools.mkdir(); tests.mkdir()
            (tools / "test.sh").write_text((ROOT / "tools" / "test.sh").read_text())
            (tests / "test_env.py").write_text(
                "import os, unittest\n"
                "class E(unittest.TestCase):\n"
                "    def test_clean(self):\n"
                "        self.assertEqual([k for k in os.environ if k.startswith('COMPANY_')], [])\n")
            env = {**os.environ, "COMPANY_ACTOR": "backend-engineer-1", "COMPANY_TASK": "T-1"}
            r = subprocess.run(["sh", str(tools / "test.sh")], env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_hook_and_verify_both_use_the_runner(self):
        self.assertIn("tools/test.sh", (ROOT / "tools" / "git-hooks" / "pre-commit").read_text())
        self.assertIn("verify: sh tools/test.sh",
                      (ROOT / ".company" / "config" / "project.yaml").read_text())


if __name__ == "__main__":
    unittest.main()
