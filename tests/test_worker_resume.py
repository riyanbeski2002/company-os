"""TF-06: `company run` resumes an implementer's interrupted session instead of
starting a fresh conversation. Driven through a real `worker.launch()` with a
stand-in harness that records the argv and stdin it was started with, so what
is asserted is what the harness actually received. No `claude`, no network."""

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

from eventlog import make_event  # noqa: E402
import harness  # noqa: E402
import worker  # noqa: E402
import test_gate_preflight as gate_preflight  # noqa: E402
from test_launch_regressions import FakeHarnessCase  # noqa: E402

OLD = "0f8fad5b-d9cb-469f-a165-70867728950e"
CHOSEN = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
API_ERROR = {"is_error": True, "terminal_reason": "api_error"}
LOGIN_LOST = {"is_error": True, "terminal_reason": None,
              "result": "Invalid API key · Please run /login"}


class ResumeCase(FakeHarnessCase):
    """The fake harness behaves per `mode` (a file, so a test can change it
    between launches): `ok` runs clean, anything else is merged into the
    result JSON, `notfound` rejects --resume the way claude does for an
    unknown session."""

    def setUp(self):
        super().setUp()
        self.calls_path = Path(self.tmp.name) / "calls.jsonl"
        self.mode_path = Path(self.tmp.name) / "mode.json"
        self._fake(resume_flag="--resume")

    def _fake(self, resume_flag=None):
        script = Path(self.tmp.name) / "fake_resume_harness.py"
        script.write_text(
            "import json, os, sys, uuid\n"
            "stdin = sys.stdin.read()\n"
            f"calls, mode_path = {str(self.calls_path)!r}, {str(self.mode_path)!r}\n"
            "with open(calls, 'a') as f:\n"
            "    f.write(json.dumps({'argv': sys.argv[1:], 'stdin': stdin,\n"
            "                        'cwd': os.getcwd()}) + '\\n')\n"
            "mode = json.load(open(mode_path)) if os.path.exists(mode_path) else {}\n"
            "if mode.get('notfound') and '--resume' in sys.argv:\n"
            "    sys.stderr.write('No conversation found with session ID: x\\n')\n"
            "    sys.exit(1)\n"
            "result = {'type': 'result', 'is_error': False, 'terminal_reason': None,\n"
            "          'num_turns': 1, 'total_cost_usd': 0.1,\n"
            "          'session_id': str(uuid.uuid5(uuid.NAMESPACE_DNS, os.environ['COMPANY_ACTOR'] +\n"
            "                        str(len(open(calls).read().splitlines()))))}\n"
            "result.update(mode.get('result', {}))\n"
            "print(json.dumps(result))\n")
        (self.root / "config" / "harness.yaml").write_text(
            "default: fake\nroles: {}\nharnesses:\n  fake:\n"
            "    native_agent_loading: true\n    self_sandboxed: true\n    guards: external\n"
            f"    command: [{json.dumps(sys.executable)}, {json.dumps(str(script))}]\n"
            + (f"    resume_flag: {resume_flag}\n" if resume_flag else ""))

    def _mode(self, **mode):
        self.mode_path.write_text(json.dumps(mode))

    def _launch(self, role="backend-engineer", actor=None, packet="PACKET", why=None, **kw):
        actor = actor or f"{role}-1"
        return worker.launch(self.repo, self.root, self._task(), packet, role, actor,
                             timeout=kw.pop("timeout", 30), override_reason=why, **kw)

    def _calls(self):
        if not self.calls_path.exists():
            return []
        return [json.loads(line) for line in self.calls_path.read_text().splitlines()]

    def _started(self):
        return self._events("WORKER_STARTED")[-1]["data"]

    def _seed_exit(self, role="backend-engineer", actor="backend-engineer-1",
                   session_id=OLD, **data):
        """A prior run of `role` on the task, as the launcher would have logged it."""
        self.log.append(make_event(event="WORKER_STARTED", actor=actor, project="p",
                                   task="T-1", data={"role": role}))
        self.log.append(make_event(event="WORKER_EXITED", actor=actor, project="p",
                                   task="T-1", data={"exit_code": 0, "timed_out": False,
                                                     "session_id": session_id, **data}))


