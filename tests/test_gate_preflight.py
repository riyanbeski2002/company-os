"""Launch preflight (A-10, ESC-022(4), R4): `company run` / `gate-group` refuse a
gate that should be grouped, a gate of a branch that moved after
IMPLEMENTATION_READY, and a relaunch after two environment failures. Each
refusal is exit 3 with a JSON body naming the fix; an explicit override launches.
`worker.launch` is mocked: a refusal must never reach it."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import cli  # noqa: E402
import escalations  # noqa: E402
import gatesig  # noqa: E402
import stopline  # noqa: E402
import worker  # noqa: E402
from eventlog import EventLog, make_event  # noqa: E402


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def _ev(seq, event, task="T-1", actor="a", **data):
    return {"seq": seq, "event": event, "task": task, "actor": actor, "data": data}


class Repo(unittest.TestCase):
    """A real git repo with one branch per task, and an event log."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name).resolve()
        self.root = self.repo / ".company"
        (self.root / "events").mkdir(parents=True)
        self.key = gatesig.load_key(self.root, create=True)
        self.log = EventLog(self.root)
        _git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "f").write_text("0")
        _git(self.repo, "add", "f")
        _git(self.repo, "commit", "-qm", "base")

    def task(self, tid, group=None, ready=True):
        """A task on its own branch; with `ready`, IMPLEMENTATION_READY at its tip."""
        branch = f"task/{tid.lower()}"
        _git(self.repo, "branch", branch, "main")
        self.log.append(make_event(
            event="TASK_CREATED", actor="pm", project="p", task=tid,
            data={"title": tid, "branch": branch, "base": "main", "project": "p",
                  **({"gate_group": group} if group else {})}),
            finalize=gatesig.sign_pm(self.key))
        if ready:
            self.ready(tid)
        return branch

    def tip(self, tid):
        return _git(self.repo, "rev-parse", f"task/{tid.lower()}")

    def ready(self, tid):
        self.log.append(make_event(event="IMPLEMENTATION_READY", actor="eng", project="p",
                                   task=tid, evidence={"commit": self.tip(tid)}))
        self.log.append(make_event(event="TEST_RUN", actor="eng", project="p", task=tid,
                                   data={"cmd": "t", "exit_code": 0},
                                   evidence={"commit": self.tip(tid)}))

    def commit_on(self, tid):
        """Advance the task branch by a commit, without checking it out."""
        branch = f"task/{tid.lower()}"
        commit = _git(self.repo, "commit-tree", f"{branch}^{{tree}}", "-p", branch, "-m", "more")
        _git(self.repo, "update-ref", f"refs/heads/{branch}", commit)

    def run_cli(self, *argv):
        out = io.StringIO()
        launch = mock.Mock(return_value={"is_error": False, "ok": True})
        launch_group = mock.Mock(return_value={"is_error": False, "ok": True})
        with mock.patch.object(worker, "launch", launch), \
                mock.patch.object(worker, "launch_group", launch_group), \
                contextlib.redirect_stdout(out), \
                self.assertRaises(SystemExit) as ctx:
            cli.main(["--root", str(self.root), *argv, *(["--verify", "true"] if argv[0] in ("run", "gate-group") else [])])
        try:
            body = json.loads(out.getvalue())
        except ValueError:
            body = out.getvalue()
        return ctx.exception.code, body, launch, launch_group


class TestSoloGateGrouping(Repo):
    def test_group_of_two_refuses_and_names_gate_group(self):
        self.task("T-1", group="g"), self.task("T-2", group="g")
        code, body, launch, _ = self.run_cli("run", "T-1", "--role", "code-reviewer")
        self.assertEqual(code, 3)
        self.assertIn("company gate-group g --role code-reviewer", body["fix"])
        self.assertIn("refusal", body)
        launch.assert_not_called()

    def test_no_gate_group_refuses(self):
        self.task("T-1")
        code, body, launch, _ = self.run_cli("run", "T-1", "--role", "qa-engineer")
        self.assertEqual(code, 3)
        self.assertIn("gate_group", body["refusal"])
        launch.assert_not_called()

    def test_explicit_why_launches_and_reaches_launch(self):
        self.task("T-1")
        code, body, launch, _ = self.run_cli(
            "run", "T-1", "--role", "security-reviewer", "--why", "hotfix, nothing to share")
        self.assertEqual(code, 0)
        launch.assert_called_once()
        self.assertEqual(launch.call_args.kwargs["override_reason"], "hotfix, nothing to share")

    def test_group_of_one_launches(self):
        self.task("T-1", group="solo")
        code, _, launch, _ = self.run_cli("run", "T-1", "--role", "code-reviewer")
        self.assertEqual(code, 0)
        launch.assert_called_once()

    def test_implementer_role_is_not_gated(self):
        self.task("T-1", ready=False)
        code, _, launch, _ = self.run_cli("run", "T-1", "--role", "backend-engineer")
        self.assertEqual(code, 0)
        launch.assert_called_once()


