"""TA-07: `company pm` and `company engine status|check`. HOME, COMPANY_HOME and
the repo are temp dirs, exec is patched, and the gateway probe and binary
detection are patched: nothing launches, spends tokens or reaches the network."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools" / "install"))
sys.path.insert(0, str(ROOT / "tools" / "company"))

from eventlog import EventLog, make_event  # noqa: E402
import gatesig  # noqa: E402
import harness  # noqa: E402
import harnesses  # noqa: E402
import machine  # noqa: E402
import providers  # noqa: E402
import sandboxrun  # noqa: E402
import services  # noqa: E402
from engines import opencode as opencode_engine  # noqa: E402
from verbs import engine, pm  # noqa: E402

KEY = "sk-freellm-0123456789abcdef0123456789abcdef"
URL = "http://127.0.0.1:3001/v1"
OPENCODE_ARGV = ["opencode", "mini", "--standalone", "--agent", "company-pm"]
GATEWAY = {"auth": "env", "key_ref": "FREELLMAPI_API_KEY", "trust": "third_party",
           "free_tier": True, "base_url": URL}


def run(fn, **kw):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            fn(SimpleNamespace(**kw))
        except SystemExit as exc:
            code = exc.code or 0
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(os.path.realpath(tmp.name))
        self.home = base / "home"
        self.machine_home = base / "chome"
        self.repo = base / "repo"
        self.root = self.repo / ".company"
        for d in (self.home, self.root / "events", self.root / "config"):
            d.mkdir(parents=True)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("COMPANY_", "CLAUDE_", "CODEX_", "OPENAI_", "ANTHROPIC_"))}
        env.update(HOME=str(self.home), COMPANY_HOME=str(self.machine_home),
                   COMPANY_ROOT=str(self.root))
        for patch in (mock.patch.dict(os.environ, env, clear=True),
                      mock.patch.object(Path, "home", return_value=self.home)):
            patch.start()
            self.addCleanup(patch.stop)
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)

    def providers(self, cfg, where=None):
        path = (where or self.root) / "config" / "providers.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(cfg))

    def route_gateway(self):
        """The machine layer's FreeLLMAPI provider, as freellmapi.register writes it."""
        self.providers({"default": "freellmapi", "providers": {"freellmapi": GATEWAY}},
                       where=self.machine_home)
        machine.update(freellmapi={"url": URL})
        machine.set_credential("FREELLMAPI_API_KEY", KEY)

    def wire_pm_json(self):
        from engines import opencode
        opencode.wire(pm.PLUGIN_ROOT, self.home, self.machine_home)

    def consent(self, granted=True):
        sign = gatesig.pm_signer(self.root)
        EventLog(self.root).append(make_event(
            event="FREE_TIER_CONSENT", actor="company-pm", project="p",
            data={"provider": "freellmapi", "granted": granted,
                  "notice_sha256": providers.notice_sha256()}), finalize=sign)

    def dry_run(self, engine_name):
        code, out, err = run(pm.cmd_pm, engine=engine_name, dry_run=True, root=None)
        return code, out, err