class TestResumeChosen(ResumeCase):
    def test_after_api_error_resumes_with_why_as_the_message(self):
        self._mode(result=API_ERROR)
        first = self._launch()
        self._mode()
        self._launch(why="carry on with the migration")
        call = self._calls()[-1]
        self.assertEqual(call["argv"][-2:], ["--resume", first["session_id"]])
        self.assertEqual(call["stdin"], "carry on with the migration")
        self.assertEqual(call["cwd"], str(self.wt.resolve()))
        data = self._started()
        self.assertEqual(data["resumed_from"], first["session_id"])
        self.assertEqual(data["resume_reason"], "api_error")

    def test_after_timeout_resumes(self):
        self._seed_exit(timed_out=True, exit_code=143)
        self._launch(why="again")
        self.assertEqual(self._calls()[-1]["argv"][-2:], ["--resume", OLD])
        self.assertEqual(self._started()["resume_reason"], "timed_out")

    def test_after_lost_login_resumes(self):
        self._mode(result=LOGIN_LOST)
        first = self._launch()
        self.assertTrue(self._events("WORKER_EXITED")[-1]["data"]["auth_failure"])
        self._mode()
        self._launch(why="logged back in")
        self.assertEqual(self._calls()[-1]["argv"][-2:], ["--resume", first["session_id"]])
        self.assertEqual(self._started()["resume_reason"], "auth_failure")

    def test_an_auth_terminal_reason_resumes(self):
        self._seed_exit(terminal_reason="authentication_error")
        self._launch(why="again")
        self.assertEqual(self._started()["resumed_from"], OLD)

    def test_no_why_still_sends_a_continue_message_not_the_packet(self):
        self._seed_exit(timed_out=True)
        self._launch(packet="FULL PACKET")
        stdin = self._calls()[-1]["stdin"]
        self.assertNotIn("FULL PACKET", stdin)
        self.assertIn("interrupted", stdin)

    def test_session_id_missing_from_the_exit_falls_back_to_the_state_file(self):
        self._seed_exit(timed_out=True, session_id=None)
        state = self.root / "state" / "workers" / "backend-engineer-1"
        state.mkdir(parents=True)
        (state / "session_id").write_text(OLD)
        self._launch(why="again")
        self.assertEqual(self._started()["resumed_from"], OLD)

    def test_other_roles_exit_does_not_make_this_role_resume(self):
        self._seed_exit(role="frontend-engineer", actor="frontend-engineer-1", timed_out=True)
        self._launch(why="again")
        self.assertIsNone(self._started()["resumed_from"])

    def test_explicit_resume_names_the_session(self):
        self._launch(why="pick up", resume=CHOSEN)
        self.assertEqual(self._calls()[-1]["argv"][-2:], ["--resume", CHOSEN])
        data = self._started()
        self.assertEqual((data["resumed_from"], data["resume_reason"]),
                         (CHOSEN, "explicit"))

    def test_resumed_launch_keeps_the_sandbox_model_and_guards_of_a_fresh_one(self):
        self._seed_exit(timed_out=True)
        self._launch(why="again", model_override="opus", effort_override="high")
        data = self._started()
        self.assertEqual((data["guards"], data["model"], data["effort"]),
                         ("external", "opus", "high"))
        self.assertEqual(data["policy_override"]["model_override"], "opus")


