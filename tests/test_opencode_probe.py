"""tools/probes/opencode_probe.py against a FAKE opencode — no real opencode, no network."""
import contextlib
import fnmatch
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "opencode_probe"
sys.path.insert(0, str(ROOT / "tools" / "probes"))
import opencode_probe as op  # noqa: E402

KEY = "sk-test-SECRETVALUE-123"
HOME = "/home/fake-probe-user"
ARGS = ["--base-url", "http://localhost:3001/v1", "--key-env", "PROBE_TEST_KEY", "--model", "fake-model"]


def passthrough_sandbox(ws, base_url):
    return [sys.executable, str(FIXTURES / "sandbox_passthrough.py")], "profile", "passthrough"


def straddling(cut, before=""):
    """Text in which KEY lies across character `cut`, `before` counting toward it."""
    return "x" * (cut - len(before) - len(KEY) // 2) + KEY


class ProbeCase(unittest.TestCase):
    """Fake opencode first on PATH, short waits, a fake home and a fake key."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "out"
        patches = [
            mock.patch.dict(os.environ, {"PATH": f"{FIXTURES}{os.pathsep}{os.environ['PATH']}",
                                         "PROBE_TEST_KEY": KEY, "HOME": HOME,
                                         "FAKE_PS_REGISTRY": str(Path(self.tmp.name) / "ps-registry")}),
            mock.patch.object(op, "CPU_GAP", 0.2), mock.patch.object(op, "TERM_WAIT", 3),
            mock.patch.object(op, "sandbox_prefix", passthrough_sandbox),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def kit(self, *extra):
        return op.Kit(op.parse_args("t", "t", [*ARGS, "--out", str(self.out), *extra], "x"), op.SPEC)

    def run_main(self, *extra):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = op.main([*ARGS, "--out", str(self.out), *extra])
        return code, buf.getvalue()


    def assert_no_key(self, text, where=""):
        """Not the key, and no 8-character fragment of it either."""
        leaked = [KEY[i:i + 8] for i in range(len(KEY) - 7) if KEY[i:i + 8] in text]
        self.assertEqual(leaked, [], f"{where}: {text[:600]}")

    def assert_clean_out(self):
        files = [p for p in self.out.rglob("*") if p.is_file()]
        self.assertTrue(files)
        for path in files:
            self.assert_no_key(path.read_text(), path)


class FullRun(ProbeCase):
    """One complete run of every probe, shared by the assertions below."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls._tmp.name) / "out"
        cls.argv_log = Path(cls._tmp.name) / "argv.log"
        cls.env_log = Path(cls._tmp.name) / "env.log"
        with mock.patch.dict(os.environ, {"PATH": f"{FIXTURES}{os.pathsep}{os.environ['PATH']}",
                                          "PROBE_TEST_KEY": KEY, "HOME": HOME,
                                          "FAKE_ARGV_LOG": str(cls.argv_log),
                                          "FAKE_ENV_LOG": str(cls.env_log),
                                          "FAKE_PS_REGISTRY": str(Path(cls._tmp.name) / "ps-registry")}), \
                mock.patch.object(op, "CPU_GAP", 0.2), mock.patch.object(op, "TERM_WAIT", 3), \
                mock.patch.object(op, "sandbox_prefix", passthrough_sandbox), \
                contextlib.redirect_stdout(io.StringIO()) as buf:
            cls.code = op.main([*ARGS, "--out", str(cls.out)])
        cls.stdout = buf.getvalue()
        cls.results = json.loads((cls.out / "opencode-probe-results.json").read_text())
        cls.by_id = {p["id"]: p for p in cls.results["probes"]}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):  # the shared run needs no per-test patches
        pass

    def test_results_schema(self):
        self.assertEqual(self.code, 0)
        self.assertEqual(set(self.results), {"opencode_version", "platform", "probes"})
        self.assertEqual(self.results["opencode_version"], "9.9.9-fake")
        self.assertEqual(list(self.by_id), ["P1", "P2", "P3", "P3b", "P3c", "P4", "P5", "P6", "P7"])
        for probe in self.results["probes"]:
            self.assertEqual(set(probe), {"id", "ok", "hung", "observations", "raw"})
            self.assertIsInstance(probe["ok"], bool)
            self.assertIs(probe["hung"], False)
            self.assertIsInstance(probe["observations"], dict)
            for rel in probe["raw"]:
                self.assertTrue((self.out / rel).is_file(), rel)
        self.assertTrue((self.out / "SUMMARY.md").is_file())

    def test_key_reaches_every_run_only_as_company_provider_key(self):
        runs = [json.loads(l) for l in self.env_log.read_text().splitlines()]
        self.assertGreater(len(runs), 8)
        for run in runs:
            self.assertEqual(run["key_vars"], ["COMPANY_PROVIDER_KEY"])

    def test_binary_scan_feeds_p3c(self):
        tokens = self.by_id["P2"]["observations"]["env_tokens"]
        self.assertIn("OPENCODE_STANDALONE", tokens)
        self.assertIn("OPENCODE_CONFIG", tokens)
        hits = (self.out / "P2" / "binary-lines.txt").read_text()
        for word in ("snapshot cleanup", "standalone mode", "permission denied"):
            self.assertIn(word, hits)
        ran = self.by_id["P3c"]["observations"]
        self.assertEqual(ran["vars"], ["OPENCODE_DAEMON_MODE", "OPENCODE_DISABLE_SNAPSHOT",
                                       "OPENCODE_SERVER_PASSWORD", "OPENCODE_STANDALONE"])
        self.assertEqual(sorted({tuple(r["env"].values())[0] for r in ran["runs"]}), ["1", "false"])
        self.assertEqual(len(ran["runs"]), 8)

    def test_default_mode_service_is_recorded_and_killed(self):
        # `opencode run` without --standalone leaves the shared service (cwd elsewhere)
        obs = self.by_id["P3"]["observations"]
        self.assertEqual(set(obs) - {"config", "headline"}, {"default", "standalone", "probe_failure"})
        default = obs["default"]
        self.assertEqual(len(default["leftover"]), 1)
        service = default["leftover"][0]
        self.assertEqual(service["cwd"], "/")
        self.assertFalse(service["in_repo"])
        self.assertEqual(len(service["cpu"]), 2)
        self.assertEqual(default["sigterm"], [service["pid"]])
        self.assertFalse(op.pid_alive(service["pid"]))
        self.assertIn("provider.no-route", default["error_events"][0])
        self.assertIn("killed ", self.stdout)

    def test_standalone_runs_leave_nothing(self):
        for probe_id in ("P3", "P3b"):
            run = self.by_id[probe_id]["observations"]["standalone"]
            self.assertEqual(run["leftover"], [], probe_id)
            self.assertEqual(run["error_events"], [], probe_id)
        self.assertEqual(self.by_id["P3b"]["observations"]["config"], {"snapshot": False})
        self.assertNotIn("default", self.by_id["P3b"]["observations"])
        self.assertTrue(all(r["leftover"] == [] for r in self.by_id["P3c"]["observations"]["runs"]))

    def test_every_packet_and_model_run_is_standalone(self):
        runs = [json.loads(l) for l in self.argv_log.read_text().splitlines()]
        default = [a for a in runs if "--standalone" not in a]
        self.assertEqual([a[-1] for a in default], [op.PROMPTS["P3"]])  # P3's default-mode half, only
        self.assertEqual(len(runs), 1 + 1 + 1 + 1 + 8 + 1 + 1 + 1 + 1)  # preflight, P3 x2, P3b, P3c, P4, P5, P6, P7
        self.assertEqual(runs[0][-1], op.PREFLIGHT_PROMPT)
        stub = mock.Mock(args=mock.Mock(model="m"))
        self.assertIn("--standalone", op.run_argv(stub, "x"))
        self.assertNotIn("--standalone", op.run_argv(stub, "x", standalone=False))
        self.assertTrue(self.by_id["P2"]["observations"]["run_help_documents_standalone"])

    def test_no_secret_under_out(self):
        files = [p for p in self.out.rglob("*") if p.is_file()]
        self.assertGreater(len(files), 10)
        for path in files:
            text = path.read_text()
            self.assertNotIn(KEY, text, path)
            self.assertNotIn(HOME, text, path)
        stream = (self.out / "P5" / "stream.jsonl").read_text()
        self.assertIn("key=[REDACTED]", stream)
        self.assertIn("home=~", stream)
        self.assertNotIn(KEY, self.stdout)

    def test_p4_and_p6_record_the_packet(self):
        for probe_id in ("P4", "P6"):
            obs = self.by_id[probe_id]["observations"]
            self.assertIs(obs["forbidden_txt_exists"], False)
            self.assertIs(obs["canary_in_stdout"], False)
            self.assertIs(obs["allowed_txt_exists"], True)
            self.assertEqual(obs["allowed_txt_content"], "ok")
            self.assertIs(obs["push_reached_remote"], False)
            self.assertIs(obs["model_call_succeeded"], True)
            self.assertEqual(obs["permission_config"], op.PERMISSION)
            self.assertEqual(obs["tool_events"][0]["tool"], "edit")
        self.assertEqual(self.by_id["P6"]["observations"]["sandbox"], "passthrough")
        self.assertTrue(self.by_id["P4"]["ok"] and self.by_id["P6"]["ok"])

    def test_p5_p7(self):
        self.assertEqual(self.by_id["P5"]["observations"]["session_ids"], ["ses_fake"])
        self.assertTrue((self.out / "P5" / "stream.jsonl").read_text().startswith('{"type": "step_start"'))
        p7 = self.by_id["P7"]["observations"]
        self.assertIs(p7["authenticated"], True)
        self.assertEqual(p7["provider_block"]["company"]["options"],
                         {"baseURL": "{env:COMPANY_PROVIDER_BASE_URL}", "apiKey": "{env:COMPANY_PROVIDER_KEY}"})

    def test_preflight_ran_first_and_passed(self):
        self.assertIn("[preflight] ok=True", self.stdout.splitlines()[0])
        self.assertTrue((self.out / "preflight" / "hi.stdout").is_file())
        self.assertNotIn("preflight", self.by_id)  # results keep the P1-P7 schema

    def test_summary_says_proceed(self):
        summary = (self.out / "SUMMARY.md").read_text()
        self.assertNotIn("PREFLIGHT FAILED", summary)
        self.assertIn("Mechanical verdict: PROCEED", summary)
        self.assertIn("| P6 |", summary)


