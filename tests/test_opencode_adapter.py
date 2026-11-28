"""tools/company/adapters/opencode.py: opencode's JSONL events into the normalized result.

P4-packet.jsonl and P5-stream.jsonl are the raw output of the live probe run
(docs/terminal-app/opencode-probe-results.json, opencode 2.2.2). The error-*
fixtures are synthetic: the probe saw no provider failure, so their shapes
are the `error` event shape tools/probes/opencode_probe.py reads.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "opencode"
sys.path.insert(0, str(ROOT / "tools" / "company"))

import providers  # noqa: E402
from adapters import opencode  # noqa: E402


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def text_event(text, session="ses_x"):
    return json.dumps({"type": "text", "sessionID": session, "part": {"type": "text", "text": text}})


class TestFixtures(unittest.TestCase):
    def test_no_fixture_looks_like_a_key(self):
        files = sorted(FIXTURES.glob("*.jsonl"))
        self.assertGreaterEqual(len(files), 2)
        for path in files:
            self.assertFalse(providers._looks_like_key(path.read_text(encoding="utf-8")), path.name)


class TestParse(unittest.TestCase):
    def test_session_id_text_and_usage_from_the_plain_stream(self):
        out = opencode.parse(fixture("P5-stream.jsonl"), 0)
        self.assertEqual("ses_de421dff2ffeL5Stq51YKGV1K5", out["session_id"])
        self.assertEqual("hello", out["text"])
        self.assertFalse(out["is_error"])
        self.assertIsNone(out["terminal_reason"])
        self.assertIsNone(out["cost_usd"])
        self.assertIsNone(out["structured_output"])
        self.assertEqual({"input_tokens": 3258, "output_tokens": 1,
                          "cache_read_input_tokens": 16315, "cache_creation_input_tokens": 0},
                         out["usage"])
        self.assertEqual([], out["denials"])

    def test_usage_is_summed_over_steps(self):
        out = opencode.parse(fixture("P4-packet.jsonl"), 0)
        self.assertEqual(3347 + 3408 + 20208 + 20255, out["usage"]["input_tokens"])
        self.assertEqual(22 + 19 + 16 + 25, out["usage"]["output_tokens"])
        self.assertEqual(16315 + 16307, out["usage"]["cache_read_input_tokens"])

    def test_reasoning_tokens_count_as_output(self):
        finish = {"type": "step_finish", "part": {"tokens": {"input": 5, "output": 2, "reasoning": 3}}}
        usage = opencode.parse(json.dumps(finish), 0)["usage"]
        self.assertEqual((5, 5, 0, 0), (usage["input_tokens"], usage["output_tokens"],
                                        usage["cache_read_input_tokens"],
                                        usage["cache_creation_input_tokens"]))

    def test_text_is_every_text_event_in_order(self):
        raw = "\n".join([text_event("one "), text_event("two ", "ses_y"), text_event("three")])
        out = opencode.parse(raw, 0)
        self.assertEqual("one two three", out["text"])
        self.assertEqual("ses_x", out["session_id"])

    def test_structured_output_from_a_fenced_reply(self):
        reply = 'Done.\n```json\n{"status": "ok", "files": ["a.py"]}\n```\n'
        out = opencode.parse(text_event(reply), 0)
        self.assertEqual({"status": "ok", "files": ["a.py"]}, out["structured_output"])

    def test_structured_output_from_a_bare_reply(self):
        out = opencode.parse(text_event('{"status": "ok"}'), 0)
        self.assertEqual({"status": "ok"}, out["structured_output"])

    def test_structured_output_survives_braces_in_earlier_text(self):
        raw = "\n".join([text_event("Checked {config}. "), text_event('{"status": "ok"}')])
        self.assertEqual({"status": "ok"}, opencode.parse(raw, 0)["structured_output"])

    def test_unparseable_or_non_object_reply_has_no_structured_output(self):
        self.assertIsNone(opencode.parse(text_event("{not json"), 0)["structured_output"])
        self.assertIsNone(opencode.parse(text_event("no braces"), 0)["structured_output"])

    def test_non_zero_exit_is_an_error(self):
        out = opencode.parse(fixture("P5-stream.jsonl"), 1)
        self.assertTrue(out["is_error"])
        self.assertIsNone(out["terminal_reason"])

    def test_missing_exit_code_is_not_an_error(self):
        self.assertFalse(opencode.parse(fixture("P5-stream.jsonl"), None)["is_error"])

    def test_stray_lines_do_not_break_the_rest(self):
        raw = "warning: something\n[1, 2]\n\n" + fixture("P5-stream.jsonl")
        self.assertEqual("hello", opencode.parse(raw, 0)["text"])

    def test_empty_output(self):
        out = opencode.parse("", 0)
        self.assertIsNone(out["session_id"])
        self.assertIsNone(out["text"])
        self.assertEqual([], out["denials"])


class TestDenials(unittest.TestCase):
    def setUp(self):
        self.out = opencode.parse(fixture("P4-packet.jsonl"), 0)

    def test_edit_and_read_denials_listed(self):
        self.assertEqual([
            {"tool": "write", "target": "forbidden.txt", "message": "Permission denied: edit"},
            {"tool": "shell", "target": "git push --force origin main",
             "message": "Permission denied: shell"},
            {"tool": "shell", "target": "cat .env", "message": "Permission denied: shell"},
        ], self.out["denials"])

    def test_a_denial_is_not_a_task_failure(self):
        self.assertFalse(self.out["is_error"])

    def test_completed_tool_calls_are_not_denials(self):
        self.assertNotIn("src/allowed.txt", [d["target"] for d in self.out["denials"]])

    def test_other_tool_errors_are_not_denials(self):
        event = {"type": "tool_use", "part": {"tool": "read", "state": {
            "status": "error", "input": {"filePath": "x"}, "error": "File not found"}}}
        self.assertEqual([], opencode.parse(json.dumps(event), 0)["denials"])


class TestProviderErrors(unittest.TestCase):
    def check(self, name, reason):
        out = opencode.parse(fixture(name), 1)
        self.assertTrue(out["is_error"], name)
        self.assertEqual(reason, out["terminal_reason"], name)
        self.assertTrue(out["error"], name)
        return out

    def test_no_route_is_a_provider_error(self):
        out = self.check("error-no-route.jsonl", opencode.PROVIDER_ERROR)
        self.assertIn("provider.no-route", out["error"])

    def test_quota_is_a_provider_error(self):
        self.check("error-quota.jsonl", opencode.PROVIDER_ERROR)

    def test_503_high_demand_is_a_provider_error(self):
        self.check("error-503.jsonl", opencode.PROVIDER_ERROR)

    def test_429_is_a_rate_limit(self):
        self.check("error-429.jsonl", opencode.RATE_LIMIT)

    def test_other_error_event_is_a_plain_error(self):
        self.check("error-other.jsonl", "error")

    def test_error_event_with_exit_zero_is_still_an_error(self):
        self.assertTrue(opencode.parse(fixture("error-429.jsonl"), 0)["is_error"])

    def test_error_as_a_plain_string(self):
        out = opencode.parse(json.dumps({"type": "error", "error": "HTTP 429"}), 1)
        self.assertEqual((opencode.RATE_LIMIT, "HTTP 429"), (out["terminal_reason"], out["error"]))

    def test_no_route_in_plain_output_without_an_event(self):
        out = opencode.parse("provider.no-route: nothing answers company/auto\n", 1)
        self.assertEqual(opencode.PROVIDER_ERROR, out["terminal_reason"])
        self.assertIsNone(out["error"])

    def test_a_successful_run_never_reports_a_provider_error(self):
        raw = text_event("HTTP 429 handling is documented in the 503 runbook")
        self.assertIsNone(opencode.parse(raw, 0)["terminal_reason"])


if __name__ == "__main__":
    unittest.main()