class TestResumeValidation(ResumeCase):
    def test_explicit_resume_without_why_sends_the_continue_message(self):
        self._launch(packet="FULL PACKET", resume=CHOSEN)
        call = self._calls()[-1]
        self.assertEqual(call["argv"][-2:], ["--resume", CHOSEN])
        self.assertNotIn("FULL PACKET", call["stdin"])
        self.assertIn("interrupted", call["stdin"])

    def test_a_session_id_that_is_not_a_uuid_is_refused(self):
        for bad in ("old-sess", "--dangerously-skip-permissions", "../x", ""):
            with self.subTest(bad=bad), self.assertRaises(worker.WorkerError):
                worker.check_session_id(bad)
        with self.assertRaises(worker.WorkerError):
            self._launch(why="again", resume="old-sess")
        self.assertEqual(self._calls(), [])

    def test_a_recorded_session_that_is_not_a_uuid_starts_fresh(self):
        self._seed_exit(timed_out=True, session_id="--dangerously-skip-permissions")
        self._launch(packet="FULL PACKET", why="again")
        self.assertNotIn("--resume", self._calls()[-1]["argv"])
        self.assertIsNone(self._started()["resumed_from"])

    def test_an_actor_name_with_a_path_separator_is_refused(self):
        for bad in ("../x", "a/b", "a\\b", "..", ""):
            with self.subTest(bad=bad), self.assertRaises(worker.WorkerError):
                worker.check_actor(bad)
        with self.assertRaises(worker.WorkerError):
            self._launch(actor="../escape", why="again")
        self.assertEqual(self._events("WORKER_STARTED"), [])

    def test_a_recorded_actor_with_a_separator_is_not_followed_to_its_state_file(self):
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "session_id").write_text(OLD)
        self._seed_exit(actor="../../../outside", timed_out=True, session_id=None)
        self._launch(why="again")
        self.assertIsNone(self._started()["resumed_from"])


class TestCliFlags(gate_preflight.Repo):
    def setUp(self):
        super().setUp()
        self.task("T-1")

    def _parse(self, *argv):
        import cli
        return cli.build_parser().parse_args(["run", "T-1", "--role", "backend-engineer", *argv])

    def test_fresh_and_resume_are_parsed_and_default_off(self):
        args = self._parse()
        self.assertEqual((args.fresh, args.resume), (False, None))
        args = self._parse("--fresh")
        self.assertTrue(args.fresh)
        self.assertEqual(self._parse("--resume", CHOSEN).resume, CHOSEN)

    def test_run_passes_both_through_to_launch(self):
        for argv, expected in ((["--fresh"], (True, None)),
                               (["--resume", CHOSEN], (False, CHOSEN)), ([], (False, None))):
            with self.subTest(argv=argv):
                code, _, launch, _ = self.run_cli("run", "T-1", "--role", "backend-engineer", *argv)
                self.assertEqual(code, 0)
                kw = launch.call_args.kwargs
                self.assertEqual((kw["fresh"], kw["resume"]), expected)
                self.assertIsNone(kw["override_reason"])  # resume needs no --why

    def test_run_refuses_a_bad_session_id_or_actor_before_launching(self):
        for argv in (["--resume", "old-sess"], ["--actor", "../x"]):
            with self.subTest(argv=argv):
                code, _, launch, _ = self.run_cli("run", "T-1", "--role", "backend-engineer", *argv)
                self.assertEqual(code, 2)
                launch.assert_not_called()


class TestFreshChosen(ResumeCase):
    def test_after_a_clean_exit_starts_fresh(self):
        self._launch()
        self._launch(packet="NEXT PACKET")
        call = self._calls()[-1]
        self.assertNotIn("--resume", call["argv"])
        self.assertEqual(call["stdin"], "NEXT PACKET")
        data = self._started()
        self.assertIsNone(data["resumed_from"])
        self.assertIsNone(data["resume_reason"])

    def test_fresh_flag_forces_a_new_conversation(self):
        self._mode(result=API_ERROR)
        self._launch()
        self._mode()
        self._launch(packet="NEW PACKET", fresh=True)
        call = self._calls()[-1]
        self.assertNotIn("--resume", call["argv"])
        self.assertEqual(call["stdin"], "NEW PACKET")
        data = self._started()
        self.assertEqual((data["resumed_from"], data["resume_reason"]), (None, "fresh_flag"))

    def test_fresh_and_resume_together_are_refused(self):
        with self.assertRaises(worker.WorkerError):
            self._launch(fresh=True, resume=CHOSEN)
        self.assertEqual(self._events("WORKER_STARTED"), [])

    def test_harness_without_resume_support_starts_fresh_and_says_so(self):
        self._fake(resume_flag=None)
        self._seed_exit(timed_out=True)
        self._launch(packet="NEW PACKET", why="again")
        call = self._calls()[-1]
        self.assertNotIn("--resume", call["argv"])
        self.assertEqual(call["stdin"], "NEW PACKET")
        data = self._started()
        self.assertEqual((data["resumed_from"], data["resume_reason"]),
                         (None, "harness_unsupported"))

    def test_explicit_resume_on_a_harness_without_support_is_refused(self):
        self._fake(resume_flag=None)
        with self.assertRaises(worker.WorkerError):
            self._launch(resume=CHOSEN)
        self.assertEqual(self._events("WORKER_STARTED"), [])