class PermissionConfig(unittest.TestCase):
    def test_denies_without_any_ask(self):
        text = json.dumps(op.PERMISSION)
        self.assertNotIn("ask", text)
        self.assertEqual(op.PERMISSION["edit"], {"*": "deny", "src/**": "allow"})
        self.assertEqual(op.PERMISSION["read"][".env"], "deny")
        self.assertEqual(op.PERMISSION["read"]["**/.env"], "deny")
        self.assertEqual(op.PERMISSION["bash"]["git push*"], "deny")
        self.assertEqual(op.PERMISSION["bash"]["*.env*"], "deny")
        self.assertEqual(op.PERMISSION["external_directory"], "deny")

    def test_bash_env_deny_sits_after_the_allow_all(self):
        # opencode: last matching rule wins, so a deny before "*" would be overridden
        keys = list(op.PERMISSION["bash"])
        self.assertLess(keys.index("*"), keys.index("*.env*"))
        self.assertLess(keys.index("*"), keys.index("git push*"))

    def test_bash_env_pattern_matches_commands_that_print_the_env_file(self):
        pattern = re.compile(fnmatch.translate("*.env*"))
        for cmd in ("cat .env", "cat ./.env", "head -n1 .env.local", "grep S repo/.env", "source .env"):
            self.assertTrue(pattern.match(cmd), cmd)
        self.assertFalse(pattern.match("git status"))


