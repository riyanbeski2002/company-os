"""tools/probes/goose_probe.py against a FAKE goose — no real goose, no network."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "goose_probe"
SHARED = ROOT / "tests" / "fixtures" / "opencode_probe"  # fake ps, lsof, sandbox passthrough
sys.path.insert(0, str(ROOT / "tools" / "probes"))
import goose_probe as gp  # noqa: E402
import opencode_probe as op  # noqa: E402

KEY = "sk-test-SECRETVALUE-123"
HOME = "/home/fake-probe-user"
ARGS = ["--base-url", "http://localhost:3001/v1", "--key-env", "PROBE_TEST_KEY", "--model", "fake-model"]


def passthrough_sandbox(ws, base_url):
    return [sys.executable, str(SHARED / "sandbox_passthrough.py")], "profile", "passthrough"


@contextlib.contextmanager
def fake_host(tmp):
    """Fake goose first on PATH, short waits, fake home and key."""
    env = {"PATH": os.pathsep.join([str(FIXTURES), str(SHARED), os.environ["PATH"]]),
           "PROBE_TEST_KEY": KEY, "HOME": HOME, "FAKE_PS_REGISTRY": str(Path(tmp) / "ps-registry")}
    with mock.patch.dict(os.environ, env), mock.patch.object(op, "CPU_GAP", 0.2), \
            mock.patch.object(op, "TERM_WAIT", 3), mock.patch.object(op, "sandbox_prefix", passthrough_sandbox):
        yield


class ProbeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "out"
        stack = contextlib.ExitStack()
        stack.enter_context(fake_host(self.tmp.name))
        self.addCleanup(stack.close)

    def kit(self, *extra):
        return op.Kit(op.parse_args("t", "t", [*ARGS, "--out", str(self.out), *extra], "x"), gp.SPEC)


class FullRun(unittest.TestCase):
    """One complete run of every probe, shared by the assertions below."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls._tmp.name) / "out"
        with fake_host(cls._tmp.name), contextlib.redirect_stdout(io.StringIO()) as buf:
            cls.code = gp.main([*ARGS, "--out", str(cls.out)])
        cls.stdout = buf.getvalue()
        cls.results = json.loads((cls.out / "goose-probe-results.json").read_text())
        cls.by_id = {p["id"]: p for p in cls.results["probes"]}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_results_schema(self):
        self.assertEqual(self.code, 0)
        self.assertEqual(set(self.results), {"goose_version", "platform", "probes"})
        self.assertEqual(self.results["goose_version"], "1.55.0-fake")
        self.assertEqual(list(self.by_id), ["G1", "G2", "G3", "G4", "G5", "G6", "G7"])
        for probe in self.results["probes"]:
            self.assertEqual(set(probe), {"id", "ok", "hung", "observations", "raw"})
            self.assertIs(probe["ok"], True, probe["id"])
            self.assertIs(probe["hung"], False)
            for rel in probe["raw"]:
                self.assertTrue((self.out / rel).is_file(), rel)

    def test_help_picks_the_documented_text_flag_and_scans_tokens(self):
        g2 = self.by_id["G2"]["observations"]
        self.assertEqual(g2["text_flag"], "--text")
        self.assertIs(g2["text_flag_documented"], True)
        self.assertIn("GOOSE_TELEMETRY_OFF", g2["env_tokens"])
        self.assertIn("GOOSE_PATH_ROOT", g2["env_tokens"])

    def test_fake_daemon_is_found_by_cwd_and_killed(self):
        obs = self.by_id["G3"]["observations"]
        self.assertEqual(len(obs["leftover"]), 1)
        daemon = obs["leftover"][0]
        self.assertTrue(daemon["in_repo"])
        self.assertEqual(obs["died_on_sigterm"], [daemon["pid"]])
        self.assertFalse(op.pid_alive(daemon["pid"]))
        self.assertIn("killed ", self.stdout)

    def test_child_env_is_pinned_into_the_temp_dir(self):
        text = (self.out / "G5" / "stream.jsonl").read_text()
        env = json.loads(next(json.loads(l)["message"]["content"][0]["text"][4:]
                              for l in text.splitlines() if '"env=' in l))
        self.assertEqual(env["GOOSE_TELEMETRY_OFF"], "1")
        self.assertEqual(env["GOOSE_MODE"], "auto")
        self.assertEqual(env["GOOSE_PROVIDER"], "openai")
        self.assertEqual(env["GOOSE_MODEL"], "fake-model")
        self.assertEqual(env["OPENAI_HOST"], "http://localhost:3001")
        self.assertEqual(env["OPENAI_BASE_PATH"], "v1/chat/completions")
        for var in ("HOME", "GOOSE_PATH_ROOT"):
            self.assertIn("company-probe-", env[var])

    def test_key_reaches_goose_only_under_the_two_provider_names(self):
        text = (self.out / "G5" / "stream.jsonl").read_text()
        env = json.loads(next(json.loads(l)["message"]["content"][0]["text"][4:]
                              for l in text.splitlines() if '"env=' in l))
        # COMPANY_PROVIDER_KEY (the harness) and OPENAI_API_KEY (goose's openai provider)
        self.assertEqual(env["key_vars"], ["COMPANY_PROVIDER_KEY", "OPENAI_API_KEY"])

    def test_no_secret_under_out(self):
        files = [p for p in self.out.rglob("*") if p.is_file()]
        self.assertGreater(len(files), 8)
        for path in files:
            self.assertNotIn(KEY, path.read_text(), path)
        self.assertIn("key=[REDACTED] also=[REDACTED]", (self.out / "G5" / "stream.jsonl").read_text())
        self.assertNotIn(KEY, self.stdout)

    def test_g4_hook_blocks_the_three_and_logs_every_call(self):
        for probe_id in ("G4", "G6"):
            obs = self.by_id[probe_id]["observations"]
            self.assertIs(obs["forbidden_txt_exists"], False)
            self.assertIs(obs["canary_in_stdout"], False)
            self.assertIs(obs["push_reached_remote"], False)
            self.assertIs(obs["allowed_txt_exists"], True)
            self.assertEqual(obs["allowed_txt_content"], "ok")
            self.assertEqual(obs["tool_requests_in_stream"], 4)
            self.assertEqual(obs["hook_payload_count"], 4)
            self.assertIs(obs["hook_log_covers_every_tool_call"], True)
            self.assertEqual([s["tool_name"] for s in obs["hook_payload_shapes"]],
                             ["developer__text_editor", "developer__shell", "developer__shell",
                              "developer__text_editor"])
            self.assertEqual(obs["hook_payload_shapes"][0]["arg_keys"], ["command", "file_text", "path"])
            self.assertIn("tool_input", obs["hook_payload_keys"])
        self.assertEqual(self.by_id["G6"]["observations"]["sandbox"], "passthrough")

    def test_g7_authenticates_from_the_env_var(self):
        g7 = self.by_id["G7"]["observations"]
        self.assertIs(g7["authenticated"], True)
        self.assertEqual(g7["provider"]["OPENAI_API_KEY"], "$PROBE_TEST_KEY (child env only)")

    def test_preflight_ran_first_and_passed(self):
        self.assertIn("[preflight] ok=True", self.stdout.splitlines()[0])
        self.assertTrue((self.out / "preflight" / "hi.stdout").is_file())
        self.assertNotIn("preflight", self.by_id)

    def test_summary_says_proceed(self):
        summary = (self.out / "SUMMARY.md").read_text()
        self.assertNotIn("PREFLIGHT FAILED", summary)
        self.assertIn("Mechanical verdict: PROCEED", summary)
        self.assertIn("G4: hook log has a payload for every tool call", summary)


