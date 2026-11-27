"""TA-06: the FreeLLMAPI installer. `run` is a stub that records argv, COMPANY_HOME
is a temp dir, nothing is cloned, built or started."""

import os
import plistlib
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "install"))
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import freellmapi  # noqa: E402
import machine  # noqa: E402
import providers  # noqa: E402
import services  # noqa: E402

KEY = "sk-freellm-0123456789abcdef0123456789abcdef"


class Recorder:
    def __init__(self, versions=None):
        self.calls = []
        self.versions = versions or {}

    def __call__(self, argv, **kw):
        self.calls.append((list(argv), kw.get("cwd")))
        return subprocess.CompletedProcess(argv, 0, stdout=self.versions.get(argv[0], ""))


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        patch = mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.tmp / "ch"),
                                             "HOME": str(self.tmp / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.dest = self.tmp / "freellmapi"


class InstallTests(Base):
    def test_pinned_commit_matches_the_registry(self):
        reg = (HERE.parent / "config" / "capability-registry.yaml").read_text()
        block = reg.split("id: tashfeenahmed-freellmapi")[1].split("  - id:")[0]
        self.assertIn(f'pinned_commit: "{freellmapi.PINNED_COMMIT}"', block)

    def test_exact_command_sequence(self):
        run = Recorder()
        self.assertEqual(freellmapi.install(self.dest, 3001, run), self.dest)
        d = str(self.dest)
        self.assertEqual(run.calls, [
            (["git", "clone", "https://github.com/tashfeenahmed/freellmapi", d], None),
            (["git", "-C", d, "fetch", "origin"], None),
            (["git", "-C", d, "checkout", "--detach", freellmapi.PINNED_COMMIT], None),
            (["npm", "ci"], self.dest),
            (["npm", "run", "build"], self.dest)])

    def test_existing_checkout_is_not_cloned_again(self):
        self.dest.mkdir()
        run = Recorder()
        freellmapi.install(self.dest, 3001, run)
        self.assertNotIn("clone", [c[0][1] for c in run.calls])

    def test_env_is_private_and_loopback_only(self):
        freellmapi.install(self.dest, 4123, Recorder())
        env = self.dest / ".env"
        self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o600)
        lines = dict(ln.split("=", 1) for ln in env.read_text().splitlines())
        self.assertEqual(lines["HOST"], "127.0.0.1")
        self.assertEqual(lines["PORT"], "4123")
        self.assertEqual(lines["NODE_ENV"], "production")
        self.assertRegex(lines["ENCRYPTION_KEY"], r"^[0-9a-f]{64}$")

    def test_existing_env_is_never_rewritten(self):
        self.dest.mkdir()
        env = self.dest / ".env"
        env.write_text("ENCRYPTION_KEY=mine\nHOST=localhost\nPORT=9\n")
        before = env.read_bytes()
        freellmapi.install(self.dest, 3001, Recorder())
        self.assertEqual(env.read_bytes(), before)

    def test_existing_exposed_host_is_refused_before_anything_runs(self):
        for text in ("HOST=::\n", "HOST=0.0.0.0\n", "PORT=3001\n"):
            with self.subTest(text=text):
                self.dest.mkdir(exist_ok=True)
                env = self.dest / ".env"
                env.write_text(text)
                run = Recorder()
                with self.assertRaisesRegex(freellmapi.InstallError, "exposes the gateway"):
                    freellmapi.install(self.dest, 3001, run)
                self.assertEqual(run.calls, [])
                self.assertEqual(env.read_text(), text)

    def test_default_dest_is_under_the_machine_home(self):
        run = Recorder()
        self.assertEqual(freellmapi.install(None, 3001, run), self.tmp / "ch" / "freellmapi")


class NodeGateTests(unittest.TestCase):
    def check(self, node, npm="10.8.2"):
        return freellmapi.check_node(Recorder({"node": f"v{node}\n", "npm": f"{npm}\n"}))

    def test_refused_versions(self):
        for v in ("19.9.0", "20.17.0", "25.0.0"):
            with self.subTest(v=v):
                problems = self.check(v)
                self.assertEqual(len(problems), 1)
                self.assertIn(v, problems[0])
                self.assertIn("node", problems[0])
                self.assertRegex(problems[0], r"brew install|nvm")

    def test_accepted_versions(self):
        for v in ("20.18.0", "22.11.0", "24.3.0"):
            with self.subTest(v=v):
                self.assertEqual(self.check(v), [])

    def test_old_npm_refused(self):
        problems = self.check("22.0.0", npm="9.9.3")
        self.assertEqual(len(problems), 1)
        self.assertIn("npm 9.9.3", problems[0])

    def test_missing_tools_reported(self):
        def run(argv, **kw):
            raise FileNotFoundError(argv[0])
        self.assertEqual(len(freellmapi.check_node(run)), 2)