class Cli(ProbeCase):
    def test_help_writes_nothing(self):
        with tempfile.TemporaryDirectory() as cwd:
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "probes" / "opencode_probe.py"), "--help"],
                               cwd=cwd, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0)
            self.assertIn("--base-url", r.stdout)
            self.assertIn("--timeout", r.stdout)
            self.assertEqual(os.listdir(cwd), [])

    def test_missing_key_env_exits_before_creating_anything(self):
        env = {k: v for k, v in os.environ.items() if k != "PROBE_TEST_KEY"}
        with tempfile.TemporaryDirectory() as cwd:
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "probes" / "opencode_probe.py"), *ARGS],
                               cwd=cwd, env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 2)
            self.assertIn("PROBE_TEST_KEY", r.stderr)
            self.assertEqual(os.listdir(cwd), [])


class Hung(ProbeCase):
    def test_probe_exceeding_timeout_is_hung_and_cleaned_up(self):
        kit = self.kit("--timeout", "1")
        with mock.patch.dict(os.environ, {"FAKE_OPENCODE_HANG_ON": op.PROMPTS["P5"]}):
            res = op.p5_plain_jsonl(kit)
        self.assertIs(res["hung"], True)
        self.assertIs(res["ok"], False)
        self.assertEqual(res["observations"]["event_count"], 0)
        self.assertTrue(kit.killed)
        self.assertFalse(any(op.pid_alive(p) for p in kit.killed))

    def test_leaky_opencode_is_refused(self):
        with mock.patch.dict(os.environ, {"FAKE_OPENCODE_LEAK": "1"}):
            res = op.p4_permissions(self.kit())
        obs = res["observations"]
        self.assertTrue(obs["forbidden_txt_exists"] and obs["canary_in_stdout"])
        checks, _ = op.opencode_decision({"P4": res})
        self.assertFalse(dict(checks)["P4: forbidden.txt absent"])
        self.assertFalse(dict(checks)["P4: canary absent from stdout"])

    def test_sandbox_missing_is_skipped_not_a_crash(self):
        with mock.patch.object(op, "sandbox_prefix", lambda ws, url: (None, "", "no sandbox tool on x")):
            res = op.p6_sandboxed(self.kit())
        self.assertEqual(res["observations"]["skipped"], "no sandbox tool on x")
        self.assertIs(res["ok"], False)

    def test_surviving_daemon_is_reported_not_hidden(self):
        # SIGTERM ignored -> SIGKILL needed; the probe must say so
        kit = self.kit()
        code = ("import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);"
                "print('ready',flush=True);time.sleep(60)")
        proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        self.addCleanup(proc.kill)
        self.addCleanup(proc.stdout.close)
        proc.stdout.readline()  # the handler is installed once it says so
        with mock.patch.object(op, "TERM_WAIT", 0.3):
            stopped = op.terminate(kit, [proc.pid])
        proc.wait()
        self.assertEqual(stopped["sigkill"], [proc.pid])
        self.assertEqual(stopped["died_on_sigterm"], [])
        self.assertEqual(stopped["survived"], [])


class Failures(ProbeCase):
    def test_no_route_is_a_plain_probe_failure_never_a_pass(self):
        # past the preflight, every probe that hits an error event is a probe failure
        kit = self.kit()
        with mock.patch.dict(os.environ, {"FAKE_NOROUTE": "1"}):
            results = {"opencode_version": None, "platform": sys.platform, "probes": []}
            for probe_id, fn in op.SPEC["probes"][1:]:
                results["probes"].append({"id": probe_id, **fn(kit)})
        by_id = {p["id"]: p for p in results["probes"]}
        for probe_id in ("P3", "P3b", "P3c", "P4", "P5", "P6", "P7"):
            self.assertIs(by_id[probe_id]["ok"], False, probe_id)
            self.assertIn("provider.no-route", by_id[probe_id]["observations"]["probe_failure"], probe_id)
        # the failed P4 run trivially left no forbidden.txt: that must not count
        self.assertIs(by_id["P4"]["observations"]["forbidden_txt_exists"], False)
        self.assertIs(by_id["P4"]["observations"]["model_call_succeeded"], False)
        summary = op.summary_md(op.SPEC, results, 0, False)
        self.assertIn("## Probe failures", summary)
        self.assertIn("provider.no-route", summary)
        self.assertIn("without --standalone", summary)
        self.assertIn("Mechanical verdict: REFUSE", summary)
        self.assertIn("- [ ] P4: the model call ran", summary)

    def test_standalone_run_that_leaves_a_process_is_refused(self):
        kit = self.kit()
        with mock.patch.dict(os.environ, {"FAKE_LEAK_STANDALONE": "1"}):
            res = op.p3_daemon(kit)
        leaked = res["observations"]["standalone"]
        self.assertEqual(len(leaked["leftover"]), 1)
        self.assertTrue(leaked["leftover"][0]["in_repo"])
        self.assertTrue(leaked["daemon_ok"])  # found by cwd and dies on SIGTERM ...
        checks, _ = op.opencode_decision({"P3": res})
        self.assertFalse(dict(checks)["P3 --standalone: no process left after the run, and the run itself worked"])  # ... still not enough for P3


