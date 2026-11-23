"""RF-14 (ESC-022(1), R7): a relaunch packet carries the failed gate's findings,
and a packet carries the escalation its task came from. The implementer is
told what the gate found without the PM re-typing it into --why; a gate is
never handed another gate's verdict."""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import gatesig  # noqa: E402
import packet  # noqa: E402
import test_gate_preflight as gp  # noqa: E402
from eventlog import make_event  # noqa: E402

HEADING = "FINDINGS FROM THE FAILED GATE (fix these first)"


def _task():
    return {"id": "T-1", "title": "t", "branch": "task/t-1"}


class TestFindingsSection(unittest.TestCase):
    def render(self, findings):
        return packet.render(_task(), why="w", verify="true", gate_findings=findings)

    def test_absent_without_findings(self):
        self.assertNotIn(HEADING, self.render(None))
        self.assertNotIn(HEADING, self.render([]))

    def test_renders_after_the_handoff_section(self):
        body = packet.render(
            _task(), why="w", verify="true", handoff_text="do X",
            gate_findings=[{"gate": "review", "actor": "rev-1", "findings": ["cli.py:9 bad"]}])
        self.assertIn("[review by rev-1] cli.py:9 bad", body)
        self.assertLess(body.index("HANDOFF FROM THE PM"), body.index(HEADING))
        self.assertLess(body.index(HEADING), body.index("RELEVANT ARCHITECTURE"))

    def test_each_finding_is_clipped_to_300_chars(self):
        body = self.render([{"gate": "qa", "actor": "q", "findings": ["x" * 1000]}])
        line = next(ln for ln in body.splitlines() if "[qa by q]" in ln)
        self.assertLessEqual(len(line), 300 + len("  - [qa by q] "))
        self.assertTrue(line.endswith("…"))

    def test_section_is_capped_with_a_count_of_the_rest(self):
        findings = [f"finding {i} " + "y" * 280 for i in range(20)]
        body = self.render([{"gate": "review", "actor": "r", "findings": findings}])
        section = body.split(HEADING)[1].split("RELEVANT ARCHITECTURE")[0]
        self.assertLessEqual(len(section), packet.FINDINGS_SECTION_CHARS + 200)
        shown = section.count("[review by r]")
        self.assertIn(f"... {20 - shown} more", section)
        self.assertLess(shown, 20)

    def test_a_gate_with_no_findings_is_still_named(self):
        self.assertIn("recorded no findings",
                      self.render([{"gate": "qa", "actor": "q", "findings": []}]))


class OriginRepo(gp.Repo):
    def escalation(self, esc_id, need, resolution=None):
        self.log.append(make_event(
            event="ESCALATION_RAISED", actor="pm", project="p", task="T-1",
            data={"id": esc_id, "kind": "decision", "need": need, "blocking": False}))
        if resolution:
            self.log.append(make_event(event="ESCALATION_RESOLVED", actor="pm", project="p",
                                       data={"id": esc_id, "resolution": resolution}))

    def amend_origin(self, tid, esc_id):
        self.log.append(make_event(event="TASK_AMENDED", actor="pm", project="p", task=tid,
                                   data={"reason": "r", "changes": {"origin": esc_id}}),
                        finalize=gatesig.sign_pm(self.key))


class TestRunCarriesFindings(OriginRepo):
    def fail_review(self):
        self.log.append(make_event(event="REVIEW_FAILED", actor="rev-1", project="p", task="T-1",
                                   data={"findings": ["worker.py:12 leaks the slot"]}))

    def dry_run(self, role, *extra):
        code, body, _, _ = self.run_cli("run", "T-1", "--role", role, "--dry-run", *extra)
        self.assertEqual(code, 0)
        return body["packet"]

    def test_implementer_relaunch_carries_the_finding(self):
        self.task("T-1")
        self.fail_review()
        body = self.dry_run("backend-engineer")
        self.assertIn(HEADING, body)
        self.assertIn("[review by rev-1] worker.py:12 leaks the slot", body)

    def test_first_launch_has_no_findings_section(self):
        self.task("T-1", ready=False)
        self.assertNotIn(HEADING, self.dry_run("backend-engineer"))

    def test_gate_packet_does_not_get_it(self):
        self.task("T-1", group="solo")
        self.fail_review()
        self.assertNotIn("leaks the slot", self.dry_run("code-reviewer"))

    def test_origin_renders_the_escalation_title_and_resolution(self):
        self.task("T-1", ready=False)
        self.escalation("ESC-7", "pick a cache layer", "in-process LRU")
        self.amend_origin("T-1", "ESC-7")
        self.assertIn("ESC-7: pick a cache layer — resolution: in-process LRU",
                      self.dry_run("backend-engineer"))

    def test_open_escalation_says_open(self):
        self.task("T-1", ready=False)
        self.escalation("ESC-8", "undecided")
        self.amend_origin("T-1", "ESC-8")
        self.assertIn("ESC-8: undecided — resolution: open", self.dry_run("backend-engineer"))

    def test_no_origin_no_decision(self):
        self.task("T-1", ready=False)
        self.assertNotIn("resolution:", self.dry_run("backend-engineer"))


class TestGroupPacket(unittest.TestCase):
    TASKS = [{"id": "A-1", "title": "a"}, {"id": "B-1", "title": "b"}]

    def render(self, **kw):
        return packet.render_group(self.TASKS, group_id="g", why="w", diff_summary=None,
                                   verify="true", **kw)

    def test_decisions_render_under_their_task(self):
        body = self.render(decisions={"A-1": ["ESC-1: t — resolution: open"], "B-1": None})
        self.assertEqual(body.count("RELEVANT DECISIONS"), 1)
        self.assertLess(body.index("A-1 — a"), body.index("ESC-1: t"))
        self.assertLess(body.index("ESC-1: t"), body.index("B-1 — b"))

    def test_no_decisions_no_heading(self):
        self.assertNotIn("RELEVANT DECISIONS", self.render())

    def test_verdict_examples_state_the_evidence_rule(self):
        body = self.render()
        for needle in ("path:line", "criteria_met", "exit code", "no verdict"):
            self.assertIn(needle, body)

    def test_group_budget_still_enforced(self):
        with self.assertRaises(packet.PacketTooLarge):
            packet.render_group(self.TASKS, group_id="g", why="w", verify="true",
                                diff_summary="d" * 400_000)


class TestGroupRunCarriesDecisions(OriginRepo):
    def test_gate_group_dry_run_renders_origin_under_its_task(self):
        self.task("T-1", group="g"), self.task("T-2", group="g")
        self.escalation("ESC-9", "split the gate", "yes")
        self.amend_origin("T-2", "ESC-9")
        code, body, _, _ = self.run_cli("gate-group", "g", "--role", "code-reviewer", "--dry-run")
        self.assertEqual(code, 0, body)
        text = body["packet"]
        self.assertIn("ESC-9: split the gate — resolution: yes", text)
        self.assertGreater(text.index("ESC-9"), text.index("T-2 —"))


if __name__ == "__main__":
    unittest.main()
