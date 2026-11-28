"""Free-tier consent (TA-03): a PM-signed FREE_TIER_CONSENT, typed `yes`, is
the only thing that lets a free_tier provider launch for this repo."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

from eventlog import EVENTS, EventLog, compact, make_event  # noqa: E402
import gatesig  # noqa: E402
import outbox  # noqa: E402
import providers  # noqa: E402
from verbs import consent  # noqa: E402

PROVIDERS = """\
default: freeA
roles:
  security-reviewer: freeA
providers:
  freeA: {auth: none, trust: third_party, free_tier: true}
  freeB: {auth: none, trust: third_party, free_tier: true}
  paid: {auth: none, trust: third_party, max_classification: PUBLIC}
"""


class ConsentCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(os.path.realpath(self.tmp.name))
        self.root = base / "repo" / ".company"
        (self.root / "events").mkdir(parents=True)
        (self.root / "config").mkdir()
        (self.root / "config" / "providers.yaml").write_text(PROVIDERS)
        self.notice = base / "free-tier.txt"
        self.notice.write_text("v1 of the notice\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
        env["COMPANY_HOME"] = str(base / "chome")
        patches = [mock.patch.dict(os.environ, env, clear=True),
                   mock.patch.object(providers, "FREE_TIER_NOTICE", self.notice),
                   # a person at a terminal; TestConsentNeedsATerminal covers the rest
                   mock.patch.object(consent, "_at_terminal", return_value=True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        self.log = EventLog(self.root)

    def spec(self, name="freeA"):
        return providers.resolve(providers.load_config(self.root), None) \
            if name == "freeA" else {**providers.load_config(self.root)["providers"][name],
                                     "_name": name}

    def eligible(self, name="freeA"):
        providers.check_eligibility(self.spec(name), self.root)

    def run_verb(self, answer, revoke=False, provider=None):
        args = types.SimpleNamespace(root=str(self.root), provider=provider, revoke=revoke,
                                     project="p", actor=None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as ctx:
            consent.cmd_consent_free_tier(args, input_fn=lambda: answer)
        return ctx.exception.code, out.getvalue()

    def consents(self):
        return [e for e in self.log.read() if e["event"] == "FREE_TIER_CONSENT"]

    def agree(self, **kw):
        self.assertEqual(self.run_verb("yes", **kw)[0], 0)


class TestConsentGate(ConsentCase):
    def test_no_consent_is_ineligible_with_the_instruction(self):
        gatesig.load_key(self.root, create=True)
        with self.assertRaises(providers.ProviderIneligible) as ctx:
            self.eligible()
        self.assertEqual(str(ctx.exception),
                         "free-tier models may receive this repo's code only after you agree "
                         "for this repo: run `company consent free-tier`")

    def test_typed_yes_grants(self):
        code, shown = self.run_verb("yes")
        self.assertEqual(code, 0)
        self.eligible()
        (ev,) = self.consents()
        self.assertEqual(ev["data"]["provider"], "freeA")  # the one the project routes to
        self.assertIs(ev["data"]["granted"], True)
        self.assertEqual(ev["data"]["notice_sha256"], providers.notice_sha256())
        self.assertIn("v1 of the notice", shown)
        self.assertIn(str(self.root.parent), shown)
        self.assertIn("freeA", shown)

    def test_anything_but_exactly_yes_appends_nothing(self):
        for answer in ("y", "YES", "yes ", "no", "", "yes please"):
            with self.subTest(answer=answer):
                self.assertEqual(self.run_verb(answer)[0], 1)
        self.assertEqual(self.consents(), [])
        with self.assertRaises(providers.ProviderIneligible):
            self.eligible()

    def test_end_of_input_is_not_consent(self):
        args = types.SimpleNamespace(root=str(self.root), provider=None, revoke=False,
                                     project="p", actor=None)

        def eof():
            raise EOFError
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            consent.cmd_consent_free_tier(args, input_fn=eof)
        self.assertEqual(ctx.exception.code, 1)
        self.assertEqual(self.consents(), [])

    def test_revoke_blocks_again_and_needs_its_own_yes(self):
        self.agree()
        self.assertEqual(self.run_verb("no", revoke=True)[0], 1)
        self.eligible()
        self.agree(revoke=True)
        self.assertIs(self.consents()[-1]["data"]["granted"], False)
        with self.assertRaises(providers.ProviderIneligible):
            self.eligible()
        self.agree()  # and consent can be given again
        self.eligible()

    def test_an_unsigned_line_appended_by_hand_does_not_count(self):
        gatesig.load_key(self.root, create=True)
        self.log.append(make_event(
            event="FREE_TIER_CONSENT", actor="be-1", project="p",
            data={"provider": "freeA", "granted": True,
                  "notice_sha256": providers.notice_sha256()}))
        self.assertEqual(len(self.consents()), 1)
        with self.assertRaises(providers.ProviderIneligible):
            self.eligible()

    def test_an_unsigned_grant_cannot_undo_a_signed_revoke(self):
        self.agree()
        self.agree(revoke=True)
        self.log.append(make_event(
            event="FREE_TIER_CONSENT", actor="be-1", project="p",
            data={"provider": "freeA", "granted": True,
                  "notice_sha256": providers.notice_sha256()}))
        with self.assertRaises(providers.ProviderIneligible):
            self.eligible()

    def test_consent_for_another_provider_does_not_count(self):
        self.agree(provider="freeB")
        self.eligible("freeB")
        with self.assertRaises(providers.ProviderIneligible):
            self.eligible("freeA")

    def test_a_changed_notice_voids_consent(self):
        self.agree()
        self.eligible()
        self.notice.write_text("v2 of the notice\n")
        with self.assertRaises(providers.ProviderIneligible):
            self.eligible()
        self.agree()
        self.eligible()

    def test_native_and_classified_providers_are_unaffected(self):
        providers.check_eligibility({"_name": "native", "auth": "native"}, self.root)
        # not consent-gated: the project's classification (INTERNAL) decides
        with self.assertRaises(providers.ProviderIneligible) as ctx:
            providers.check_eligibility(self.spec("paid"), self.root)
        self.assertIn("may see at most PUBLIC", str(ctx.exception))


class TestNoSigningKey(ConsentCase):
    """With no key nothing can be verified: the log's own `_pm_signed` is just
    text anyone who can write the log put there."""

    def forge(self):
        line = make_event(event="FREE_TIER_CONSENT", actor="company-pm", project="p",
                          data={"provider": "freeA", "granted": True,
                                "notice_sha256": providers.notice_sha256()})
        line.update(seq=len(self.log.read()) + 1, _pm_signed=True)
        with open(self.log.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")
        self.assertIs(self.log.read()[-1]["_pm_signed"], True)

    def assert_refused_for_the_key(self):
        with self.assertRaises(providers.ProviderIneligible) as ctx:
            self.eligible()
        self.assertIn("signing key", str(ctx.exception))
        self.assertIn("missing", str(ctx.exception))
        self.assertIn("company consent free-tier", str(ctx.exception))

    def test_a_forged_pm_signed_line_is_not_consent_without_a_key(self):
        self.forge()
        self.assertFalse(gatesig.key_path(self.root).exists())
        self.assert_refused_for_the_key()
        self.assertFalse(gatesig.key_path(self.root).exists())  # checking never creates one

    def test_an_empty_or_garbled_key_file_is_a_missing_key(self):
        self.forge()
        gatesig.key_path(self.root).parent.mkdir()
        for content in ("", "not hex\n"):
            with self.subTest(content=content):
                gatesig.key_path(self.root).write_text(content)
                self.assert_refused_for_the_key()

    def test_a_real_consent_stops_counting_when_the_key_is_gone(self):
        self.agree()
        self.eligible()
        gatesig.key_path(self.root).unlink()
        self.assert_refused_for_the_key()

    def test_a_forged_pm_signed_line_is_not_consent_with_a_key(self):
        gatesig.load_key(self.root, create=True)
        self.forge()
        with self.assertRaises(providers.ProviderIneligible):
            self.eligible()


class TestVerb(ConsentCase):
    def test_refused_inside_a_worker(self):
        with mock.patch.dict(os.environ, {"COMPANY_ACTOR": "be-1"}):
            code, _ = self.run_verb("yes")
        self.assertEqual(code, 2)
        self.assertEqual(self.consents(), [])

    def test_an_explicit_provider_must_be_a_free_tier_one(self):
        self.assertEqual(self.run_verb("yes", provider="paid")[0], 1)
        self.assertEqual(self.run_verb("yes", provider="nope")[0], 1)
        self.assertEqual(self.consents(), [])

    def test_two_routed_free_providers_need_an_explicit_choice(self):
        (self.root / "config" / "providers.yaml").write_text(
            PROVIDERS.replace("security-reviewer: freeA", "security-reviewer: freeB"))
        self.assertEqual(self.run_verb("yes")[0], 1)
        self.agree(provider="freeB")

    def test_no_routed_free_provider_is_an_error(self):
        (self.root / "config" / "providers.yaml").write_text("default: native\nproviders: {}\n")
        self.assertEqual(self.run_verb("yes")[0], 1)

    def test_the_notice_says_what_the_acceptance_text_requires(self):
        text = (HERE.parent / "tools" / "company" / "notices" / "free-tier.txt").read_text()
        for phrase in ("train", "source code", "personal experimentation", "production",
                       "terms", "company consent free-tier --revoke", "per repo"):
            self.assertIn(phrase, text)

    def test_registers_as_company_consent_free_tier(self):
        import argparse
        parser = argparse.ArgumentParser()
        consent.register(parser.add_subparsers(dest="cmd"))
        args = parser.parse_args(["consent", "free-tier", "--provider", "x", "--revoke"])
        self.assertEqual((args.provider, args.revoke), ("x", True))
        self.assertIs(args.fn, consent.cmd_consent_free_tier)


# Captured before ConsentCase patches it out.
AT_TERMINAL = consent._at_terminal


class TestConsentNeedsATerminal(ConsentCase):
    def with_streams(self, stdin_tty, stdout_tty):
        stdin = mock.Mock(**{"isatty.return_value": stdin_tty})
        stdout = io.StringIO()
        stdout.isatty = lambda: stdout_tty
        asked = []
        args = types.SimpleNamespace(root=str(self.root), provider=None, revoke=False,
                                     project="p", actor=None)
        with mock.patch.object(consent, "_at_terminal", AT_TERMINAL), \
                mock.patch.object(sys, "stdin", stdin), \
                contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as ctx:
            consent.cmd_consent_free_tier(args, input_fn=lambda: asked.append(1) or "yes")
        return ctx.exception.code, len(asked)

    def test_either_end_off_a_terminal_is_refused_before_asking(self):
        for ttys in ((False, True), (True, False), (False, False)):
            with self.subTest(stdin_stdout=ttys):
                self.assertEqual(self.with_streams(*ttys), (2, 0))
        self.assertEqual(self.consents(), [])

    def test_both_ends_on_a_terminal_may_agree(self):
        self.assertEqual(self.with_streams(True, True), (0, 1))
        self.eligible()

    def test_a_closed_or_missing_stdin_is_not_a_terminal(self):
        closed = io.StringIO()
        closed.close()
        for stdin in (None, closed):
            with mock.patch.object(sys, "stdin", stdin):
                self.assertFalse(AT_TERMINAL())

    def test_yes_piped_into_the_real_cli_records_nothing(self):
        result = subprocess.run(
            [sys.executable, str(HERE.parent / "tools" / "company" / "cli.py"),
             "--root", str(self.root), "consent", "free-tier", "--provider", "freeA",
             "--project", "p"],
            input="yes\n", capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("needs a person at a terminal", result.stderr)
        self.assertEqual(self.consents(), [])


class TestWorkerCannotSpoolConsent(ConsentCase):
    def test_outbox_ingest_rejects_a_spooled_consent(self):
        self.assertIn("FREE_TIER_CONSENT", EVENTS)
        self.assertNotIn("FREE_TIER_CONSENT", outbox.WORKER_EVENTS)
        self.assertIn("FREE_TIER_CONSENT", gatesig.PM_EVENTS)
        box = self.root / "outbox" / "be-1-abc" / "events.jsonl"
        box.parent.mkdir(parents=True)
        box.write_text(compact(make_event(
            event="FREE_TIER_CONSENT", actor="be-1", project="p", task="T-1",
            data={"provider": "freeA", "granted": True,
                  "notice_sha256": providers.notice_sha256()})) + "\n")
        with mock.patch.dict(os.environ):
            os.environ.pop("COMPANY_OUTBOX", None)
            result = outbox.ingest(self.root, box, project="p", actor="be-1",
                                   task_ids=["T-1"])
        self.assertEqual(result, {"accepted": 0, "rejected": 1})
        self.assertEqual(self.consents(), [])
        with self.assertRaises(providers.ProviderIneligible):
            self.eligible()


if __name__ == "__main__":
    unittest.main()
