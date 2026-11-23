"""A-8: one WORKER_EXITED per worker session. The SessionEnd hook fires before
the launcher writes its own exit, so it must stay silent while the launcher
lives; costs readers collapse historical doubles."""

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

spec = importlib.util.spec_from_file_location(
    "emit_exit", HERE.parent / "hooks" / "emit_exit.py")
emit_exit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(emit_exit)

import costs  # noqa: E402
import worker  # noqa: E402
from eventlog import EventLog  # noqa: E402


def _dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


class TestHookDefersToLiveLauncher(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / ".company"
        (self.root / "tasks").mkdir(parents=True)
        (self.root / "events").mkdir(parents=True)
        (self.root / "tasks" / "T-1.json").write_text(
            json.dumps({"id": "T-1", "project": "proj", "owner": "pm"}))

    def tearDown(self):
        self.tmp.cleanup()

    def _fire(self, launcher_pid):
        env = {"COMPANY_TASK": "T-1", "COMPANY_ROOT": str(self.root),
               "COMPANY_ACTOR": "eng-1"}
        if launcher_pid is not None:
            env["COMPANY_LAUNCHER_PID"] = str(launcher_pid)
        with mock.patch.dict("os.environ", env, clear=False), \
             mock.patch("sys.stdin", io.StringIO(json.dumps({"session_id": "s1"}))), \
             self.assertRaises(SystemExit):
            if launcher_pid is None:
                os.environ.pop("COMPANY_LAUNCHER_PID", None)
            emit_exit.main()
        return [e for e in EventLog(self.root).read() if e["event"] == "WORKER_EXITED"]

    def test_silent_while_launcher_is_alive(self):
        self.assertEqual(self._fire(os.getpid()), [])

    def test_writes_one_when_launcher_pid_is_dead(self):
        self.assertEqual(len(self._fire(_dead_pid())), 1)

    def test_writes_one_when_var_absent(self):
        self.assertEqual(len(self._fire(None)), 1)

    def test_permission_error_counts_as_alive(self):
        with mock.patch("os.kill", side_effect=PermissionError):
            self.assertEqual(self._fire(1), [])


def _exit(seq, session_id, tokens=None, actor="eng-1"):
    data = {"session_id": session_id, "exit_code": 0}
    if tokens:
        data["tokens"] = tokens
        data["cost_usd_estimate"] = 0.5
    return {"seq": seq, "event": "WORKER_EXITED", "actor": actor,
            "project": "proj", "task": "T-1", "data": data}


TOK = {"input": 1, "output": 100, "cache_read": 10, "cache_creation": 5}


class TestDedupeWorkerExits(unittest.TestCase):
    def test_keeps_the_later_token_carrying_exit(self):
        stub, real = _exit(2, "s1"), _exit(3, "s1", TOK)
        started = {"seq": 1, "event": "WORKER_STARTED", "actor": "eng-1"}
        out = costs.dedupe_worker_exits([started, stub, real])
        self.assertEqual(out, [started, real])

    def test_exits_without_session_id_all_kept(self):
        a, b = _exit(1, None), _exit(2, None)
        self.assertEqual(costs.dedupe_worker_exits([a, b]), [a, b])

    def test_distinct_actors_with_same_session_id_both_kept(self):
        a, b = _exit(1, "s1", actor="x"), _exit(2, "s1", actor="y")
        self.assertEqual(costs.dedupe_worker_exits([a, b]), [a, b])

    def test_aggregate_totals_match_single_exit_log(self):
        single = [_exit(3, "s1", TOK)]
        doubled = [_exit(2, "s1"), _exit(3, "s1", TOK)]
        self.assertEqual(costs.aggregate(doubled), costs.aggregate(single))
        self.assertEqual(costs.aggregate(single)["by_actor"]["eng-1"]["runs"], 1)


class TestBuildEnvLauncherPid(unittest.TestCase):
    def test_build_env_sets_launcher_pid(self):
        with tempfile.TemporaryDirectory() as t:
            env = worker.build_env(Path(t), Path(t) / ".company",
                                   {"id": "T-1"}, "eng-1", Path(t))
        self.assertEqual(env["COMPANY_LAUNCHER_PID"], str(os.getpid()))


if __name__ == "__main__":
    unittest.main()