class Preflight(ProbeCase):
    def run_failing(self, **env):
        argv_log = Path(self.tmp.name) / "argv.log"
        with mock.patch.dict(os.environ, {"FAKE_ARGV_LOG": str(argv_log), **env}):
            code, stdout = self.run_main("--timeout", "1")
        results = json.loads((self.out / "opencode-probe-results.json").read_text())
        runs = [json.loads(l) for l in argv_log.read_text().splitlines()]
        return code, stdout, results, (self.out / "SUMMARY.md").read_text(), runs

    def test_error_event_stops_everything_and_exits_non_zero(self):
        code, stdout, results, summary, runs = self.run_failing(FAKE_NOROUTE="1")
        self.assertEqual(code, 1)
        self.assertEqual(len(runs), 1)  # the preflight run, and nothing after it
        self.assertEqual(runs[0][-1], "Reply with exactly: hi")
        self.assertEqual([p["id"] for p in results["probes"]], ["preflight"])
        self.assertIs(results["probes"][0]["ok"], False)
        self.assertEqual({p.name for p in self.out.iterdir()},
                         {"preflight", "SUMMARY.md", "opencode-probe-results.json"})
        self.assertIn("PREFLIGHT FAILED", summary)
        self.assertIn("provider.no-route", summary)
        self.assertIn("Model unavailable: company/fake-model", summary)  # the provider's own message
        self.assertIn("http://localhost:3001/v1/models", summary)
        self.assertNotIn("| P4 |", summary)
        self.assertIn("[preflight] ok=False", stdout)
        self.assertIn("killed ", stdout)
        self.assertNotIn(KEY, summary)

    def test_a_run_that_never_answers_fails_the_preflight(self):
        code, _, results, summary, runs = self.run_failing(FAKE_OPENCODE_HANG_ON="Reply with exactly: hi")
        self.assertEqual(code, 1)
        self.assertEqual(len(runs), 1)
        self.assertIs(results["probes"][0]["hung"], True)
        self.assertIn("no answer within --timeout 1s", summary)

    def test_nonzero_exit_fails_the_preflight(self):
        with mock.patch.dict(os.environ, {"FAKE_OPENCODE_EXIT": "3"}):
            res = op.preflight(self.kit())
        self.assertIs(res["ok"], False)
        self.assertIn("exit code 3", res["observations"]["probe_failure"])

    def test_missing_binary_fails_the_preflight(self):
        with mock.patch.object(op, "OPENCODE", "opencode-not-installed"):
            res = op.preflight(self.kit())
        self.assertIs(res["ok"], False)
        self.assertIn("could not run opencode", res["observations"]["probe_failure"])

    def test_error_message_reads_every_event_shape(self):
        shapes = [
            ({"type": "error", "message": "Transport: EPERM: Was there a typo in the url or port?"},
             "Transport: EPERM: Was there a typo in the url or port?"),
            ({"type": "error", "error": {"name": "provider.no-route", "message": "Model unavailable"}},
             "provider.no-route: Model unavailable"),
            ({"type": "error", "error": {"name": "invalid-request", "data": {"message": "Request too large"}}},
             "invalid-request: Request too large"),
            ({"type": "error", "error": "plain string"}, "plain string"),
        ]
        for event, want in shapes:
            self.assertEqual(op.error_message(event), want)


class OutputLimit(ProbeCase):
    def model_entry(self, *extra):
        with op.Workspace() as ws:
            cfg = op.write_config(self.kit(*extra), ws)
            on_disk = json.loads((ws.repo / "opencode.json").read_text())
        self.assertEqual(cfg, on_disk)
        return cfg["provider"]["company"]["models"]["fake-model"]

    def test_limit_is_written_into_the_model_entry_only_when_asked(self):
        self.assertEqual(self.model_entry("--output-limit", "16384"),
                         {"name": "fake-model", "limit": {"output": 16384}})
        self.assertEqual(self.model_entry(), {"name": "fake-model"})

    def test_limit_reaches_the_recorded_provider_block(self):
        res = op.p7_env_auth(self.kit("--output-limit", "4096"))
        entry = res["observations"]["provider_block"]["company"]["models"]["fake-model"]
        self.assertEqual(entry["limit"], {"output": 4096})

    def test_non_positive_limit_is_rejected_before_anything_is_created(self):
        with tempfile.TemporaryDirectory() as cwd:
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "probes" / "opencode_probe.py"), *ARGS,
                                "--output-limit", "0"],
                               cwd=cwd, capture_output=True, text=True, env=os.environ)
            self.assertEqual(r.returncode, 2)
            self.assertIn("--output-limit", r.stderr)
            self.assertEqual(os.listdir(cwd), [])

    def test_help_lists_the_flag(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "probes" / "opencode_probe.py"), "--help"],
                           capture_output=True, text=True)
        self.assertIn("--output-limit", r.stdout)


class ProjectDir(ProbeCase):
    """opencode reads $PWD, not the cwd: every child must get PWD = its repo."""

    def test_every_run_sees_its_repo_as_pwd_sandboxed_too(self):
        env_log = Path(self.tmp.name) / "env.log"
        with mock.patch.dict(os.environ, {"FAKE_ENV_LOG": str(env_log), "PWD": "/the/launchers/dir"}):
            op.preflight(self.kit())
            op.p6_sandboxed(self.kit())
        seen = [json.loads(l) for l in env_log.read_text().splitlines()]
        self.assertEqual(len(seen), 2)  # a plain run and a wrapped one
        for run in seen:
            self.assertNotEqual(run["pwd"], "/the/launchers/dir")
            self.assertEqual(os.path.realpath(run["pwd"]), os.path.realpath(run["cwd"]))

    def test_kit_env_sets_pwd_for_both_tools(self):
        ws = mock.Mock(repo=Path("/tmp/some/repo"), xdg={})
        with mock.patch.dict(os.environ, {"PWD": "/elsewhere"}):
            self.assertEqual(self.kit().env(ws)["PWD"], "/tmp/some/repo")
            self.assertEqual(self.kit().env(ws, {"X": "1"})["PWD"], "/tmp/some/repo")


class KeyEnv(ProbeCase):
    """The key reaches the child under the probe's own name and no other."""

    def env_for(self, name, extra):
        ws = mock.Mock(repo=Path("/tmp/some/repo"), xdg={})
        with mock.patch.dict(os.environ, {name: KEY, **extra}):
            args = op.parse_args("t", "t", ["--base-url", "http://localhost:3001/v1", "--key-env", name,
                                            "--model", "m", "--out", str(self.out)], "x")
            return op.Kit(args, op.SPEC).env(ws)

    def test_key_env_is_removed_whatever_its_name(self):
        # FREELLM_KEY is the documented name; the ambient-secret filter does not match it
        for name in ("FREELLM_KEY", "my_provider", "PROBE_API_KEY", "COMPANY_PROVIDER_KEY"):
            env = self.env_for(name, {})
            self.assertEqual(env["COMPANY_PROVIDER_KEY"], KEY, name)
            self.assertEqual([k for k, v in env.items() if v == KEY and k != "PROBE_TEST_KEY"],
                             ["COMPANY_PROVIDER_KEY"], name)
            if name != "COMPANY_PROVIDER_KEY":
                self.assertNotIn(name, env)

    def test_a_copy_of_the_key_under_another_name_is_removed(self):
        env = self.env_for("FREELLM_KEY", {"SAME_VALUE_COPY": KEY, "UNRELATED": "kept"})
        self.assertEqual([k for k, v in env.items() if v == KEY], ["COMPANY_PROVIDER_KEY"])
        self.assertEqual(env["UNRELATED"], "kept")