class TestBranchMovedAfterReady(Repo):
    def test_solo_gate_refuses_naming_both_shas_and_fix(self):
        self.task("T-1")
        ready = self.tip("T-1")
        self.commit_on("T-1")
        tip = self.tip("T-1")
        code, body, launch, _ = self.run_cli(
            "run", "T-1", "--role", "code-reviewer", "--why", "alone")
        self.assertEqual(code, 3)
        self.assertEqual((body["ready"], body["tip"]), (ready, tip))
        self.assertIn(ready, body["refusal"])
        self.assertIn(tip, body["refusal"])
        self.assertEqual(body["fix"], f"company event T-1 IMPLEMENTATION_READY --evidence {tip}")
        launch.assert_not_called()

    def test_solo_gate_launches_once_the_tip_is_declared(self):
        self.task("T-1")
        self.commit_on("T-1")
        self.ready("T-1")
        code, _, launch, _ = self.run_cli(
            "run", "T-1", "--role", "code-reviewer", "--why", "alone")
        self.assertEqual(code, 0)
        launch.assert_called_once()

    def test_group_refuses_when_any_member_moved(self):
        self.task("T-1", group="g"), self.task("T-2", group="g")
        self.commit_on("T-2")
        tip = self.tip("T-2")
        code, body, _, launch_group = self.run_cli("gate-group", "g", "--role", "code-reviewer")
        self.assertEqual(code, 3)
        self.assertEqual([m["task"] for m in body["moved"]], ["T-2"])
        self.assertEqual(body["moved"][0]["tip"], tip)
        self.assertIn(f"IMPLEMENTATION_READY --evidence {tip}", body["moved"][0]["fix"])
        launch_group.assert_not_called()

    def test_group_launches_when_no_member_moved(self):
        self.task("T-1", group="g"), self.task("T-2", group="g")
        code, _, _, launch_group = self.run_cli("gate-group", "g", "--role", "code-reviewer")
        self.assertEqual(code, 0)
        launch_group.assert_called_once()

    def test_status_reports_moved_branches(self):
        self.task("T-1"), self.task("T-2")
        ready = self.tip("T-1")
        self.commit_on("T-1")
        code, body, _, _ = self.run_cli("status", "--json", "--project", "p")
        self.assertEqual(code, 0)
        self.assertEqual(body["branch_moved_after_ready"],
                         {"T-1": {"ready": ready, "tip": self.tip("T-1")}})
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["--root", str(self.root), "status", "--project", "p"])
        lines = [l for l in out.getvalue().splitlines() if "branch moved" in l]
        self.assertEqual(len(lines), 1)
        self.assertIn("T-1", lines[0])


