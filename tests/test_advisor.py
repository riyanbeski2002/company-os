"""Implementers launch with `claude --advisor opus`; gates never do (ESC-039).
The advisor is a staffing.yaml row recorded on every WORKER_STARTED."""
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import harness  # noqa: E402
import staffing  # noqa: E402
import worker  # noqa: E402
from test_launch_regressions import FakeHarnessCase  # noqa: E402

SP = staffing.load_config(Path("/nonexistent"), "staffing.yaml")
IMPLEMENTERS = ("backend-engineer", "frontend-engineer", "video-editor")
GATES = ("code-reviewer", "qa-engineer", "security-reviewer")


class TestAdvisorFor(unittest.TestCase):
    def test_plugin_default_advises_implementers_only(self):
        for role in IMPLEMENTERS:
            self.assertEqual(staffing.advisor_for(SP, role), "opus", role)
        for role in GATES + ("company-pm", None):
            self.assertIsNone(staffing.advisor_for(SP, role), role)

    def test_gate_never_gets_one_even_if_listed(self):
        cfg = {"advisor": {"model": "opus", "roles": list(GATES) + ["backend-engineer"]}}
        for role in GATES:
            self.assertIsNone(staffing.advisor_for(cfg, role), role)
        self.assertEqual(staffing.advisor_for(cfg, "backend-engineer"), "opus")

    def test_repo_can_turn_it_off(self):
        self.assertIsNone(staffing.advisor_for({"advisor": None}, "backend-engineer"))
        self.assertIsNone(staffing.advisor_for({"advisor": {}}, "backend-engineer"))

    def test_copy_that_omits_the_key_inherits_the_plugin_default(self):
        old = {"policy": {"tier2_ungated": {"model": "sonnet"}}}
        self.assertEqual(staffing.advisor_for(old, "backend-engineer"), "opus")

    def test_repo_copy_can_name_another_advisor_or_role_set(self):
        cfg = {"advisor": {"model": "sonnet", "roles": ["video-editor"]}}
        self.assertEqual(staffing.advisor_for(cfg, "video-editor"), "sonnet")
        self.assertIsNone(staffing.advisor_for(cfg, "backend-engineer"))


BAD_MODELS = ("--dangerously-skip-permissions", "-opus", "opus extra", "opus\n", "", " opus",
              "claude-Opus", "claude-", "gpt-5", ["opus"], 7, True, {"a": 1})


def _stderr_of(fn):
    with mock.patch("sys.stderr") as err:
        result = fn()
    return result, "".join(c.args[0] for c in err.write.call_args_list)


class TestModelValidation(unittest.TestCase):
    def test_known_aliases_and_model_ids_are_accepted_silently(self):
        for model in ("fable", "opus", "sonnet", "haiku", "claude-opus-4-7", "claude-sonnet-5-5",
                      "claude-opus-4.7"):
            got, err = _stderr_of(lambda: staffing.valid_advisor_model(model, "t"))
            self.assertEqual((got, err), (model, ""), model)

    def test_anything_else_is_dropped_with_a_note_and_never_raises(self):
        for model in BAD_MODELS:
            got, err = _stderr_of(lambda: staffing.valid_advisor_model(model, "somewhere"))
            self.assertIsNone(got, model)
            self.assertIn("somewhere", err)

    def test_staffing_yaml_value_is_validated(self):
        for model in BAD_MODELS:
            cfg = {"advisor": {"model": model, "roles": ["backend-engineer"]}}
            got, err = _stderr_of(lambda: staffing.advisor_for(cfg, "backend-engineer"))
            self.assertIsNone(got, model)
            self.assertIn("advisor", err)

    def test_malformed_advisor_block_never_raises(self):
        for block in ("opus", ["opus"], 3, {"model": "opus", "roles": "backend-engineer"},
                      {"model": "opus", "roles": 5}, {"roles": ["backend-engineer"]}):
            self.assertIsNone(staffing.advisor_for({"advisor": block}, "backend-engineer"), block)

    def test_pairing_check_tolerates_a_non_string(self):
        self.assertIsNone(staffing.advisor_pairing_problem(["opus"], "opus"))