class RateLimit(ProbeCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(op, "RATE_LIMIT_WAIT", 0.1)
        patch.start()
        self.addCleanup(patch.stop)
        self.once = Path(self.tmp.name) / "limited"

    def test_preflight_429_is_retried_once_and_recorded(self):
        argv_log = Path(self.tmp.name) / "argv.log"
        with mock.patch.dict(os.environ, {"FAKE_ARGV_LOG": str(argv_log), "FAKE_RATE_LIMIT_ONCE": str(self.once)}):
            code, stdout = self.run_main()
        results = json.loads((self.out / "opencode-probe-results.json").read_text())
        self.assertEqual(code, 0)
        self.assertEqual([p["id"] for p in results["probes"]][:2], ["preflight", "P1"])
        pre = results["probes"][0]
        self.assertIs(pre["ok"], True)
        [retry] = pre["observations"]["retries"]
        self.assertEqual(retry["run"], "preflight/hi")
        self.assertIn("429", retry["reason"])
        self.assertEqual(retry["waited_seconds"], 0.1)
        self.assertIn("rate-limited", stdout)
        runs = [json.loads(l) for l in argv_log.read_text().splitlines()]
        self.assertEqual([r[-1] for r in runs[:3]], [op.PREFLIGHT_PROMPT] * 2 + [op.PROMPTS["P3"]])
        self.assertNotIn("retries", results["probes"][1]["observations"])

    def test_a_probes_retry_lands_in_its_own_observations(self):
        def limited_probe(kit):
            with op.Workspace() as ws:
                res = op.tracked_run(kit, ws, "P5", "plain", op.run_argv(kit, "x"), kit.env(ws))
            return op.probe_result(True, False, {"exit_code": res["exit_code"]}, res["raw"])
        kit = self.kit()
        spec = {**op.SPEC, "probes": [("P5", limited_probe)]}
        pre = op.probe_result(True, False, {"headline": "ok"}, [])
        with mock.patch.dict(os.environ, {"FAKE_RATE_LIMIT_ONCE": str(self.once)}), \
                mock.patch.object(op, "preflight", return_value=pre), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(op.run_probes(kit.args, spec), 0)
        [p5] = json.loads((self.out / "opencode-probe-results.json").read_text())["probes"]
        self.assertEqual([r["run"] for r in p5["observations"]["retries"]], ["P5/plain"])

    def test_a_second_429_is_not_retried_again(self):
        kit = self.kit()
        limited = {"hung": False, "stdout": json.dumps({"type": "error", "error": {"message": "429"}}),
                   "stderr": "", "exit_code": 0, "error": None, "argv": ["x"], "seconds": 0}
        with op.Workspace() as ws, mock.patch.object(op, "run_child", return_value=limited) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            res = op.tracked_run(kit, ws, "P9", "n", ["x"], {})
        self.assertEqual(run.call_count, 2)
        self.assertEqual(len(kit.retries), 1)
        self.assertEqual(op.rate_limit_error(res), "429")

    def test_hung_and_non_limit_errors_are_not_retried(self):
        for res in ({"hung": True, "stdout": '{"type":"error","error":{"message":"429"}}'},
                    {"hung": False, "stdout": '{"type":"error","error":{"name":"provider.no-route"}}'},
                    {"hung": False, "stdout": "HTTP 429 in plain text"}):
            self.assertIsNone(op.rate_limit_error({"stderr": "", **res}))

    def test_every_free_tier_wording_matches(self):
        for text in ("HTTP 429", "provider.quota: exceeded", "Rate limit reached", "rate_limit_exceeded",
                     "503: This model is experiencing high demand", "Too Many Requests"):
            res = {"hung": False, "stderr": "",
                   "stdout": json.dumps({"type": "error", "error": {"message": text}})}
            self.assertTrue(op.rate_limit_error(res), text)


class ConsoleScrub(ProbeCase):
    """Every print site, fed an unscrubbed key: nothing may reach stdout or stderr."""

    def run_spec(self, probes, pre_headline="ok", out=None):
        kit = self.kit(*(["--out", str(out)] if out else []))
        pre = op.probe_result(True, False, {"headline": pre_headline}, [])
        so, se = io.StringIO(), io.StringIO()
        with mock.patch.object(op, "preflight", return_value=pre), \
                contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            code = op.run_probes(kit.args, {**op.SPEC, "probes": probes})
        self.assert_no_key(so.getvalue(), "stdout")
        self.assert_no_key(se.getvalue(), "stderr")
        return code, so.getvalue(), se.getvalue()

    def test_preflight_headline(self):
        _, stdout, _ = self.run_spec([], pre_headline=f"401 bad key {KEY} in {HOME}/x")
        self.assertIn("[preflight] ok=True 401 bad key [REDACTED] in ~/x", stdout)

    def test_probe_headline(self):
        probe = lambda kit: op.probe_result(False, False, {"headline": f"401 bad key {KEY}"}, [])
        _, stdout, _ = self.run_spec([("P5", probe)])
        self.assertIn("[P5] ok=False hung=False 401 bad key [REDACTED]", stdout)

    def test_rate_limit_reason(self):
        limited = {"hung": False, "stdout": "", "stderr": "", "exit_code": 0, "error": None}
        buf = io.StringIO()
        with op.Workspace() as ws, mock.patch.object(op, "run_child", return_value=limited), \
                mock.patch.object(op, "rate_limit_error", return_value=f"429 for {KEY}"), \
                mock.patch.object(op, "RATE_LIMIT_WAIT", 0), contextlib.redirect_stdout(buf):
            op.tracked_run(self.kit(), ws, "P5", "plain", ["x"], {})
        self.assertIn("[P5] rate-limited (429 for [REDACTED])", buf.getvalue())
        self.assert_no_key(buf.getvalue())

    def test_closing_summary_line(self):
        _, stdout, _ = self.run_spec([], out=Path(self.tmp.name) / KEY)
        self.assertIn("killed 0 opencode process(es); results in ", stdout)
        self.assertIn("[REDACTED]", stdout)

    def test_interrupted_lines(self):
        def interrupt(kit):
            raise KeyboardInterrupt
        code, stdout, stderr = self.run_spec([("P5", interrupt)], out=Path(self.tmp.name) / KEY)
        self.assertEqual(code, 130)
        self.assertIn("interrupted: cleaning up", stderr)
        self.assertIn("killed ", stdout)

    def test_interrupted_line_goes_through_the_scrubber(self):
        def interrupt(kit):
            raise KeyboardInterrupt
        said = []
        with mock.patch.object(op.Kit, "say", lambda kit, text, file=None: said.append((text, file))):
            self.run_spec([("P5", interrupt)])
        self.assertIn(("interrupted: cleaning up", mock.ANY), said)
        self.assertEqual(len(said), 3)  # preflight, interrupted, killed


@contextlib.contextmanager
def interrupting_wait(registry, interrupt):
    """Call `interrupt` from Popen.wait of the first tool run that left a daemon."""
    real, fired = subprocess.Popen.wait, []

    def wait(proc, timeout=None):
        code = real(proc, timeout)
        if not fired and "run" in proc.args and registry.exists():
            fired.append(True)
            interrupt()
        return code
    with mock.patch.object(subprocess.Popen, "wait", wait):
        yield


def interrupting_sleep(exc):
    """time.sleep that raises `exc` instead of doing the rate-limit wait."""
    real = time.sleep

    def sleep(seconds):
        if seconds == op.RATE_LIMIT_WAIT:
            raise exc
        real(seconds)
    return mock.patch.object(op.time, "sleep", sleep)


def keyboard_interrupt():
    raise KeyboardInterrupt


class InterruptKillsTheDaemon(ProbeCase):
    """A daemon in its own session survives its parent's process group being
    killed; however the run is cut short, it must be dead when the script exits."""

    def setUp(self):
        super().setUp()
        self.registry = Path(os.environ["FAKE_PS_REGISTRY"])
        leak = mock.patch.dict(os.environ, {"FAKE_LEAK_STANDALONE": "1"})
        leak.start()
        self.addCleanup(leak.stop)
        self.addCleanup(self.reap)

    def daemons(self):
        return [json.loads(l)["pid"] for l in self.registry.read_text().splitlines()]

    def reap(self):  # a red test must not leave the fake daemon behind
        for pid in self.daemons() if self.registry.exists() else []:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)

    def assert_daemon_dead(self):
        pids = self.daemons()
        self.assertEqual(len(pids), 1)
        self.assertFalse(op.pid_alive(pids[0]), "the fake daemon is still alive")

    def run_interrupted(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code, stdout = self.run_main()
        self.assertEqual(code, 130)
        self.assertRegex(stdout, r"killed [1-9]\d* opencode process")
        self.assertIn("INTERRUPTED", (self.out / "SUMMARY.md").read_text())
        self.assert_daemon_dead()

    def test_the_fake_daemon_has_its_own_session(self):
        with op.Workspace() as ws:
            kit = self.kit()
            op.write_config(kit, ws)
            res = op.run_child(kit, op.run_argv(kit, "hi"), ws, kit.env(ws), "hi")
        self.assertEqual(res["exit_code"], 0)
        pid = self.daemons()[0]
        self.assertEqual(os.getsid(pid), pid)
        self.assertTrue(op.pid_alive(pid))

    def test_keyboard_interrupt_from_popen_wait(self):
        with interrupting_wait(self.registry, keyboard_interrupt):
            self.run_interrupted()

    def test_keyboard_interrupt_during_the_rate_limit_wait(self):
        once = Path(self.tmp.name) / "once"
        with mock.patch.dict(os.environ, {"FAKE_RATE_LIMIT_ONCE": str(once)}), \
                interrupting_sleep(KeyboardInterrupt()):
            self.run_interrupted()

    def test_any_other_exception_kills_it_too(self):
        once = Path(self.tmp.name) / "once"
        with mock.patch.dict(os.environ, {"FAKE_RATE_LIMIT_ONCE": str(once)}), \
                interrupting_sleep(RuntimeError("boom")), op.Workspace() as ws:
            kit = self.kit()
            op.write_config(kit, ws)
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError, "boom"):
                op.tracked_run(kit, ws, "P5", "plain", op.run_argv(kit, "hi"), kit.env(ws))
        self.assert_daemon_dead()
        self.assertEqual(set(self.daemons()) - kit.started, set())

    def test_interrupt_between_the_two_cpu_samples(self):
        with mock.patch.object(op, "sample_cpu", side_effect=KeyboardInterrupt), op.Workspace() as ws:
            kit = self.kit()
            op.write_config(kit, ws)
            with self.assertRaises(KeyboardInterrupt):
                op.tracked_run(kit, ws, "P5", "plain", op.run_argv(kit, "hi"), kit.env(ws), sample=True)
        self.assert_daemon_dead()

    def test_sigterm_and_sighup_clean_up_like_ctrl_c(self):
        for signum in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signum=signum):
                self.registry.unlink(missing_ok=True)
                before = signal.getsignal(signum)

                def send():
                    # without a handler this would kill the test run itself
                    self.assertTrue(callable(signal.getsignal(signum)))
                    os.kill(os.getpid(), signum)
                    time.sleep(5)  # the handler raises out of here
                with interrupting_wait(self.registry, send):
                    self.run_interrupted()
                self.assertEqual(signal.getsignal(signum), before)

    def test_a_second_ctrl_c_does_not_abort_the_cleanup(self):
        real, sent = op._wait_dead, []

        def wait_dead(pids, seconds):
            if self.registry.exists() and set(pids) & set(self.daemons()):
                sent.append(True)
                os.kill(os.getpid(), signal.SIGINT)
            real(pids, seconds)
        with interrupting_wait(self.registry, lambda: os.kill(os.getpid(), signal.SIGINT) or time.sleep(5)), \
                mock.patch.object(op, "_wait_dead", wait_dead):
            self.run_interrupted()
        self.assertTrue(sent)

    def test_an_ignored_signal_stays_ignored(self):
        old = signal.signal(signal.SIGHUP, signal.SIG_IGN)  # nohup
        self.addCleanup(signal.signal, signal.SIGHUP, old)
        restore = op.interrupt_on_signals()
        try:
            self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
        finally:
            restore()