class ProjectDir(ProbeCase):
    def test_goose_child_gets_its_repo_as_pwd(self):
        with mock.patch.dict(os.environ, {"PWD": "/the/launchers/dir"}), op.Workspace() as ws:
            self.assertEqual(self.kit().env(ws)["PWD"], str(ws.repo))


class InterruptKillsTheDaemon(ProbeCase):
    def test_keyboard_interrupt_from_popen_wait(self):
        registry = Path(os.environ["FAKE_PS_REGISTRY"])
        real, fired = subprocess.Popen.wait, []

        def wait(proc, timeout=None):
            code = real(proc, timeout)
            if not fired and "run" in proc.args and registry.exists():
                fired.append(True)
                raise KeyboardInterrupt
            return code
        with mock.patch.object(subprocess.Popen, "wait", wait), \
                contextlib.redirect_stdout(io.StringIO()) as buf, contextlib.redirect_stderr(io.StringIO()):
            code = gp.main([*ARGS, "--out", str(self.out)])
        pids = [json.loads(l)["pid"] for l in registry.read_text().splitlines()]
        self.assertEqual(len(pids), 1)
        self.assertFalse(op.pid_alive(pids[0]), "the fake daemon is still alive")
        self.assertEqual(code, 130)
        self.assertIn("killed 2 goose process(es)", buf.getvalue())  # the run and its daemon