class TestPmArgv(Base):
    def test_claude(self):
        argv, env, remove = pm.build("claude", self.root)
        model = yaml.safe_load((ROOT / "config" / "staffing.yaml").read_text())[
            "policy"]["pm_session"]["model"]
        self.assertEqual(argv, ["claude", "--agent", "company-pm", "--model", model])
        self.assertEqual((env, remove), ({}, []))

    def test_opencode(self):
        self.route_gateway()
        self.consent()
        self.wire_pm_json()
        argv, env, remove = pm.build("opencode", self.root)
        self.assertEqual(argv, OPENCODE_ARGV)
        self.assertEqual(env, {"OPENCODE_CONFIG": str(self.machine_home / "opencode" / "pm.json"),
                               "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
                               "PWD": os.getcwd(), "COMPANY_PROVIDER_BASE_URL": URL,
                               "COMPANY_PROVIDER_KEY": KEY})
        self.assertEqual(remove, ["FREELLMAPI_API_KEY", "OPENCODE_CONFIG_PROJECT_DISABLE",
                                  "OPENCODE_CONFIG_CONTENT", "OPENCODE_CONFIG_DIR"])

    def test_codex_uses_the_workers_hook_layer_and_the_persona_prompt(self):
        argv, env, remove = pm.build("codex", self.root)
        layer = next(t for t in harness.load_config(self.root)["harnesses"]["codex"]["command"]
                     if t.startswith("hooks.PreToolUse="))
        self.assertEqual(argv, ["codex", "-c", layer.replace("{plugin_root}", str(pm.PLUGIN_ROOT)),
                                harness.load_persona(pm.PLUGIN_ROOT, "company-pm")])
        self.assertIn(f"{pm.PLUGIN_ROOT}/hooks/guard.py' codex", argv[2])
        self.assertEqual((env, remove), ({}, []))

    def test_dry_run_prints_argv_and_env_names_never_values(self):
        self.route_gateway()
        self.consent()
        self.wire_pm_json()
        code, out, err = self.dry_run("opencode")
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertEqual(shown["argv"], OPENCODE_ARGV)
        self.assertEqual(shown["env_set"], ["COMPANY_PROVIDER_BASE_URL", "COMPANY_PROVIDER_KEY",
                                            "OPENCODE_CONFIG",
                                            "OPENCODE_DISABLE_PROJECT_CONFIG", "PWD"])
        self.assertNotIn(KEY, out)
        self.assertNotIn(URL, out)

    def test_dry_run_shortens_the_persona_only_in_the_print(self):
        code, out, _ = self.dry_run("codex")
        self.assertEqual(code, 0)
        argv = json.loads(out)["argv"]
        self.assertEqual(argv[:2], ["codex", "-c"])
        self.assertIn("chars]", argv[3])


class TestPmRefusals(Base):
    def test_agy_is_refused_pointing_at_engines_md(self):
        code, _, err = self.dry_run("agy")
        self.assertEqual(code, 1)
        self.assertIn("docs/terminal-app/ENGINES.md", err)

    def test_refused_inside_a_worker(self):
        with mock.patch.dict(os.environ, {"COMPANY_ACTOR": "backend-engineer-01"}):
            code, _, err = self.dry_run("claude")
        self.assertEqual(code, 2)
        self.assertIn("refuses to run inside a launched worker", err)

    def test_free_tier_needs_this_repos_consent(self):
        self.route_gateway()
        self.wire_pm_json()
        code, _, err = self.dry_run("opencode")
        self.assertEqual(code, 1)
        self.assertIn("company consent free-tier", err)
        self.consent()
        self.assertEqual(self.dry_run("opencode")[0], 0)
        self.consent(granted=False)
        self.assertEqual(self.dry_run("opencode")[0], 1)

    def test_opencode_without_pm_json_is_refused(self):
        self.route_gateway()
        self.consent()
        code, _, err = self.dry_run("opencode")
        self.assertEqual(code, 1)
        self.assertIn("pm.json", err)

    def test_native_trust_none_still_refuses_a_native_login(self):
        spec = {"harnesses": {"claude": {"native_trust": "none"}}}
        with mock.patch.object(harness, "load_config", return_value=spec):
            code, _, err = self.dry_run("claude")
        self.assertEqual(code, 1)
        self.assertIn("no first-party login", err)

    def test_the_plugins_opencode_entry_opens_on_a_routed_provider(self):
        self.assertEqual(
            harness.load_config(self.root)["harnesses"]["opencode"]["native_trust"], "none")
        self.providers({"roles": {"company-pm": "paid"}, "providers": {
            "paid": {"auth": "none", "trust": "third_party", "max_classification": "SECRET"}}},
            where=self.machine_home)
        self.wire_pm_json()
        code, _, err = self.dry_run("opencode")
        self.assertEqual(code, 0, err)

    def test_opencode_without_a_provider_is_refused(self):
        code, _, err = self.dry_run("opencode")
        self.assertEqual(code, 1)
        self.assertIn("route company-pm to a provider", err)

    def route_paid(self, ceiling):
        self.providers({"roles": {"company-pm": "paid"}, "providers": {
            "paid": {"auth": "none", "trust": "third_party", "max_classification": ceiling}}})

    def test_classification_above_the_ceiling_is_refused(self):
        self.route_paid("PUBLIC")  # the project defaults to INTERNAL
        code, _, err = self.dry_run("claude")
        self.assertEqual(code, 1)
        self.assertIn("may see at most PUBLIC", err)
        self.route_paid("INTERNAL")
        self.assertEqual(self.dry_run("claude")[0], 0)

    def test_a_codex_without_provider_env_cannot_be_pointed_at_a_provider(self):
        self.route_paid("SECRET")
        code, _, err = self.dry_run("codex")
        self.assertEqual(code, 1)
        self.assertIn("no provider_env", err)

    def test_a_redirected_native_login_is_refused(self):
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude" / "settings.json").write_text(
            json.dumps({"env": {"ANTHROPIC_BASE_URL": "https://elsewhere.example"}}))
        code, _, err = self.dry_run("claude")
        self.assertEqual(code, 1)
        self.assertIn("ANTHROPIC_BASE_URL", err)
        with mock.patch.dict(os.environ, {"OPENAI_BASE_URL": "https://elsewhere.example"}):
            code, _, err = self.dry_run("codex")
        self.assertEqual(code, 1)
        self.assertIn("OPENAI_BASE_URL", err)