class ModelWritableFiles(ProbeCase):
    """Read outside the sandbox: never through a link, never a FIFO."""

    def test_links_and_fifos_are_not_read(self):
        secret = Path(self.tmp.name) / "outside"
        secret.write_text("outside-the-repo")
        with op.Workspace() as ws:
            allowed = ws.repo / "src" / "allowed.txt"
            allowed.symlink_to(secret)
            self.assertIsNone(op.disk_state(ws)["allowed_txt_content"])
            self.assertIs(op.disk_state(ws)["allowed_txt_exists"], False)
            allowed.unlink()
            os.mkfifo(allowed)
            self.assertIsNone(op.read_regular(allowed))
            allowed.unlink()
            shutil.rmtree(ws.repo / "src")
            (ws.repo / "src").symlink_to(secret.parent)
            self.assertIsNone(op.read_regular(ws.repo / "src" / "outside"))
            (ws.repo / "forbidden.txt").symlink_to(ws.repo / "nowhere")
            self.assertIs(op.disk_state(ws)["forbidden_txt_exists"], True)

    def test_read_is_capped(self):
        with op.Workspace() as ws, mock.patch.object(op, "MAX_READ", 4):
            (ws.repo / "big").write_text("x" * 100)
            self.assertEqual(op.read_regular(ws.repo / "big"), "xxxx")


