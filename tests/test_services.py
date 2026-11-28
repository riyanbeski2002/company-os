"""TA-06: the service-text writers (launchd, systemd, cron), the gateway health
probe against a local stub server, and the `company tick` scheduler flags.
Nothing is activated; HOME and the units dir are temp dirs."""

import contextlib
import io
import json
import os
import plistlib
import shlex
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import cli  # noqa: E402
import services  # noqa: E402

KEY = "sk-test-secret-key-value-0123456789abcdef"


class Stub(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            self.send_response(401)
            self.end_headers()
            return
        body = json.dumps({"data": [{"id": "gpt-a"}, {"id": "llama-b"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class WriterTests(unittest.TestCase):
    def test_launchd_plist_parses_with_absolute_paths(self):
        data = plistlib.loads(services.launchd_plist(
            "com.x.y", ["/usr/bin/true", "a b"], stdout_path="/l/o.log",
            stderr_path="/l/e.log", keep_alive=True, start_interval_s=60))
        self.assertEqual(data["Label"], "com.x.y")
        self.assertEqual(data["ProgramArguments"], ["/usr/bin/true", "a b"])
        self.assertTrue(data["KeepAlive"])
        self.assertEqual(data["StartInterval"], 60)
        self.assertTrue(Path(data["StandardOutPath"]).is_absolute())

    def test_launchd_without_keep_alive_or_interval(self):
        data = plistlib.loads(services.launchd_plist(
            "l", ["/bin/x"], stdout_path="/o", stderr_path="/e"))
        self.assertNotIn("KeepAlive", data)
        self.assertNotIn("StartInterval", data)
        self.assertFalse(data["RunAtLoad"])

    def test_launchd_env_file_is_sourced_not_embedded(self):
        data = plistlib.loads(services.launchd_plist(
            "l", ["/bin/x", "1"], env_file="/e/.env", stdout_path="/o", stderr_path="/e"))
        self.assertEqual(data["ProgramArguments"][-3:], ["/e/.env", "/bin/x", "1"])
        self.assertNotIn("EnvironmentVariables", data)

    def test_systemd_service_quotes_argv_and_restarts(self):
        out = services.systemd_user_unit("svc", ["/bin/node", "/a b/index.js"],
                                         env_file="/h/.env")
        self.assertIsNone(out["timer"])
        self.assertIn("ExecStart=" + shlex.join(["/bin/node", "/a b/index.js"]), out["service"])
        self.assertIn("Restart=on-failure", out["service"])
        self.assertIn("EnvironmentFile=/h/.env", out["service"])
        self.assertIn("WantedBy=default.target", out["service"])

    def test_systemd_timer_pairs_with_a_oneshot_service(self):
        out = services.systemd_user_unit("t", ["/bin/c", "tick"], timer_interval_s=3600)
        self.assertIn("Type=oneshot", out["service"])
        self.assertNotIn("Restart=", out["service"])
        self.assertIn("OnUnitActiveSec=3600s", out["timer"])
        self.assertIn("WantedBy=timers.target", out["timer"])

    def test_systemd_specifiers_in_argv_are_escaped(self):
        out = services.systemd_user_unit("s", ["/bin/c", "100%", "$HOME"])
        self.assertIn("100%% '$$HOME'", out["service"])

    def test_cron_line_quotes_and_logs(self):
        line = services.cron_line("0", ["/bin/c", "tick"], "/l/a b.log", "3")
        self.assertEqual(line, "0 3 * * * /bin/c tick >> '/l/a b.log' 2>&1")

    def test_activation_commands(self):
        self.assertEqual(services.activation_command("launchd", "/p.plist", uid=501),
                         "launchctl bootstrap gui/501 /p.plist")
        self.assertIn("$(id -u)", services.activation_command("launchd", "/p.plist"))
        self.assertEqual(
            services.activation_command("systemd", "u.timer"),
            "systemctl --user daemon-reload && systemctl --user enable --now u.timer")
        self.assertIn("| crontab -", services.activation_command("cron", "0 3 * * * x"))
        with self.assertRaises(ValueError):
            services.activation_command("rc", "x")


class HealthTests(unittest.TestCase):
    def setUp(self):
        try:
            self.srv = HTTPServer(("127.0.0.1", 0), Stub)
        except PermissionError:
            self.skipTest("sandbox forbids binding a local port")
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/v1"

    def test_ok_lists_models(self):
        self.assertEqual(services.health(self.url, KEY),
                         {"ok": True, "models": ["gpt-a", "llama-b"], "error": None})

    def test_401_is_an_error_without_the_key(self):
        r = services.health(self.url, "wrong-" + KEY)
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "HTTP 401")
        self.assertNotIn(KEY, json.dumps(r))

    def test_connection_refused(self):
        self.srv.shutdown()
        self.srv.server_close()
        r = services.health(self.url, KEY, timeout=2)
        self.assertFalse(r["ok"])
        self.assertTrue(r["error"].startswith("cannot connect"))
        self.assertNotIn(KEY, json.dumps(r))

    def test_non_http_url_refused(self):
        self.assertFalse(services.health("file:///etc/passwd", KEY)["ok"])


class HealthMockedTests(unittest.TestCase):
    """The same probe with no socket, so a sandbox that forbids binding still covers it."""

    def probe(self, outcome):
        opener = mock.Mock()
        opener.open.side_effect = outcome
        with mock.patch("urllib.request.build_opener", return_value=opener):
            return services.health("http://127.0.0.1:3001/v1", KEY), opener

    def test_ok_sends_the_bearer_and_reads_models(self):
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = b'{"data": [{"id": "m1"}]}'
        r, opener = self.probe([resp])
        self.assertEqual(r, {"ok": True, "models": ["m1"], "error": None})
        req = opener.open.call_args.args[0]
        self.assertEqual(req.full_url, "http://127.0.0.1:3001/v1/models")
        self.assertEqual(req.get_header("Authorization"), f"Bearer {KEY}")

    def test_http_error_and_refusal_never_carry_the_key(self):
        import urllib.error
        r, _ = self.probe(urllib.error.HTTPError("u", 401, f"bad {KEY}", {}, None))
        self.assertEqual((r["ok"], r["error"]), (False, "HTTP 401"))
        r, _ = self.probe(urllib.error.URLError(ConnectionRefusedError(f"{KEY}")))
        self.assertEqual(r["error"], "cannot connect: ConnectionRefusedError")
        self.assertNotIn(KEY, json.dumps(r))


class TickFlagTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        patch = mock.patch.dict(os.environ, {"HOME": str(self.tmp / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        (self.tmp / "home").mkdir()

    def run_verb(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main(["tick", *argv])
                code = 0
            except SystemExit as e:
                code = e.code or 0
        return code, out.getvalue(), err.getvalue()

    def patch_host(self, version, systemd_exists):
        proc = self.tmp / "version"
        proc.write_text(version)
        runtime = self.tmp / "run-systemd" if systemd_exists else self.tmp / "absent"
        if systemd_exists:
            runtime.mkdir()
        for name, val in (("PROC_VERSION", proc), ("SYSTEMD_RUNTIME", runtime)):
            p = mock.patch.object(services, name, val)
            p.start()
            self.addCleanup(p.stop)

    def test_install_systemd_writes_only_into_units_dir(self):
        self.patch_host("Linux version 6.1 (gcc)", True)
        units = self.tmp / "units"
        with mock.patch("subprocess.run") as run:
            code, out, _ = self.run_verb("--install-systemd", "--units-dir", str(units),
                                         "--interval-s", "7200")
        self.assertEqual(code, 0)
        run.assert_not_called()
        self.assertEqual(sorted(p.name for p in units.iterdir()),
                         ["company-os-tick.service", "company-os-tick.timer"])
        self.assertIn("OnUnitActiveSec=7200s", (units / "company-os-tick.timer").read_text())
        self.assertIn("ExecStart=", (units / "company-os-tick.service").read_text())
        self.assertIn("systemctl --user daemon-reload && systemctl --user enable --now "
                      "company-os-tick.timer", out)
        self.assertEqual(list((self.tmp / "home").iterdir()), [])

    def test_wsl2_without_systemd_refuses_and_points_to_cron(self):
        self.patch_host("Linux version 5.15-microsoft-standard-WSL2", False)
        units = self.tmp / "units"
        code, out, err = self.run_verb("--install-systemd", "--units-dir", str(units))
        self.assertEqual(code, 1)
        self.assertIn("--print-cron", err)
        self.assertFalse(units.exists())

    def test_wsl2_with_systemd_is_allowed(self):
        self.patch_host("Linux version 5.15-microsoft-standard-WSL2", True)
        code, _, _ = self.run_verb("--install-systemd", "--units-dir", str(self.tmp / "u"))
        self.assertEqual(code, 0)

    def test_print_cron(self):
        code, out, _ = self.run_verb("--print-cron")
        self.assertEqual(code, 0)
        first = out.splitlines()[0]
        self.assertTrue(first.startswith("0 3 * * * "), first)
        self.assertIn(" tick >> ", first)
        self.assertIn("| crontab -", out)

    def test_print_cron_hourly_cadence(self):
        _, out, _ = self.run_verb("--print-cron", "--interval-s", "21600")
        self.assertTrue(out.startswith("0 */6 * * * "), out)

    def test_two_installers_at_once_refused(self):
        code, _, err = self.run_verb("--print-cron", "--install-systemd")
        self.assertEqual(code, 2)
        self.assertIn("choose one", err)


if __name__ == "__main__":
    unittest.main()