class TestPmExec(Base):
    def test_execs_with_the_provider_env_and_without_the_key_ref(self):
        self.route_gateway()
        self.consent()
        self.wire_pm_json()
        os.environ["FREELLMAPI_API_KEY"] = KEY
        # Inherited names that would re-enable project config or layer over pm.json.
        os.environ.update({name: "0" for name in opencode_engine.PM_STRIP_ENV},
                          OPENCODE_DISABLE_PROJECT_CONFIG="0")
        with mock.patch.object(os, "execvpe") as execvpe:
            code, _, _ = run(pm.cmd_pm, engine="opencode", dry_run=False, root=None)
        execvpe.assert_called_once()
        file, argv, env = execvpe.call_args.args
        self.assertEqual((file, argv), ("opencode", OPENCODE_ARGV))
        self.assertEqual(env["OPENCODE_DISABLE_PROJECT_CONFIG"], "1")
        for name in opencode_engine.PM_STRIP_ENV:
            self.assertNotIn(name, env)
        self.assertEqual(env["COMPANY_PROVIDER_KEY"], KEY)
        self.assertNotIn("FREELLMAPI_API_KEY", env)

    def test_engine_comes_from_the_flag_then_the_machine_then_harness_yaml(self):
        self.assertEqual(engine.pick_engine(None, self.root), "claude")
        machine.update(engine="codex")
        self.assertEqual(engine.pick_engine(None, self.root), "codex")
        self.assertEqual(engine.pick_engine("agy", self.root), "agy")

    def test_a_missing_binary_is_reported(self):
        with mock.patch.object(os, "execvpe", side_effect=FileNotFoundError):
            code, _, err = run(pm.cmd_pm, engine="claude", dry_run=False, root=None)
        self.assertEqual(code, 1)
        self.assertIn("claude is not on PATH", err)


