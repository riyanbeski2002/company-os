"""R9: one orchestrator per checkout — a session lock the orchestration verbs
check. A second session is refused (exit 3), a stale lock is taken, a worker
or an identity-less caller is never checked."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import sessions  # noqa: E402

CLI = HERE.parent / "tools" / "company" / "cli.py"


class TestOrchestratorModule(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / ".company"

    def tearDown(self):
        self.tmp.cleanup()

    def _age(self, seconds):
        p = self.root / "state" / "orchestrator.json"
        rec = json.loads(p.read_text())
        rec["ts"] -= seconds
        p.write_text(json.dumps(rec))

    def test_acquire_writes_the_lock_record(self):
        rec = sessions.acquire_orchestrator(self.root, "pm-a")
        on_disk = json.loads((self.root / "state" / "orchestrator.json").read_text())
        self.assertEqual(on_disk, rec)
        self.assertEqual(set(rec), {"actor", "ts", "host", "take_over_reason"})
        self.assertEqual(sessions.orchestrator(self.root)["actor"], "pm-a")

    def test_no_lock_means_no_holder(self):
        self.assertIsNone(sessions.orchestrator(self.root))

    def test_second_actor_is_refused_naming_the_holder(self):
        sessions.acquire_orchestrator(self.root, "pm-a")
        with self.assertRaises(sessions.OrchestratorHeld) as cm:
            sessions.acquire_orchestrator(self.root, "pm-b")
        self.assertEqual(cm.exception.holder["actor"], "pm-a")

    def test_holder_refreshes_its_own_lock(self):
        sessions.acquire_orchestrator(self.root, "pm-a")
        self._age(600)
        sessions.acquire_orchestrator(self.root, "pm-a")
        self.assertLess(sessions.orchestrator(self.root)["age_s"], 5)

    def test_stale_lock_is_not_a_holder_and_is_taken(self):
        sessions.acquire_orchestrator(self.root, "pm-a")
        self._age(sessions.STALE_AFTER_S + 5)
        self.assertIsNone(sessions.orchestrator(self.root))
        sessions.acquire_orchestrator(self.root, "pm-b")
        self.assertEqual(sessions.orchestrator(self.root)["actor"], "pm-b")

    def test_take_over_records_the_reason(self):
        sessions.acquire_orchestrator(self.root, "pm-a")
        rec = sessions.acquire_orchestrator(self.root, "pm-b", take_over="pm-a hung")
        self.assertEqual(rec["take_over_reason"], "pm-a hung")
        holder = sessions.orchestrator(self.root)
        self.assertEqual((holder["actor"], holder["take_over_reason"]), ("pm-b", "pm-a hung"))

    def test_release_only_by_the_holder(self):
        sessions.acquire_orchestrator(self.root, "pm-a")
        self.assertFalse(sessions.release_orchestrator(self.root, "pm-b"))
        self.assertIsNotNone(sessions.orchestrator(self.root))
        self.assertTrue(sessions.release_orchestrator(self.root, "pm-a"))
        self.assertIsNone(sessions.orchestrator(self.root))
        self.assertFalse(sessions.release_orchestrator(self.root, "pm-a"))


class TestOrchestratorCLI(unittest.TestCase):
    """`staff` is the probe verb: with no plan it dies with exit 1 *after* the
    orchestrator check, so exit 3 means refused and exit 1 means it passed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / ".company"
        for d in ("events", "tasks", "projects", "state"):
            (self.root / d).mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *args, **env_extra):
        env = dict(os.environ)
        env.pop("COMPANY_ACTOR", None)
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        env.update(env_extra)
        return subprocess.run(
            [sys.executable, str(CLI), "--root", str(self.root), *args],
            capture_output=True, text=True, env=env)

    def _staff(self, **env):
        return self._run("staff", "--project", "p", **env)

    def _hold(self, actor):
        r = self._run("session", "announce", "--orchestrator", "--actor", actor)
        self.assertEqual(r.returncode, 0, r.stderr)

    def _lock(self):
        return json.loads((self.root / "state" / "orchestrator.json").read_text())

    def test_verb_acquires_then_second_session_is_refused(self):
        self.assertEqual(self._staff(CLAUDE_CODE_SESSION_ID="pm-a").returncode, 1)
        self.assertEqual(self._lock()["actor"], "pm-a")
        r = self._staff(CLAUDE_CODE_SESSION_ID="pm-b")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("pm-a", r.stderr)
        self.assertIn("ago", r.stderr)
        self.assertIn('company session announce --orchestrator --take-over', r.stderr)
        self.assertEqual(self._lock()["actor"], "pm-a")

    def test_every_orchestration_verb_checks(self):
        self._hold("pm-a")
        for argv in (["staff", "--project", "p"], ["run", "T-1", "--role", "backend-engineer"],
                     ["gate-group", "g", "--role", "code-reviewer"],
                     ["integrate", "--task", "T-1"], ["waive", "--list"]):
            r = self._run(*argv, CLAUDE_CODE_SESSION_ID="pm-b")
            self.assertEqual(r.returncode, 3, (argv, r.stderr))

    def test_stale_lock_is_taken_by_the_verb(self):
        self._hold("pm-a")
        lock = self._lock()
        lock["ts"] -= sessions.STALE_AFTER_S + 5
        (self.root / "state" / "orchestrator.json").write_text(json.dumps(lock))
        self.assertEqual(self._staff(CLAUDE_CODE_SESSION_ID="pm-b").returncode, 1)
        self.assertEqual(self._lock()["actor"], "pm-b")

    def test_announce_refused_without_take_over_then_records_reason(self):
        self._hold("pm-a")
        r = self._run("session", "announce", "--orchestrator", "--actor", "pm-b")
        self.assertEqual(r.returncode, 3, r.stderr)
        r = self._run("session", "announce", "--orchestrator", "--actor", "pm-b",
                      "--take-over", "pm-a is wedged")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._lock()["take_over_reason"], "pm-a is wedged")
        self.assertEqual(self._lock()["actor"], "pm-b")

    def test_worker_env_skips_the_check(self):
        self._hold("pm-a")
        r = self._staff(COMPANY_ACTOR="backend-1", CLAUDE_CODE_SESSION_ID="pm-b")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(self._lock()["actor"], "pm-a")

    def test_detached_child_passes_as_the_holder(self):
        # A detached child inherits the PM's $CLAUDE_CODE_SESSION_ID, so it is
        # the holder — it passes and refreshes rather than being refused.
        self._hold("pm-a")
        before = self._lock()["ts"]
        time.sleep(0.05)
        r = self._staff(CLAUDE_CODE_SESSION_ID="pm-a")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertGreater(self._lock()["ts"], before)

    def test_no_identity_no_check(self):
        self._hold("pm-a")
        r = self._staff()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(self._lock()["actor"], "pm-a")

    def test_list_shows_holder_and_done_releases(self):
        self._hold("pm-a")
        out = json.loads(self._run("session", "list").stdout)
        self.assertEqual(out["orchestrator"]["actor"], "pm-a")
        out = json.loads(self._run("session", "done", "--actor", "pm-b").stdout)
        self.assertFalse(out["released_orchestrator"])
        out = json.loads(self._run("session", "done", "--actor", "pm-a").stdout)
        self.assertTrue(out["released_orchestrator"])
        self.assertIsNone(json.loads(self._run("session", "list").stdout)["orchestrator"])


if __name__ == "__main__":
    unittest.main()