class TestClassify(unittest.TestCase):
    NO_EXEC = "gate blocked, did not execute: sandbox refused npm"

    def started(self, seq, role="qa-engineer", actor="qa-1", **kw):
        return _ev(seq, "WORKER_STARTED", actor=actor, role=role, **kw)

    def no_verdict(self, seq, reason=None, role="qa-engineer", actor="qa-1"):
        return _ev(seq, "GATE_NO_VERDICT", actor=actor, role=role,
                   **({"reason": reason or self.NO_EXEC}))

    def test_two_env_failures_stop_the_line(self):
        events = [self.started(1), self.no_verdict(2), self.started(3, actor="qa-2"),
                  self.no_verdict(4, actor="qa-2")]
        hit = stopline.classify(events, "T-1", "qa-engineer")
        self.assertEqual(hit["seqs"], [2, 4])
        self.assertTrue(hit["reason"])

    def test_one_failure_is_not_enough(self):
        self.assertIsNone(stopline.classify([self.started(1), self.no_verdict(2)],
                                            "T-1", "qa-engineer"))

    def test_a_launch_without_a_failure_breaks_the_streak(self):
        events = [self.started(1), self.no_verdict(2), self.started(3), self.started(4),
                  self.no_verdict(5)]
        self.assertIsNone(stopline.classify(events, "T-1", "qa-engineer"))

    def test_no_verdict_for_another_reason_is_not_environmental(self):
        events = [self.started(1), self.no_verdict(2, "ran out of turns"),
                  self.started(3), self.no_verdict(4, "ran out of turns")]
        self.assertIsNone(stopline.classify(events, "T-1", "qa-engineer"))

    def test_blocked_implementer_matches_environment_patterns(self):
        for text in ("sandbox denied it", "EPERM", "Operation not permitted", "x: command not found",
                     "No such file or directory", "ModuleNotFoundError: yaml",
                     "node_modules missing", "docker not running"):
            events = [self.started(1, "backend-engineer"),
                      _ev(2, "TASK_BLOCKED", reason=text),
                      self.started(3, "backend-engineer"),
                      _ev(4, "TASK_BLOCKED", detail=text)]
            self.assertTrue(stopline.classify(events, "T-1", "backend-engineer"), text)

    def test_blocked_for_a_non_environment_reason_does_not_count(self):
        events = [self.started(1, "backend-engineer"), _ev(2, "TASK_BLOCKED", reason="unclear spec"),
                  self.started(3, "backend-engineer"), _ev(4, "TASK_BLOCKED", reason="unclear spec")]
        self.assertIsNone(stopline.classify(events, "T-1", "backend-engineer"))

    def test_ready_or_amended_after_the_failures_clears_it(self):
        base = [self.started(1), self.no_verdict(2), self.started(3), self.no_verdict(4)]
        for name in ("IMPLEMENTATION_READY", "TASK_AMENDED"):
            self.assertIsNone(stopline.classify([*base, _ev(5, name)], "T-1", "qa-engineer"))

    def test_group_launches_listing_the_task_count(self):
        events = [_ev(1, "WORKER_STARTED", task=None, actor="g1", role="qa-engineer",
                      tasks=["T-1", "T-2"]),
                  self.no_verdict(2, actor="g1"),
                  _ev(3, "WORKER_STARTED", task=None, actor="g2", role="qa-engineer",
                      tasks=["T-1"]),
                  self.no_verdict(4, actor="g2")]
        self.assertTrue(stopline.classify(events, "T-1", "qa-engineer"))
        self.assertIsNone(stopline.classify(events, "T-9", "qa-engineer"))

    def test_other_roles_and_tasks_are_ignored(self):
        events = [self.started(1), self.no_verdict(2), self.started(3), self.no_verdict(4)]
        self.assertIsNone(stopline.classify(events, "T-1", "code-reviewer"))
        self.assertIsNone(stopline.classify(events, "T-2", "qa-engineer"))


class TestStopTheLineRefusal(Repo):
    def env_failures(self, tid="T-1", role="qa-engineer", n=2):
        for i in range(n):
            actor = f"{role}-{i}"
            self.log.append(make_event(event="WORKER_STARTED", actor=actor, project="p",
                                       task=tid, data={"role": role}))
            self.log.append(make_event(
                event="GATE_NO_VERDICT", actor=actor, project="p", task=tid,
                data={"role": role, "reason": "gate blocked, did not execute: sandbox"}))

    def stop_escalations(self):
        return [e for e in escalations.open_escalations(self.root).values()
                if e["need"].startswith("stop the line:")]

    def test_refuses_raises_one_escalation_and_never_launches(self):
        self.task("T-1")
        self.env_failures()
        for _ in range(2):  # the second refusal must not raise another
            code, body, launch, _ = self.run_cli(
                "run", "T-1", "--role", "qa-engineer", "--why", "alone")
            self.assertEqual(code, 3)
            self.assertIn("--env-fixed", body["fix"])
            launch.assert_not_called()
        (esc,) = self.stop_escalations()
        self.assertEqual((esc["kind"], esc["task"]), ("risk", "T-1"))
        self.assertEqual(body["escalation"], esc["id"])

    def test_env_fixed_launches_once(self):
        self.task("T-1")
        self.env_failures()
        code, _, launch, _ = self.run_cli(
            "run", "T-1", "--role", "qa-engineer", "--why", "alone", "--env-fixed", "npm allowed")
        self.assertEqual(code, 0)
        launch.assert_called_once()
        self.assertEqual(self.stop_escalations(), [])

    def test_new_escalation_after_the_first_is_resolved(self):
        self.task("T-1")
        self.env_failures()
        self.run_cli("run", "T-1", "--role", "qa-engineer", "--why", "alone")
        (esc,) = self.stop_escalations()
        escalations.resolve(self.root, esc["id"], actor="pm", project="p", resolution="fixed")
        self.run_cli("run", "T-1", "--role", "qa-engineer", "--why", "alone")
        self.assertEqual(len(self.stop_escalations()), 1)

    def test_implementation_ready_clears_the_stop(self):
        self.task("T-1")
        self.env_failures()
        self.ready("T-1")
        code, _, launch, _ = self.run_cli(
            "run", "T-1", "--role", "qa-engineer", "--why", "alone")
        self.assertEqual(code, 0)
        launch.assert_called_once()

    def test_one_failure_launches(self):
        self.task("T-1")
        self.env_failures(n=1)
        code, _, launch, _ = self.run_cli(
            "run", "T-1", "--role", "qa-engineer", "--why", "alone")
        self.assertEqual(code, 0)
        launch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