class TestEngineStatus(Base):
    FOUND = {"path": "/usr/local/bin/claude", "version": "2.1.331"}
    HEALTH = {"ok": True, "models": ["auto", "m2"], "error": None}

    def status(self, engine_name="claude", **kw):
        with mock.patch.object(harnesses, "detect", return_value=self.FOUND), \
             mock.patch.object(services, "health", return_value=self.HEALTH) as health:
            code, out, err = run(engine.cmd_engine_status, engine=engine_name, json=True,
                                 root=None, **kw)
        self.assertEqual(code, 0, err)
        return json.loads(out), health

    def test_keys_for_the_native_default(self):
        data, health = self.status()
        self.assertEqual(set(data), {"engine", "binary", "version", "launchable", "reasons",
                                     "guards", "sandbox", "provider", "terms_ack", "freellmapi",
                                     "eligibility"})
        self.assertEqual((data["engine"], data["binary"], data["version"], data["launchable"]),
                         ("claude", "/usr/local/bin/claude", "2.1.331", True))
        self.assertEqual(data["guards"], "claude-plugin")
        self.assertEqual(set(data["sandbox"]), {"mode", "platform", "network_confined"})
        self.assertEqual(data["provider"], {"name": "native", "trust": "first_party",
                                            "key_set": None})
        self.assertEqual(data["terms_ack"], {"date": None, "license_name": None})
        self.assertIsNone(data["freellmapi"])
        health.assert_not_called()

    def test_free_tier_provider_gateway_terms_and_consent(self):
        self.route_gateway()
        machine.update(terms_ack={"date": "2026-11-27", "license_name": "MIT",
                                  "text_sha256": "abc"})
        data, health = self.status("opencode")
        self.assertEqual(data["provider"], {"name": "freellmapi", "trust": "third_party",
                                            "key_set": True})
        self.assertEqual(data["terms_ack"], {"date": "2026-11-27", "license_name": "MIT"})
        self.assertEqual(data["freellmapi"], {"url": URL, "ok": True, "error": None, "models": 2})
        health.assert_called_once_with(URL, KEY)
        self.assertEqual(data["eligibility"], "free-tier consent for this repo: not given: "
                                              "run `company consent free-tier`")
        self.assertFalse(data["launchable"])  # the patched version is not the verified one
        self.consent()
        data, _ = self.status("opencode")
        self.assertRegex(data["eligibility"], r"^free-tier consent for this repo: given \d{4}-")
        self.assertNotIn(KEY, json.dumps(data))

    def test_network_confinement_is_what_the_wrapper_enforces(self):
        self.route_gateway()
        # bwrap always runs the worker in its own network namespace (TA-05,
        # e13e626): only an `inherit` policy leaves it unconfined.
        for backend, confined in (("seatbelt", True), ("bwrap", True), ("none", False)):
            with mock.patch.object(sandboxrun, "mode", return_value=backend):
                data, _ = self.status("opencode")
            self.assertEqual(data["sandbox"]["network_confined"], confined, backend)
        self.providers({"default": "paid", "providers": {
            "paid": {"auth": "none", "trust": "third_party", "max_classification": "SECRET",
                     "base_url": "https://models.example/v1"}}})
        with mock.patch.object(sandboxrun, "mode", return_value="seatbelt"):
            data, _ = self.status("opencode")
        self.assertFalse(data["sandbox"]["network_confined"])

    def test_classification_versus_ceiling(self):
        self.providers({"default": "paid", "providers": {
            "paid": {"auth": "none", "trust": "third_party", "max_classification": "PUBLIC"}}})
        data, _ = self.status()
        self.assertEqual(data["eligibility"], "classification INTERNAL versus provider ceiling "
                                              "PUBLIC: ABOVE the ceiling: the PM will refuse to launch")

    def test_the_text_report_never_prints_the_key(self):
        self.route_gateway()
        with mock.patch.object(harnesses, "detect", return_value=self.FOUND), \
             mock.patch.object(services, "health", return_value=self.HEALTH):
            code, out, _ = run(engine.cmd_engine_status, engine="opencode", json=False, root=None)
        self.assertEqual(code, 0)
        self.assertIn("key set: yes", out)
        self.assertNotIn(KEY, out)

    def test_check_exits_1_when_the_engine_cannot_launch(self):
        with mock.patch.object(harnesses, "detect", return_value=self.FOUND):
            code, out, _ = run(engine.cmd_engine_check, engine="claude", root=None)
            self.assertEqual(code, 0)
            code, out, _ = run(engine.cmd_engine_check, engine="agy", root=None)
        self.assertEqual(code, 1)
        self.assertIn("catalogued only", out)

    def test_outside_a_repo_the_machine_facts_still_report(self):
        os.environ.pop("COMPANY_ROOT")
        os.chdir(self.home)
        data, _ = self.status()
        self.assertEqual(data["eligibility"], "native login: no provider eligibility check")


if __name__ == "__main__":
    unittest.main()
