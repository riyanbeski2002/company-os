"""ESC-022(3): a gate PASS that cites no evidence is GATE_NO_VERDICT.

The launcher signs whatever a gate's structured output says, so a bare
`{"verdict": "pass"}` would count toward DONE as if the gate had looked. What
a pass must cite depends on the role; a fail never needs evidence.
"""

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

from eventlog import EventLog, make_event  # noqa: E402
import gate_evidence  # noqa: E402
import gatesig  # noqa: E402
import worker  # noqa: E402

SHA = "a" * 40
CITED = "tools/x.py:12 — checked the boundary"
RAN = "sh tools/test.sh — exit 0, 412 tests"


def verdict(v="pass", findings=(), criteria_met=()):
    return {"verdict": v, "findings": list(findings), "criteria_met": list(criteria_met)}


class TestPassProblem(unittest.TestCase):
    REVIEWERS = ("code-reviewer", "security-reviewer")

    def test_a_reviewer_pass_needs_a_path_line_citation(self):
        cases = [
            ([], False),
            (["looks fine"], False),
            (["tools/x.py — no line number"], False),
            (["at line 12 of the file"], False),
            ([CITED], True),
            (["looks fine", CITED], True),
            (["agents/code-reviewer.md:7 — wording", "info"], True),
            ([RAN], False),  # an exit code is a QA citation, not a reviewer's
        ]
        for role in self.REVIEWERS:
            for findings, ok in cases:
                with self.subTest(role=role, findings=findings):
                    got = gate_evidence.pass_problem(role, verdict(findings=findings))
                    self.assertEqual(got is None, ok, got)

    def test_a_qa_pass_needs_criteria_met_and_a_citation(self):
        cases = [
            ([CITED], ["c1"], True),
            ([RAN], ["c1"], True),
            (["ran it, exit code: 0"], ["c1"], True),
            (["exit=0"], ["c1"], True),
            ([CITED], [], False),          # cites, but verified no criterion
            ([RAN], [], False),
            (["it works"], ["c1"], False),  # claims, cites nothing
            (["exit status fine"], ["c1"], False),
            (["exited"], ["c1"], False),
            ([], ["c1"], False),
            ([], [], False),
        ]
        for findings, met, ok in cases:
            with self.subTest(findings=findings, criteria_met=met):
                got = gate_evidence.pass_problem("qa-engineer", verdict(findings=findings, criteria_met=met))
                self.assertEqual(got is None, ok, got)

    def test_a_fail_never_needs_evidence(self):
        for role in self.REVIEWERS + ("qa-engineer",):
            with self.subTest(role=role):
                self.assertIsNone(gate_evidence.pass_problem(role, verdict("fail")))

    def test_other_roles_are_not_held_to_the_rule(self):
        self.assertIsNone(gate_evidence.pass_problem("backend-engineer", verdict()))

    def test_non_string_findings_do_not_crash(self):
        self.assertIsNotNone(gate_evidence.pass_problem("code-reviewer", verdict(findings=[None, 3, {"a": 1}])))


class TestRecordVerdictsRequiresEvidence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / ".company"
        for d in ("events", "tasks"):
            (self.root / d).mkdir(parents=True)
        self.log = EventLog(self.root)
        self.key = gatesig.load_key(self.root, create=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _record(self, role, output, tasks=("T-1",), exit_code=0):
        tasks = list(tasks)
        actor = f"{role}-1"
        ws = self.log.append(
            make_event(event="WORKER_STARTED", actor=actor, project="p",
                       data={"role": role, "tasks": tasks}),
            finalize=gatesig.sign_started(self.key, tasks, {t: SHA for t in tasks}))
        return worker.record_verdicts(self.log, self.key, role, actor, "p", ws["seq"],
                                      [{"id": t} for t in tasks], {"structured_output": output},
                                      exit_code, self.root / "out.json", {t: SHA for t in tasks})

    def _events(self, name):
        return [e for e in self.log.read() if e["event"] == name]

    def test_a_cited_pass_is_recorded(self):
        missing = self._record("code-reviewer", {"verdict": "pass", "findings": [CITED]})
        self.assertEqual(missing, [])
        self.assertEqual(len(self._events("REVIEW_PASSED")), 1)
        self.assertEqual(self._events("GATE_NO_VERDICT"), [])

    def test_an_uncited_pass_is_no_verdict_with_the_reason(self):
        missing = self._record("code-reviewer", {"verdict": "pass", "findings": ["looks fine"]})
        self.assertEqual(missing, ["T-1"])
        self.assertEqual(self._events("REVIEW_PASSED"), [])
        nv = self._events("GATE_NO_VERDICT")
        self.assertEqual(len(nv), 1)
        self.assertEqual(nv[0]["data"]["reason"],
                         "pass without evidence: no finding cites a path:line")

    def test_an_uncited_pass_never_locks_the_commit(self):
        """Not a *_FAILED: the re-review of the same commit must still be recorded."""
        self._record("security-reviewer", {"verdict": "pass"})
        self.assertEqual(self._events("SECURITY_REVIEW_FAILED"), [])
        self._record("security-reviewer", {"verdict": "pass", "findings": [CITED]})
        self.assertEqual(len(self._events("SECURITY_REVIEW_PASSED")), 1)

    def test_a_qa_pass_without_criteria_is_no_verdict(self):
        self._record("qa-engineer", {"verdict": "pass", "findings": [RAN]})
        self.assertEqual(self._events("QA_PASSED"), [])
        self.assertIn("criteria_met", self._events("GATE_NO_VERDICT")[0]["data"]["reason"])

    def test_a_cited_qa_pass_is_recorded(self):
        self._record("qa-engineer", {"verdict": "pass", "findings": [RAN], "criteria_met": ["c1"]})
        self.assertEqual(len(self._events("QA_PASSED")), 1)

    def test_a_fail_is_recorded_without_evidence(self):
        self._record("code-reviewer", {"verdict": "fail"})
        self.assertEqual(len(self._events("REVIEW_FAILED")), 1)

    def test_a_group_with_one_cited_and_one_uncited_task(self):
        missing = self._record("code-reviewer", {"task_verdicts": [
            {"task": "T-1", "verdict": "pass", "findings": [CITED]},
            {"task": "T-2", "verdict": "pass", "findings": ["fine"]}]}, tasks=("T-1", "T-2"))
        self.assertEqual(missing, ["T-2"])
        passed = self._events("REVIEW_PASSED")
        self.assertEqual([e["task"] for e in passed], ["T-1"])
        nv = self._events("GATE_NO_VERDICT")
        self.assertEqual([e["task"] for e in nv], ["T-2"])
        self.assertTrue(nv[0]["data"]["reason"].startswith("pass without evidence:"))


if __name__ == "__main__":
    unittest.main()