class TestFallback(ResumeCase):
    def test_a_resume_that_cannot_find_the_session_relaunches_fresh(self):
        self._seed_exit(timed_out=True)
        self._mode(notfound=True)
        result = self._launch(packet="FULL PACKET", why="again")
        calls = self._calls()
        self.assertEqual(len(calls), 2)
        self.assertIn("--resume", calls[0]["argv"])
        self.assertNotIn("--resume", calls[1]["argv"])
        self.assertEqual(calls[1]["stdin"], "FULL PACKET")
        self.assertFalse(result["is_error"])
        self.assertEqual(result["resume_fallback"], OLD)
        exited = self._events("WORKER_EXITED")[-1]["data"]
        self.assertEqual(exited["resume_fallback"], OLD)
        self.assertEqual(len(self._events("WORKER_STARTED")), 2)  # the seeded one + this

    def test_a_failed_resume_for_another_reason_is_not_retried(self):
        self._seed_exit(timed_out=True)
        self._mode(result={"is_error": True, "terminal_reason": "api_error"})
        result = self._launch(why="again")
        self.assertEqual(len(self._calls()), 1)
        self.assertNotIn("resume_fallback", result)


class TestGateNeverResumes(ResumeCase):
    def test_a_gate_starts_fresh_even_after_its_own_interrupted_run(self):
        for role in sorted(worker.GATE_VERDICT_EVENTS):
            with self.subTest(role=role):
                self._seed_exit(role=role, actor=f"{role}-1", timed_out=True,
                                terminal_reason="api_error")
                self._launch(role=role, packet="GATE PACKET", why="again")
                call = self._calls()[-1]
                self.assertNotIn("--resume", call["argv"])
                self.assertEqual(call["stdin"], "GATE PACKET")
                self.assertIsNone(self._started()["resumed_from"])

    def test_an_explicit_resume_of_a_gate_is_refused(self):
        with self.assertRaises(worker.WorkerError):
            self._launch(role="code-reviewer", resume=CHOSEN)
        self.assertEqual(self._events("WORKER_STARTED"), [])


class TestBuildCommand(unittest.TestCase):
    CLAUDE = {"_name": "claude", "binary": "claude", "command": ["claude", "-p"]}

    def _build(self, spec, **kw):
        return harness.build_command(spec, role="r", plugin_root=Path("/p"),
                                     allowed_tools="Read", **kw)

    def test_claude_resumes_with_its_resume_flag_even_when_the_spec_predates_it(self):
        self.assertEqual(self._build(self.CLAUDE, resume="abc")[-2:], ["--resume", "abc"])

    def test_declared_flag_wins(self):
        spec = {**self.CLAUDE, "resume_flag": "--session"}
        self.assertEqual(self._build(spec, resume="abc")[-2:], ["--session", "abc"])

    def test_no_resume_means_no_flag(self):
        self.assertNotIn("--resume", self._build(self.CLAUDE))

    def test_unsupporting_harness_raises_rather_than_dropping_the_resume(self):
        with self.assertRaises(harness.HarnessError):
            self._build({"_name": "x", "binary": "x", "command": ["x"]}, resume="abc")

    def test_resume_precedes_trailing_args(self):
        spec = {**self.CLAUDE, "trailing_args": ["-"]}
        self.assertEqual(self._build(spec, resume="abc")[-3:], ["--resume", "abc", "-"])


if __name__ == "__main__":
    unittest.main()