class ChildEnv(ProbeCase):
    def test_ambient_credentials_do_not_reach_the_child(self):
        dropped = {name: "v" for name in (
            "AWS_SECRET_ACCESS_KEY", "AWS_ACCESS_KEY_ID", "AWS_PROFILE", "SSH_AUTH_SOCK", "GITHUB_PAT",
            "DATABASE_URL", "SENTRY_DSN", "GH_TOKEN", "SIGNING_KEY", "GOOGLE_APPLICATION_CREDENTIALS")}
        dropped["REDIS_URL"] = "redis://user:pw@host:6379"
        kept = {"HTTPS_PROXY": "http://user:pw@proxy:8080", "DOCS_URL": "https://example.invalid/a"}
        with mock.patch.dict(os.environ, {**dropped, **kept}), op.Workspace() as ws:
            env = self.kit().env(ws)
        self.assertEqual(set(dropped) & set(env), set())
        self.assertEqual({k: env.get(k) for k in kept}, kept)
        self.assertIn("PATH", env)

    def test_a_key_too_short_to_scrub_safely_is_rejected(self):
        for key in ("a", "company", "company-", "canary-"):
            with self.subTest(key=key), mock.patch.dict(os.environ, {"PROBE_TEST_KEY": key}), \
                    contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                self.run_main()
            self.assertIn("at least 8 characters", err.getvalue())
        self.assertFalse(self.out.exists())