class ServiceTests(Base):
    def setUp(self):
        super().setUp()
        for name in ("PROC_VERSION", "SYSTEMD_RUNTIME"):
            p = mock.patch.object(services, name, self.tmp / "absent")
            p.start()
            self.addCleanup(p.stop)

    def test_darwin_is_a_keep_alive_launchd_plist(self):
        unit = freellmapi.service(self.dest, 3001, platform="darwin")
        self.assertEqual(unit["kind"], "launchd")
        (path, blob), = unit["files"].items()
        data = plistlib.loads(blob)
        self.assertTrue(data["KeepAlive"])
        self.assertEqual(data["ProgramArguments"][1:], [f"--env-file={self.dest}/.env",
                                                        f"{self.dest}/server/dist/index.js"])
        self.assertTrue(Path(data["ProgramArguments"][0]).is_absolute() or
                        data["ProgramArguments"][0] == "node")
        self.assertTrue(path.name.endswith(".plist"))
        self.assertIn("launchctl bootstrap", unit["activation"])

    def test_linux_is_a_systemd_user_service(self):
        unit = freellmapi.service(self.dest, 3001, platform="linux")
        self.assertEqual(unit["kind"], "systemd")
        (path, text), = unit["files"].items()
        self.assertEqual(path.name, "company-os-freellmapi.service")
        self.assertIn(f"--env-file={self.dest}/.env {self.dest}/server/dist/index.js", text)
        self.assertIn("systemctl --user daemon-reload", unit["activation"])

    def test_wsl2_without_systemd_gets_the_foreground_command(self):
        proc = self.tmp / "version"
        proc.write_text("Linux 5.15-microsoft-standard-WSL2")
        with mock.patch.object(services, "PROC_VERSION", proc):
            unit = freellmapi.service(self.dest, 3001, platform="linux")
        self.assertEqual(unit["kind"], "foreground")
        self.assertEqual(unit["files"], {})
        self.assertIn(f"--env-file={self.dest}/.env", unit["activation"])
        self.assertTrue(unit["activation"].endswith("server/dist/index.js"))


class RegisterTests(Base):
    URL = "http://127.0.0.1:3001/v1"

    def providers_path(self):
        return self.tmp / "ch" / "config" / "providers.yaml"

    def test_register_writes_a_valid_keyless_provider(self):
        path = freellmapi.register(self.URL, KEY)
        self.assertEqual(path, self.providers_path())
        text = path.read_text()
        self.assertNotIn(KEY, text)
        cfg = yaml.safe_load(text)
        providers.validate(cfg)
        self.assertEqual(cfg["default"], "freellmapi")
        spec = cfg["providers"]["freellmapi"]
        self.assertEqual((spec["auth"], spec["key_ref"], spec["trust"], spec["free_tier"],
                          spec["base_url"]),
                         ("env", "FREELLMAPI_API_KEY", "third_party", True, self.URL))
        self.assertEqual(machine.load()["freellmapi"], {"url": self.URL})
        self.assertEqual(machine.credentials()["FREELLMAPI_API_KEY"], KEY)
        self.assertNotIn(KEY, (self.tmp / "ch" / "machine.yaml").read_text())

    def test_register_replaces_only_its_provider_and_keeps_a_chosen_default(self):
        path = self.providers_path()
        path.parent.mkdir(parents=True)
        path.write_text(yaml.safe_dump({
            "default": "local", "roles": {"code-reviewer": "local"},
            "providers": {"local": {"auth": "none", "trust": "local",
                                    "max_classification": "SECRET",
                                    "base_url": "http://127.0.0.1:1234"},
                          "freellmapi": {"auth": "none", "trust": "local",
                                         "max_classification": "PUBLIC"}}}))
        freellmapi.register(self.URL, KEY)
        cfg = yaml.safe_load(path.read_text())
        providers.validate(cfg)
        self.assertEqual(cfg["default"], "local")
        self.assertEqual(cfg["roles"], {"code-reviewer": "local"})
        self.assertEqual(cfg["providers"]["local"]["max_classification"], "SECRET")
        self.assertTrue(cfg["providers"]["freellmapi"]["free_tier"])

    def test_native_default_becomes_freellmapi(self):
        path = self.providers_path()
        path.parent.mkdir(parents=True)
        path.write_text("default: native\nroles: {}\nproviders: {}\n")
        freellmapi.register(self.URL, KEY)
        self.assertEqual(yaml.safe_load(path.read_text())["default"], "freellmapi")

    def test_a_second_register_replaces_the_key(self):
        freellmapi.register(self.URL, KEY)
        freellmapi.register(self.URL, KEY[::-1])
        self.assertEqual(machine.credentials()["FREELLMAPI_API_KEY"], KEY[::-1])


if __name__ == "__main__":
    unittest.main()
