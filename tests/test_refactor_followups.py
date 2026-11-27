"""Refactor-v3 follow-ups (master tracker W-01..W-04)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "tools" / "company" / "cli.py"
sys.path.insert(0, str(ROOT / "tools" / "company"))

import render  # noqa: E402
import taskstate  # noqa: E402
import worker  # noqa: E402
from eventlog import EventLog, make_event  # noqa: E402


def ev(seq, event, task="T-1", data=None, actor="pm"):
    return {"seq": seq, "ts": "2026-11-26T00:00:00Z", "event": event,
            "actor": actor, "project": "p", "task": task, "data": data or {}}


class GateLaunchDoesNotMoveStatus(unittest.TestCase):
    """W-02: a solo gate's WORKER_STARTED repainted a READY task IN_PROGRESS."""

    def test_gate_start_keeps_implementation_ready(self):
        for role in taskstate.GATE_ROLES:
            t = taskstate.fold([ev(1, "TASK_CREATED", data={"title": "t"}),
                                ev(2, "IMPLEMENTATION_READY"),
                                ev(3, "WORKER_STARTED", actor=f"{role}-1",
                                   data={"role": role})])["T-1"]
            self.assertEqual(t["status"], "IMPLEMENTATION_READY", role)
            self.assertEqual(t["worker_roles"], {f"{role}-1": role})

    def test_implementer_start_still_means_in_progress(self):
        t = taskstate.fold([ev(1, "TASK_CREATED", data={"title": "t"}),
                            ev(2, "WORKER_STARTED", actor="backend-engineer-1",
                               data={"role": "backend-engineer"})])["T-1"]
        self.assertEqual(t["status"], "IN_PROGRESS")


class RefusedMergeIsNotATaskBlocker(unittest.TestCase):
    """W-02: a refused integrate marked the task BLOCKED; it needed a manual
    `task advance` after every refusal although its gates still stood."""

    def events(self):
        return [ev(1, "TASK_CREATED", data={"title": "t"}),
                ev(2, "IMPLEMENTATION_READY"),
                ev(3, "TASK_BLOCKED", data={"stage": "integration",
                                            "reason": "diff outside owned globs"})]

    def test_status_kept_and_refusal_recorded(self):
        t = taskstate.fold(self.events())["T-1"]
        self.assertEqual(t["status"], "IMPLEMENTATION_READY")
        self.assertEqual(t["integration_blocked"],
                         {"seq": 3, "reason": "diff outside owned globs"})

    def test_status_board_still_shows_it(self):
        t = taskstate.fold(self.events())["T-1"]
        out = render.status("p", [t], [])
        self.assertIn("merge refused: diff outside owned globs", out)
        self.assertRegex(out, r"Blocked\s+T-1")

    def test_merge_clears_it(self):
        t = taskstate.fold(self.events() + [ev(4, "MERGED")])["T-1"]
        self.assertNotIn("integration_blocked", t)
        self.assertEqual(t["status"], "MERGED")

    def test_other_blockers_still_block(self):
        t = taskstate.fold([ev(1, "TASK_CREATED", data={"title": "t"}),
                            ev(2, "TASK_BLOCKED", data={"reason": "no test db"})])["T-1"]
        self.assertEqual(t["status"], "BLOCKED")


class WorkersCannotReadTheLogLock(unittest.TestCase):
    """W-03 (RF-09 LOW): an escaped child could flock events/.lock and time
    out every launcher append."""

    def test_lock_in_deny_read_for_every_role(self):
        with tempfile.TemporaryDirectory() as d:
            root, wt = Path(d) / ".company", Path(d) / "wt"
            wt.mkdir()
            for role in ("backend-engineer", "qa-engineer"):
                deny = worker.sandbox_settings(root, wt, role)["sandbox"]["filesystem"]["denyRead"]
                self.assertIn(str(root.resolve() / "events" / ".lock"), deny)


class InitDoesNotListSecretsForWorktrees(unittest.TestCase):
    """W-04: init still put .env/.env.local in .worktreeinclude (ESC-025)."""

    def test_no_env_in_worktreeinclude(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
            r = subprocess.run([sys.executable, str(CLI), "--root", str(repo / ".company"),
                                "init"], cwd=repo, env=env, capture_output=True, text=True,
                               timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            inc = repo / ".worktreeinclude"
            lines = inc.read_text().split() if inc.exists() else []
            self.assertNotIn(".env", lines)
            self.assertNotIn(".env.local", lines)
            # workers' spooled events are runtime state, never committed
            self.assertIn(".company/outbox/", (repo / ".gitignore").read_text().split())


class RunWaitsForALiveDependency(unittest.TestCase):
    """W-01: RF-14 reported ready and published a contract, then committed
    again; RF-15/RF-16 launched off the contract had to re-merge it."""

    def test_contract_with_live_worker_waits(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / ".company"
            log = EventLog(root)
            for e in (make_event(event="TASK_CREATED", actor="pm", project="p", task="A",
                                 data={"title": "a", "tier": 2}),
                      make_event(event="TASK_CREATED", actor="pm", project="p", task="B",
                                 data={"title": "b", "tier": 2, "depends_on": ["A"]}),
                      make_event(event="CONTRACT_PUBLISHED", actor="backend-engineer-1",
                                 project="p", task="A", data={"name": "a-ready"},
                                 evidence={"file": "api.md"})):
                log.append(e)
            wdir = root / "state" / "workers" / "backend-engineer-1"
            wdir.mkdir(parents=True)
            (wdir / "pid").write_text(str(os.getpid()))  # alive: this process
            (wdir / "started_task").write_text("A")
            env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
            r = subprocess.run([sys.executable, str(CLI), "--root", str(root), "run", "B",
                                "--role", "backend-engineer", "--dry-run"],
                               cwd=d, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
            out = json.loads(r.stdout)
            self.assertEqual(out["still_running"], ["A"])
            last = log.read()[-1]
            self.assertEqual(last["event"], "DEPENDENCY_WAITING")
            self.assertIn("still running", last["data"]["reason"])


if __name__ == "__main__":
    unittest.main()