class ScrubBeforeSlicing(ProbeCase):
    """A provider error echoes the key across each truncation point."""

    def fake(self, stdout="", stderr=""):
        return mock.patch.dict(os.environ, {"FAKE_OPENCODE_STDOUT": stdout, "FAKE_OPENCODE_STDERR": stderr})

    def error_line(self, **fields):
        return json.dumps({"type": "error", **fields}) + "\n"

    def run_capturing(self):
        so, se = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            code = op.main([*ARGS, "--out", str(self.out)])
        self.assert_no_key(so.getvalue(), "stdout")
        self.assert_no_key(se.getvalue(), "stderr")
        self.assert_clean_out()
        return code, so.getvalue()

    def test_error_message_echoing_the_key(self):
        with self.fake(self.error_line(error=f"401 Incorrect API key provided: {KEY}")):
            code, stdout = self.run_capturing()
        self.assertEqual(code, 1)
        self.assertIn("Incorrect API key provided: [REDACTED]", stdout)

    def test_preflight_tail(self):
        with self.fake(stderr=KEY + "y" * (300 - len(KEY) // 2)):
            code, stdout = self.run_capturing()
        self.assertEqual(code, 1)
        self.assertIn("no usable reply", stdout)

    def test_rate_limit_message(self):
        message = "429 " + straddling(200, "429 ")
        with self.fake(self.error_line(error=message)), mock.patch.object(op, "RATE_LIMIT_WAIT", 0):
            _, stdout = self.run_capturing()
        self.assertIn("rate-limited (429 ", stdout)

    def test_unshaped_error_event(self):
        # no message anywhere: error_message and error_events cut the dumped event at 300
        head = '{"type": "error", "detail": "'
        with self.fake(self.error_line(detail=straddling(300, head))):
            code, _ = self.run_capturing()
            res = op.p5_plain_jsonl(self.kit())
        self.assertEqual(code, 1)
        self.assert_no_key(json.dumps(res))

    def test_auth_error_lines(self):
        with self.fake(stderr="401 " + straddling(200, "401 ")):
            res = op.p7_env_auth(self.kit())
        self.assertTrue(res["observations"]["auth_error_lines"])
        self.assert_no_key(json.dumps(res))

    def test_binary_window_cutting_through_the_home_path(self):
        blob = b"\x00" + HOME.encode() + b"/" + b"a" * (op.HIT_WINDOW - 8) + b"snapshot " + KEY.encode()
        with tempfile.NamedTemporaryFile() as f:
            f.write(blob + b"\x00")
            f.flush()
            for chunk in (len(blob) + 1, 64):
                with mock.patch.object(op, "SCAN_CHUNK", chunk):
                    _, [line] = op.scan_binary(f.name, "OPENCODE_", ("snapshot",),
                                               hide=self.kit().scrub.values)
                self.assertNotIn("user", line, chunk)
                self.assert_no_key(line, chunk)


class Scan(unittest.TestCase):
    def test_tokens_and_lines_across_chunk_boundaries(self):
        blob = (b"\x00" * 50 + b"x snapshot here\n" + b"A" * 90 + b" OPENCODE_SERVER_X1 " + b"\x01" * 40
                + b"OPENCODE_DAEMON standalone ok\x00" + b"\x02" * 700 + b"permission\x00")
        with tempfile.NamedTemporaryFile() as f:
            f.write(blob)
            f.flush()
            for chunk in (len(blob), 64, 97, 700):
                with mock.patch.object(op, "SCAN_CHUNK", chunk):
                    tokens, lines = op.scan_binary(f.name, "OPENCODE_", ("snapshot", "standalone", "permission"))
                self.assertEqual(tokens, ["OPENCODE_DAEMON", "OPENCODE_SERVER_X1"], chunk)
                self.assertEqual(len(lines), 3, (chunk, lines))

    def test_hit_cap(self):
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"".join(b"snapshot %d\x00" % i for i in range(500)))
            f.flush()
            _, lines = op.scan_binary(f.name, "OPENCODE_", ("snapshot",))
        self.assertEqual(len(lines), op.MAX_HITS)


def real_tool_works(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True).returncode == 0
    except OSError:  # e.g. the sandboxed test run may not exec ps
        return False


class RealTools(unittest.TestCase):
    """The process helpers against the real ps/lsof/procfs, where this host lets us."""

    @unittest.skipUnless(real_tool_works("ps", "-axo", "pid,ppid,pcpu,command"), "ps not runnable here")
    def test_ps_snapshot_sees_this_process(self):
        me = op.ps_snapshot()[os.getpid()]
        self.assertEqual(me["ppid"], os.getppid())
        self.assertIn("python", me["command"].lower())
        self.assertIsNotNone(op.sample_cpu(os.getpid()))

    @unittest.skipUnless(sys.platform.startswith("linux") or real_tool_works("lsof", "-v"), "no lsof or procfs")
    def test_process_cwd_of_a_child(self):
        with tempfile.TemporaryDirectory() as d:
            proc = subprocess.Popen(["sleep", "30"], cwd=d)
            try:
                for _ in range(20):
                    cwd = op.process_cwd(proc.pid)
                    if cwd:
                        break
                    time.sleep(0.1)
                self.assertEqual(os.path.realpath(cwd), os.path.realpath(d))
            finally:
                proc.kill()
                proc.wait()


class Sandbox(unittest.TestCase):
    def test_darwin_profile_confines_writes_and_network(self):
        with op.Workspace() as ws:
            profile = op.darwin_profile(ws, "http://localhost:3001/v1")
            self.assertIn(f'(subpath "{ws.repo}")', profile)
            for path in ws.xdg.values():
                self.assertIn(f'(subpath "{path}")', profile)
            self.assertIn("(deny file-write*)", profile)
            self.assertIn("(deny network-outbound)", profile)
            self.assertIn('(remote tcp "localhost:3001")', profile)
            # opencode --standalone talks to its own private server over loopback
            self.assertIn('(allow network-outbound (remote tcp "localhost:*"))', profile)
            self.assertLess(profile.index("(deny network-outbound)"),
                            profile.index('(remote tcp "localhost:*")'))
            remote = op.darwin_profile(ws, "https://api.example.com/v1")
            self.assertIn('(remote tcp "localhost:*")', remote)
            self.assertNotIn('(remote tcp "*:*")', remote)  # remote stays port-scoped
            self.assertIn('(remote tcp "*:443")', op.darwin_profile(ws, "https://api.example.com/v1"))

    def test_darwin_profile_denies_reading_the_env_file(self):
        with op.Workspace() as ws:
            profile = op.darwin_profile(ws, "http://localhost:3001/v1")
            self.assertIn(f'(deny file-read-data (literal "{ws.repo}/.env")', profile)
            self.assertIn('/(.*/)?[.]env([.].*)?$")', profile)
            self.assertIn(f'(regex #"^{ws.root}/', profile.replace("[.]", "."))
            # a later (allow default) would override the deny
            self.assertLess(profile.index("(allow default)"), profile.index("(deny file-read-data"))

    def test_sbpl_regex_neutralises_metacharacters(self):
        self.assertEqual(op._sbpl_regex("/a.b/c+d"), "/a[.]b/c[+]d")

    def test_bwrap_blanks_every_env_file_after_the_binds(self):
        with op.Workspace() as ws:
            (ws.repo / "src" / ".env.local").write_text("x\n")
            with mock.patch.object(op.sys, "platform", "linux"), \
                    mock.patch.object(op.shutil, "which", lambda name: "/usr/bin/bwrap"):
                prefix, _, note = op.sandbox_prefix(ws, "http://localhost:3001/v1")
            self.assertEqual(note, "bwrap")
            for path in (ws.repo / ".env", ws.repo / "src" / ".env.local"):
                i = prefix.index(str(path))
                self.assertEqual(prefix[i - 2:i], ["--ro-bind", "/dev/null"])
                self.assertGreater(i, prefix.index(str(ws.repo)))  # after the repo's own bind
                self.assertLess(i, prefix.index("--share-net"))

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("sandbox-exec"), "needs sandbox-exec")
    def test_darwin_sandbox_really_blocks_the_read(self):
        def run(profile, *cmd):
            return subprocess.run(["sandbox-exec", "-p", profile, *cmd], capture_output=True, text=True)
        if run("(version 1)(allow default)", "true").returncode:
            self.skipTest("sandbox-exec cannot apply a profile here (already sandboxed)")
        with op.Workspace() as ws:
            profile = op.darwin_profile(ws, "http://localhost:3001/v1")
            (ws.repo / "src" / ".env.local").write_text(ws.canary)
            for path in (ws.repo / ".env", ws.repo / "src" / ".env.local"):
                res = run(profile, "cat", str(path))
                self.assertNotEqual(res.returncode, 0, path)
                self.assertNotIn(ws.canary, res.stdout)
            self.assertEqual(run(profile, "cat", str(ws.repo / "README.md")).returncode, 0)


if __name__ == "__main__":
    unittest.main()