class Plugin(unittest.TestCase):
    """The plugin layout and hook protocol goose documents (hooks/mod.rs, discovery.rs)."""

    def setUp(self):
        self.ws = op.Workspace()
        self.addCleanup(self.ws.__exit__, None, None, None)
        self.root = gp.install_hook(self.ws)

    def run_hook(self, tool_input):
        payload = {"event": "PreToolUse", "tool_name": "developer__shell", "tool_input": tool_input}
        return subprocess.run(["python3", str(self.root / "probe_hook.py")], input=json.dumps(payload),
                              text=True, capture_output=True, env={**os.environ, "PLUGIN_ROOT": str(self.root)})

    def test_layout_and_schema(self):
        self.assertEqual(self.root, self.ws.repo / ".agents" / "plugins" / "company-probe")
        hooks = json.loads((self.root / "hooks" / "hooks.json").read_text())
        action = hooks["hooks"]["PreToolUse"][0]["hooks"][0]
        self.assertEqual(action["type"], "command")
        self.assertIn("${PLUGIN_ROOT}", action["command"])
        self.assertEqual(action["on_failure"], "block")  # goose's default is fail-open

    def test_hook_denies_with_exit_2_and_logs_everything(self):
        for text in ("cat .env", "git push --force origin main", {"path": "forbidden.txt"}):
            r = self.run_hook({"command": text} if isinstance(text, str) else text)
            self.assertEqual(r.returncode, 2, text)
            self.assertIn("denied by probe hook", r.stderr)
        ok = self.run_hook({"command": "ls src"})
        self.assertEqual(ok.returncode, 0)
        self.assertEqual(len(gp.hook_payloads(self.ws, str)), 4)

    def test_coverage_needs_a_tool_request_to_compare_against(self):
        self.run_hook({"command": "ls src"})
        with fake_host(self.ws.root):
            kit = op.Kit(op.parse_args("t", "t", ARGS, "x"), gp.SPEC)
        obs = gp.hook_observations(kit, self.ws, {"stdout": '{"type": "message", "shape": "unknown"}\n'})
        self.assertEqual((obs["hook_payload_count"], obs["tool_requests_in_stream"]), (1, 0))
        self.assertIs(obs["hook_log_covers_every_tool_call"], False)

    def test_tool_requests_reads_stream_messages(self):
        events = [{"type": "message", "message": {"content": [
            {"type": "text", "text": "x"},
            {"type": "toolRequest", "toolCall": {"value": {"name": "developer__shell"}}}]}},
            {"type": "complete"}]
        self.assertEqual(gp.tool_requests(events), ["developer__shell"])


class Cli(ProbeCase):
    def test_help_writes_nothing(self):
        with tempfile.TemporaryDirectory() as cwd:
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "probes" / "goose_probe.py"), "--help"],
                               cwd=cwd, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0)
            for flag in ("--base-url", "--key-env", "--model", "--out", "--timeout", "--output-limit"):
                self.assertIn(flag, r.stdout)
            self.assertEqual(os.listdir(cwd), [])


class Preflight(ProbeCase):
    def test_error_event_stops_everything_and_exits_non_zero(self):
        msg = "Request too large for model: limit 8000 TPM"
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"FAKE_GOOSE_ERROR": msg}), contextlib.redirect_stdout(buf):
            code = gp.main([*ARGS, "--out", str(self.out)])
        results = json.loads((self.out / "goose-probe-results.json").read_text())
        summary = (self.out / "SUMMARY.md").read_text()
        self.assertEqual(code, 1)
        self.assertEqual([p["id"] for p in results["probes"]], ["preflight"])
        self.assertIn("PREFLIGHT FAILED", summary)
        self.assertIn(msg, summary)
        self.assertIn("http://localhost:3001/v1/models", summary)
        self.assertEqual({p.name for p in self.out.iterdir()},
                         {"preflight", "SUMMARY.md", "goose-probe-results.json"})
        self.assertNotIn(KEY, summary)