class TestPairing(unittest.TestCase):
    def test_valid_pairings(self):
        for worker_model, advisor in (("sonnet", "opus"), ("opus", "opus"), ("sonnet", "sonnet"),
                                      ("haiku", "opus"), ("opus[1m]", "opus"),
                                      ("claude-sonnet-5-5", "claude-opus-4-7"), (None, "opus")):
            self.assertIsNone(staffing.advisor_pairing_problem(worker_model, advisor),
                              (worker_model, advisor))

    def test_haiku_cannot_advise(self):
        self.assertIn("haiku", staffing.advisor_pairing_problem("haiku", "haiku"))
        self.assertIn("haiku", staffing.advisor_pairing_problem("sonnet", "haiku"))

    def test_advisor_must_rank_at_or_above_the_worker(self):
        self.assertIn("rank", staffing.advisor_pairing_problem("opus", "sonnet"))


class TestBuildCommand(unittest.TestCase):
    SPEC = {"_name": "claude", "binary": "claude", "command": ["claude", "-p"],
            "model_flag": "--model", "resume_flag": "--resume"}

    def _cmd(self, spec=None, **kw):
        return harness.build_command(spec or self.SPEC, role="backend-engineer",
                                     plugin_root=Path("/p"), allowed_tools="Read", **kw)

    def test_claude_gets_the_flag_fresh_and_resumed(self):
        fresh = self._cmd(model="sonnet", advisor="opus")
        self.assertEqual(fresh[fresh.index("--advisor") + 1], "opus")
        resumed = self._cmd(model="sonnet", advisor="opus", resume="sess-1")
        self.assertEqual(resumed[resumed.index("--advisor") + 1], "opus")
        self.assertEqual(resumed[-2:], ["--resume", "sess-1"])

    def test_no_advisor_no_flag(self):
        self.assertNotIn("--advisor", self._cmd(model="sonnet"))

    def test_other_harnesses_ignore_it(self):
        spec = {"_name": "codex", "binary": "codex", "command": ["codex", "exec"]}
        self.assertNotIn("--advisor", self._cmd(spec, advisor="opus"))
        self.assertIsNone(harness.advisor_flag(spec))

    def test_declared_flag_wins(self):
        spec = {**self.SPEC, "advisor_flag": "--second-opinion"}
        self.assertIn("--second-opinion", self._cmd(spec, advisor="opus"))


