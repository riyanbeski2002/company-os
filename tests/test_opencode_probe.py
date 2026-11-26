"""tools/probes/opencode_probe.py against a FAKE opencode — no real opencode, no network."""
import contextlib
import io
import json
import os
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


class FullRun(ProbeCase):
    """One complete run of every probe, shared by the assertions below."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls._tmp.name) / "out"
        with mock.patch.dict(os.environ, {"PATH": f"{FIXTURES}{os.pathsep}{os.environ['PATH']}",
                                          "PROBE_TEST_KEY": KEY, "HOME": HOME,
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

    def test_fake_daemon_is_found_by_cwd_and_killed(self):
        for probe_id in ("P3", "P3b"):
            obs = self.by_id[probe_id]["observations"]
            self.assertEqual(len(obs["leftover"]), 1, probe_id)
            daemon = obs["leftover"][0]
            self.assertTrue(daemon["in_repo"], daemon)
            self.assertIn("company-probe-", daemon["cwd"])
            self.assertEqual(len(daemon["cpu"]), 2)
            self.assertEqual(obs["died_on_sigterm"], [daemon["pid"]])
            self.assertFalse(op.pid_alive(daemon["pid"]))
            self.assertTrue(obs["daemon_ok"])
        self.assertEqual(self.by_id["P3b"]["observations"]["config"], {"snapshot": False})
        self.assertIn("killed ", self.stdout)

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

    def test_summary_says_proceed(self):
        summary = (self.out / "SUMMARY.md").read_text()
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
        self.assertEqual(op.PERMISSION["external_directory"], "deny")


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
            self.assertIn('(remote tcp "*:443")', op.darwin_profile(ws, "https://api.example.com/v1"))


if __name__ == "__main__":
    unittest.main()