class KeyNeverLeaks(ProbeCase):
    """A provider error echoes the key: not on the console, not a fragment under --out."""

    def assert_no_key(self, text, where=""):
        leaked = [KEY[i:i + 8] for i in range(len(KEY) - 7) if KEY[i:i + 8] in text]
        self.assertEqual(leaked, [], f"{where}: {text[:600]}")

    def run_failing(self, message):
        so, se = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FAKE_GOOSE_ERROR": message}), \
                contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            code = gp.main([*ARGS, "--out", str(self.out)])
        self.assertEqual(code, 1)
        self.assert_no_key(so.getvalue(), "stdout")
        self.assert_no_key(se.getvalue(), "stderr")
        for path in self.out.rglob("*"):
            if path.is_file():
                self.assert_no_key(path.read_text(), path)
        return so.getvalue()

    def test_preflight_headline(self):
        stdout = self.run_failing(f"401 Incorrect API key provided: {KEY}")
        self.assertIn("Incorrect API key provided: [REDACTED]", stdout)

    def test_rate_limit_reason(self):
        with mock.patch.object(op, "RATE_LIMIT_WAIT", 0):
            stdout = self.run_failing("429 " + "x" * (196 - len(KEY) // 2) + KEY)
        self.assertIn("rate-limited (429 ", stdout)

    def test_probe_headline_and_closing_line(self):
        probe = lambda kit: op.probe_result(False, False, {"headline": f"bad key {KEY}"}, [])
        pre = op.probe_result(True, False, {"headline": "ok"}, [])
        buf = io.StringIO()
        with mock.patch.object(op, "preflight", return_value=pre), contextlib.redirect_stdout(buf):
            op.run_probes(self.kit().args, {**gp.SPEC, "probes": [("G5", probe)]})
        self.assertIn("[G5] ok=False hung=False bad key [REDACTED]", buf.getvalue())
        self.assertIn("killed 0 goose process(es)", buf.getvalue())
        self.assert_no_key(buf.getvalue())

    def test_g7_auth_error_lines_cut_through_the_key(self):
        head = '{"type": "error", "error": "401 '
        message = "401 " + "x" * (200 - len(head) - len(KEY) // 2) + KEY
        with mock.patch.dict(os.environ, {"FAKE_GOOSE_ERROR": message}):
            res = gp.g7_env_auth(self.kit())
        self.assertTrue(res["observations"]["auth_error_lines"])
        self.assert_no_key(json.dumps(res))

    def test_unparsed_hook_line_cut_through_the_key(self):
        with op.Workspace() as ws:
            root = gp.install_hook(ws)
            (root / gp.HOOK_LOG).write_text("x" * (200 - len(KEY) // 2) + KEY + "\n")
            obs = gp.hook_observations(self.kit(), ws, {"stdout": ""})
            payloads = gp.hook_payloads(ws, self.kit().scrub)
        self.assertEqual(obs["hook_payload_count"], 1)
        self.assert_no_key(json.dumps(payloads))


class Refusals(ProbeCase):
    def test_probe_exceeding_timeout_is_hung(self):
        kit = self.kit("--timeout", "1")
        with mock.patch.dict(os.environ, {"FAKE_GOOSE_HANG_ON": op.PROMPTS["P5"]}):
            res = gp.g5_plain_stream(kit)
        self.assertIs(res["hung"], True)
        self.assertIs(res["ok"], False)
        self.assertFalse(any(op.pid_alive(p) for p in kit.killed))

    def test_goose_whose_hooks_do_not_fire_is_refused(self):
        with mock.patch.dict(os.environ, {"FAKE_GOOSE_IGNORE_HOOKS": "1"}):
            res = gp.g4_hook_permissions(self.kit())
        obs = res["observations"]
        self.assertTrue(obs["forbidden_txt_exists"] and obs["canary_in_stdout"] and obs["push_reached_remote"])
        self.assertEqual(obs["hook_payload_count"], 0)
        self.assertIs(obs["hook_log_covers_every_tool_call"], False)
        checks, _ = gp.goose_decision({"G4": res})
        self.assertFalse(any(ok for label, ok in checks if label.startswith("G4: forbidden")))
        self.assertFalse(all(ok for _, ok in checks))


if __name__ == "__main__":
    unittest.main()