class TestLaunch(FakeHarnessCase):
    """A fake harness that declares claude's advisor flag; the argv it was
    launched with is captured from harness.build_command."""

    def _spy_launch(self, role, actor, **kw):
        argvs = []
        real = harness.build_command

        def spy(*a, **k):
            argvs.append(real(*a, **k))
            return argvs[-1]

        with mock.patch.object(worker.harness, "build_command", side_effect=spy):
            worker.launch(self.repo, self.root, self._task(), "packet", role, actor,
                          timeout=30, **kw)
        return argvs[-1], self._events("WORKER_STARTED")[-1]["data"]

    def _launch(self, role, actor, **kw):
        self._harness(extra="    advisor_flag: --advisor\n    model_flag: --model\n")
        return self._spy_launch(role, actor, **kw)

    def _write_repo_staffing(self, text):
        (self.root / "config" / "staffing.yaml").write_text(text)

    def test_implementer_gets_advisor_opus_and_it_is_recorded(self):
        argv, started = self._launch("backend-engineer", "be-1")
        self.assertEqual(argv[argv.index("--advisor") + 1], "opus")
        self.assertEqual(started["advisor"], "opus")

    def test_gate_never_does_and_records_null(self):
        argv, started = self._launch("code-reviewer", "cr-1")
        self.assertNotIn("--advisor", argv)
        self.assertIn("advisor", started)
        self.assertIsNone(started["advisor"])

    def test_gate_ignores_an_explicit_override_too(self):
        with mock.patch("sys.stderr"):
            argv, started = self._launch("qa-engineer", "qa-1", advisor_override="opus")
        self.assertNotIn("--advisor", argv)
        self.assertIsNone(started["advisor"])

    def test_repo_opt_out(self):
        self._write_repo_staffing("advisor: null\n")
        argv, started = self._launch("backend-engineer", "be-1")
        self.assertNotIn("--advisor", argv)
        self.assertIsNone(started["advisor"])

    def test_override_off_and_override_model(self):
        argv, started = self._launch("backend-engineer", "be-1", advisor_override="off")
        self.assertNotIn("--advisor", argv)
        self.assertIsNone(started["advisor"])
        argv, started = self._launch("backend-engineer", "be-2", advisor_override="opus")
        self.assertEqual(argv[argv.index("--advisor") + 1], "opus")

    def test_override_turns_it_on_where_the_repo_turned_it_off(self):
        self._write_repo_staffing("advisor: null\n")
        _, started = self._launch("backend-engineer", "be-1", advisor_override="opus")
        self.assertEqual(started["advisor"], "opus")

    def test_invalid_pairing_is_dropped_with_a_stderr_note(self):
        for advisor, model in (("haiku", None), ("sonnet", "opus")):
            with self.subTest(advisor=advisor, worker_model=model):
                with mock.patch("sys.stderr") as err:
                    argv, started = self._launch(
                        "backend-engineer", "be-1", advisor_override=advisor,
                        model_override=model, override_reason="x" if model else None)
                self.assertNotIn("--advisor", argv)
                self.assertIsNone(started["advisor"])
                written = "".join(c.args[0] for c in err.write.call_args_list)
                self.assertIn("advisor", written)

    def test_invalid_override_is_dropped_and_launch_continues(self):
        for model in ("--bad-flag", "opus extra", "gpt-5"):
            with self.subTest(model=model):
                with mock.patch("sys.stderr") as err:
                    argv, started = self._launch("backend-engineer", "be-1", advisor_override=model)
                self.assertNotIn("--advisor", argv)
                self.assertNotIn(model, argv)
                self.assertIsNone(started["advisor"])
                written = "".join(c.args[0] for c in err.write.call_args_list)
                self.assertIn("--advisor", written)

    def test_invalid_repo_copy_value_is_dropped_and_launch_continues(self):
        for model in ("[a]", "-x", "a b"):
            with self.subTest(model=model):
                self._write_repo_staffing(
                    f"advisor: {{model: {model if model != 'a b' else chr(34) + model + chr(34)}, "
                    "roles: [backend-engineer]}\n")
                with mock.patch("sys.stderr"):
                    argv, started = self._launch("backend-engineer", "be-1")
                self.assertNotIn("--advisor", argv)
                self.assertIsNone(started["advisor"])

    def test_harness_without_an_advisor_flag_records_null(self):
        self._harness()
        argv, started = self._spy_launch("backend-engineer", "be-1")
        self.assertNotIn("--advisor", argv)
        self.assertIsNone(started["advisor"])

    def test_resumed_launch_keeps_the_advisor(self):
        self._harness(extra="    advisor_flag: --advisor\n    resume_flag: --resume\n")
        argv, _ = self._spy_launch("backend-engineer", "be-1", resume="6f1c2d3e-0a4b-4c5d-8e6f-7a8b9c0d1e2f")
        self.assertEqual(argv[argv.index("--advisor") + 1], "opus")
        self.assertEqual(argv[-2:], ["--resume", "6f1c2d3e-0a4b-4c5d-8e6f-7a8b9c0d1e2f"])


if __name__ == "__main__":
    unittest.main()
