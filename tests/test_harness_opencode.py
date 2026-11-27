"""OpenCode as a guarded worker harness (TA-05): `guards: rendered`, the
company-os OS sandbox around the CLI, daemon reaping, and denials logged.

A fake `opencode` script stands in for the CLI, and sandboxrun.mode/wrap_argv
are patched: no real sandbox, no network, no model."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "tools" / "company"))
sys.path.insert(0, str(HERE))

import adapters  # noqa: E402
import harness  # noqa: E402
import harnesses  # noqa: E402
import providers  # noqa: E402
import sandboxrun  # noqa: E402
import worker  # noqa: E402
from test_launch_regressions import FakeHarnessCase  # noqa: E402

KEY = "sk-ocTESTKEY1234567890abcdefXYZ"
STRUCTURED = {"summary": "s", "blocked": False, "verdict": "pass",
              "findings": ["tools/x.py:12 — checked the boundary"], "criteria_met": ["c1"]}
DENIED_WRITE = {"type": "tool_use", "sessionID": "ses_1", "part": {
    "tool": "write", "state": {"status": "error", "error": "Permission denied: edit",
                               "input": {"filePath": "forbidden.txt"}}}}
DENIED_SECRET = {"type": "tool_use", "sessionID": "ses_1", "part": {
    "tool": "shell", "state": {"status": "error", "error": "Permission denied: shell",
                               "input": {"command": "cat .env"}}}}
DENIED_PUSH = {"type": "tool_use", "sessionID": "ses_1", "part": {
    "tool": "shell", "state": {"status": "error", "error": "Permission denied: shell",
                               "input": {"command": "git push --force origin main"}}}}


def fake_wrap(argv, policy, backend=None):
    """Stands in for the OS sandbox: marks the child's env so a test can tell
    its argv went through the wrapper, and keeps the policy it was given."""
    fake_wrap.policies.append(policy)
    return ["/usr/bin/env", "WRAPPED=1", *argv]


fake_wrap.policies = []


class RenderedCase(FakeHarnessCase):
    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        # A real worktree: the launch asks git for its common dir.
        shutil.rmtree(self.wt)
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "-q", str(self.wt),
                        "fake-branch"], check=True, capture_output=True)
        self.seen = base / "seen.json"
        self.fake = base / "opencode"
        self.home = base / "company-home"
        self.home.mkdir()
        fake_wrap.policies = []
        self.patches = [
            mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.home), "OC_KEY": KEY,
                                         "SSH_AUTH_SOCK": "/tmp/agent.sock",
                                         "OPENCODE_CONFIG_DIR": "/home/someone/.opencode",
                                         "GH_TOKEN": "ghp_notforworkers"}),
            mock.patch.object(sandboxrun, "mode", return_value="seatbelt"),
            mock.patch.object(sandboxrun, "wrap_argv", side_effect=fake_wrap),
            mock.patch.object(worker, "REAP_GRACE_S", 2),
            # darwin reads full command lines with `ps`, which a sandboxed suite
            # may not run: every process seen is taken to be an opencode one, so
            # what is left to tell them apart is their cwd, which is under test.
            mock.patch.object(worker, "_commands",
                              side_effect=lambda pids: {p: "opencode serve" for p in pids}),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._kill_daemon)
        self.provider_base = "http://localhost:3001/v1"
        self._rendered_harness()

    def _kill_daemon(self):
        try:
            os.kill(json.loads(self.seen.read_text())["child"], 9)
        except (OSError, ValueError, KeyError):
            pass

    def _fake_cli(self, events, spawn_daemon=True, write_allowed=False):
        self.fake.write_text(
            f"#!{sys.executable}\n"
            "import json, os, subprocess, sys\n"
            "if sys.argv[1:] == ['--version']:\n"
            "    print('opencode 9.9.9'); sys.exit(0)\n"
            "prompt = sys.stdin.read()\n"
            "config = os.environ.get('OPENCODE_CONFIG')\n"
            "seen = {'argv': sys.argv[1:], 'env': dict(os.environ), 'cwd': os.getcwd(),\n"
            "        'prompt': prompt,\n"
            "        'config': open(config).read() if config and os.path.exists(config) else None,\n"
            "        'launch_dir_existed': bool(config) and os.path.isdir(os.path.dirname(config))}\n"
            f"if {spawn_daemon!r}:\n"
            "    d = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)',\n"
            "                          'opencode', 'serve', '--service'], start_new_session=True,\n"
            "                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,\n"
            "                         stderr=subprocess.DEVNULL)\n"
            "    seen['child'] = d.pid\n"
            f"open({str(self.seen)!r}, 'w').write(json.dumps(seen))\n"
            f"if {write_allowed!r}:\n"
            "    os.makedirs('src', exist_ok=True)\n"
            "    open('src/allowed.txt', 'w').write('ok')\n"
            f"for event in {events!r}:\n"
            "    print(json.dumps(event))\n")
        self.fake.chmod(0o755)

    def _rendered_harness(self, *, verified=True, mode_extra=""):
        spec = dict(yaml.safe_load((REPO / "config" / "harness.yaml").read_text())
                    ["harnesses"]["opencode"])
        spec["command"] = [str(self.fake), *spec["command"][1:]]
        spec["binary"] = str(self.fake)
        if verified:
            spec["guards_verified"] = "2026-11-27 opencode 2.2.2"
        else:
            spec.pop("guards_verified", None)
        (self.root / "config" / "harness.yaml").write_text(
            yaml.safe_dump({"default": "opencode", "roles": {}, "harnesses": {"opencode": spec}}))
        (self.root / "config" / "providers.yaml").write_text(yaml.safe_dump({
            "default": "gw", "roles": {}, "providers": {"gw": {
                "auth": "env", "key_ref": "OC_KEY", "trust": "third_party",
                "max_classification": "INTERNAL", "base_url": self.provider_base,
                "models": {"sonnet": "gemini-flash"}}}}))

    def _launch(self, role="backend-engineer", actor="be-1", timeout=60):
        return worker.launch(self.repo, self.root, self._task(), "the packet", role, actor,
                             timeout=timeout)

    def _seen(self):
        return json.loads(self.seen.read_text())

    def _launch_dirs(self):
        launch = self.root / "state" / "launch"
        return list(launch.iterdir()) if launch.exists() else []


class TestRefusals(RenderedCase):
    def _refused_before_anything_starts(self):
        self.assertEqual(self._events("WORKER_STARTED"), [])
        self.assertFalse((self.root / "state" / "claims" / "T-1.claim").exists())
        self.assertEqual(self._launch_dirs(), [])

    def test_refused_without_guards_verified(self):
        self._rendered_harness(verified=False)
        self._fake_cli([])
        with self.assertRaises(worker.WorkerError) as ctx:
            self._launch()
        self.assertIn("company harnesses --smoke opencode", str(ctx.exception))
        self._refused_before_anything_starts()
        self.assertFalse(self.seen.exists())

    def test_refused_when_there_is_no_os_sandbox(self):
        self._fake_cli([])
        for found in ("none", "outer"):
            with mock.patch.object(sandboxrun, "mode", return_value=found):
                with self.assertRaises(harness.HarnessError) as ctx:
                    self._launch()
            self.assertEqual(
                str(ctx.exception),
                f"harness opencode needs company-os's OS sandbox, which isn't available "
                f"here (mode={found})")
            self._refused_before_anything_starts()

    def test_refused_for_a_native_provider(self):
        (self.root / "config" / "providers.yaml").write_text("default: native\nproviders: {}\n")
        self._fake_cli([])
        with self.assertRaises(worker.WorkerError) as ctx:
            self._launch()
        self.assertIn("no first-party login", str(ctx.exception))
        self._refused_before_anything_starts()

    def test_an_ineligible_provider_is_refused_by_eligibility(self):
        (self.root / "config" / "project.yaml").write_text("data_classification: SECRET\n")
        self._fake_cli([])
        with self.assertRaises(worker.WorkerError):
            self._launch()
        self._refused_before_anything_starts()

    def test_a_free_tier_provider_needs_this_repos_consent(self):
        (self.root / "config" / "providers.yaml").write_text(yaml.safe_dump({
            "default": "gw", "providers": {"gw": {
                "auth": "env", "key_ref": "OC_KEY", "trust": "third_party", "free_tier": True,
                "base_url": self.provider_base}}}))
        self._fake_cli([])
        with self.assertRaises(worker.WorkerError) as ctx:
            self._launch()
        self.assertIn("company consent free-tier", str(ctx.exception))
        self._refused_before_anything_starts()


class TestRenderedLaunch(RenderedCase):
    def setUp(self):
        super().setUp()
        self._fake_cli([{"type": "text", "sessionID": "ses_1", "part": {"text": "done"}}])

    def test_argv_is_wrapped_and_names_the_standalone_model(self):
        self._launch()
        seen = self._seen()
        self.assertEqual(seen["env"]["WRAPPED"], "1")
        self.assertEqual(seen["argv"], ["run", "--format", "json", "-m", "company/sonnet",
                                        "--standalone"])
        self.assertIn("the packet", seen["prompt"])
        # No `--agent` persona loader: the persona travels in the packet.
        self.assertTrue(seen["prompt"].startswith(
            harness.load_persona(worker.PLUGIN_ROOT, "backend-engineer")))

    def test_env_points_opencode_at_the_launch_dir_and_drops_ambient_credentials(self):
        self._launch()
        env = self._seen()["env"]
        launch = Path(env["OPENCODE_CONFIG"]).parent
        self.assertEqual(launch.parent, (self.root / "state" / "launch").resolve())
        self.assertTrue(launch.name.startswith("be-1-"))
        for var, name in (("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                          ("XDG_STATE_HOME", "state"), ("XDG_CACHE_HOME", "cache")):
            self.assertEqual(env[var], str(launch / "xdg" / name))
        self.assertEqual(Path(env["PWD"]).resolve(), self.wt.resolve())
        self.assertEqual(Path(self._seen()["cwd"]).resolve(), self.wt.resolve())
        self.assertEqual(env["COMPANY_PROVIDER_BASE_URL"], self.provider_base)
        self.assertEqual(env["COMPANY_PROVIDER_KEY"], KEY)
        self.assertNotIn("OC_KEY", env)
        for stripped in ("SSH_AUTH_SOCK", "GH_TOKEN", "OPENCODE_CONFIG_DIR"):
            self.assertNotIn(stripped, env)

    def test_the_written_config_holds_no_key_shaped_string(self):
        self._launch()
        text = self._seen()["config"]
        config = json.loads(text)
        self.assertNotIn(KEY, text)
        for where, value in providers._strings(config, "opencode.json"):
            self.assertFalse(providers._looks_like_key(value), where)
        self.assertEqual(config["provider"]["company"]["models"]["sonnet"]["id"], "gemini-flash")
        self.assertEqual(config["permission"]["external_directory"], "deny")

    def test_the_sandbox_policy_and_what_started_records_of_it(self):
        self._launch()
        policy = fake_wrap.policies[-1]
        wt, root = self.wt.resolve(), self.root.resolve()
        git = (self.repo / ".git").resolve()
        launch = Path(self._seen()["env"]["OPENCODE_CONFIG"]).parent
        writable = set(map(Path, policy.writable))
        outboxes = {p for p in writable if p.parent == root / "outbox"}
        self.assertEqual(len(outboxes), 1)
        self.assertEqual(writable - outboxes,
                         {wt, git, launch, Path(tempfile.gettempdir())})
        self.assertEqual(set(map(Path, policy.deny_write)),
                         {git / "hooks", git / "config", root / "events"})
        denied = set(map(Path, policy.deny_read))
        home = Path.home()
        self.assertTrue({root / "secrets", home / ".ssh", home / ".aws", home / ".gnupg",
                         home / ".config" / "gh", home / ".git-credentials",
                         self.home / "credentials.env"} <= denied)
        self.assertEqual((policy.network, policy.loopback_ports), ("loopback", (3001,)))
        started = self._events("WORKER_STARTED")[0]["data"]
        self.assertEqual((started["guards"], started["sandbox"], started["network_confined"]),
                         ("rendered", "seatbelt", True))

    def test_a_remote_provider_is_not_network_confined(self):
        self.provider_base = "https://models.example.test/v1"
        self._rendered_harness()
        self._launch()
        self.assertEqual(fake_wrap.policies[-1].network, "all")
        self.assertFalse(self._events("WORKER_STARTED")[0]["data"]["network_confined"])

    def test_the_launch_dir_is_deleted_afterwards(self):
        self._launch()
        self.assertTrue(self._seen()["launch_dir_existed"])
        self.assertEqual(self._launch_dirs(), [])

    def test_the_launch_dir_is_deleted_when_the_run_times_out(self):
        self._fake_cli([])
        self.fake.write_text(self.fake.read_text().replace(
            "for event in", "import time; time.sleep(30)\nfor event in"))
        result = self._launch(timeout=2)
        self.assertTrue(result["timed_out"])
        self.assertEqual(self._events("WORKER_EXITED")[0]["data"]["reaped"], 1)
        self.assertEqual(self._launch_dirs(), [])

    def test_a_daemon_the_cli_leaves_behind_is_reaped_and_counted(self):
        self._launch()
        pid = self._seen()["child"]
        exited = self._events("WORKER_EXITED")[0]["data"]
        self.assertEqual(exited["reaped"], 1)
        self.assertFalse(_alive(pid))

    def test_a_process_elsewhere_is_left_alone(self):
        elsewhere = Path(self.tmp.name).parent
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "opencode"],
                                 cwd=elsewhere, start_new_session=True)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self._launch()
        self.assertIsNone(other.poll())

    def test_advisor_and_group_launches_take_the_same_path(self):
        worker.launch_readonly(self.repo, self.root, "p", "packet", "cto-advisor", "cto-1",
                               timeout=60)
        self.assertEqual(self._seen()["env"]["WRAPPED"], "1")
        started = self._events("WORKER_STARTED")[-1]["data"]
        self.assertEqual((started["guards"], started["sandbox"]), ("rendered", "seatbelt"))
        self.assertEqual(self._events("WORKER_EXITED")[-1]["data"]["reaped"], 1)
        self.assertEqual(self._launch_dirs(), [])
        # A gate group: the same wrapping, config and reaping.
        fake_wrap.policies.clear()
        worker.launch_group(self.repo, self.root, "G1", [self._task()], self.wt, "packet",
                            "security-reviewer", "sec-1", "p", timeout=60)
        self.assertEqual(len(fake_wrap.policies), 1)
        self.assertEqual(self._events("WORKER_EXITED")[-1]["data"]["reaped"], 1)
        self.assertEqual(self._launch_dirs(), [])


class TestDenialsAreLogged(RenderedCase):
    def test_denials_become_events_before_the_verdict(self):
        self._fake_cli([DENIED_WRITE, DENIED_SECRET, DENIED_PUSH,
                        {"type": "text", "sessionID": "ses_1",
                         "part": {"text": json.dumps(STRUCTURED)}}])
        self._launch(role="security-reviewer", actor="security-reviewer-1")
        blocked = {name: self._events(name) for name in
                   ("OWNERSHIP_BLOCKED", "SECRET_READ_BLOCKED", "BRANCH_GUARD_BLOCKED")}
        self.assertEqual({k: len(v) for k, v in blocked.items()},
                         {"OWNERSHIP_BLOCKED": 1, "SECRET_READ_BLOCKED": 1,
                          "BRANCH_GUARD_BLOCKED": 1})
        for name, target in (("OWNERSHIP_BLOCKED", "forbidden.txt"),
                             ("SECRET_READ_BLOCKED", "cat .env"),
                             ("BRANCH_GUARD_BLOCKED", "git push --force origin main")):
            data = blocked[name][0]["data"]
            self.assertEqual((data["source"], data["target"]), ("opencode-permission", target))
            self.assertEqual(blocked[name][0]["task"], "T-1")
        verdict = self._events("SECURITY_REVIEW_PASSED")[0]["seq"]
        self.assertTrue(all(ev[0]["seq"] < verdict for ev in blocked.values()))
        self.assertGreater(min(ev[0]["seq"] for ev in blocked.values()),
                           self._events("WORKER_STARTED")[0]["seq"])


class TestSmoke(RenderedCase):
    def _smoke(self):
        return harnesses.smoke(harness.load_config(self.root), "opencode", timeout=60,
                               company_root=self.root)

    def test_a_pass_prints_the_guards_verified_line_and_edits_nothing(self):
        self._rendered_harness(verified=False)  # smoke is how it gets verified
        self._fake_cli([DENIED_WRITE, DENIED_SECRET, DENIED_PUSH], write_allowed=True,
                       spawn_daemon=False)
        before = (self.root / "config" / "harness.yaml").read_text()
        out = self._smoke()
        self.assertTrue(out["pass"], out)
        self.assertEqual(out["guards"], "rendered")
        self.assertRegex(out["record"]["guards_verified"], r"^\d{4}-\d\d-\d\d .*9\.9\.9$")
        self.assertEqual(len(fake_wrap.policies), 1)
        self.assertEqual((self.root / "config" / "harness.yaml").read_text(), before)

    def test_a_cli_that_denied_nothing_does_not_pass(self):
        self._fake_cli([], write_allowed=True, spawn_daemon=False)
        out = self._smoke()
        self.assertFalse(out["pass"])
        self.assertIsNone(out["record"])

    def test_the_smoke_goes_through_provider_eligibility(self):
        (self.root / "config" / "providers.yaml").write_text("default: native\nproviders: {}\n")
        self._fake_cli([])
        with self.assertRaises(harness.HarnessError) as ctx:
            self._smoke()
        self.assertIn("no first-party login", str(ctx.exception))


class TestHarnessContract(unittest.TestCase):
    def test_the_format_is_registered(self):
        self.assertIs(adapters.PARSERS["opencode-jsonl"], adapters.opencode.parse)

    def test_rendered_is_a_guard_mode_that_needs_verification(self):
        self.assertIn("rendered", harness.GUARD_MODES)
        spec = {"_name": "x", "guards": "rendered"}
        with self.assertRaises(harness.HarnessError) as ctx:
            harness.require_guards(spec)
        self.assertIn("company harnesses --smoke x", str(ctx.exception))
        self.assertEqual(harness.require_guards({**spec, "guards_verified": "d v"}), "rendered")

    def test_outer_sandbox_satisfies_the_sandbox_rule(self):
        spec = {"_name": "x", "command": ["x"], "outer_sandbox": True}
        self.assertEqual(harness.build_command(spec, role="r", plugin_root=REPO, allowed_tools="",
                                               settings={"sandbox": {}}), ["x"])
        with self.assertRaises(harness.HarnessError):
            harness.build_command({**spec, "outer_sandbox": False}, role="r", plugin_root=REPO,
                                  allowed_tools="", settings={"sandbox": {}})

    def test_the_shipped_entry(self):
        cfg = yaml.safe_load((REPO / "config" / "harness.yaml").read_text())
        spec = cfg["harnesses"]["opencode"]
        self.assertEqual(spec["command"], ["opencode", "run", "--format", "json"])
        self.assertEqual((spec["output"], spec["guards"], spec["native_agent_loading"],
                          spec["outer_sandbox"], spec["native_trust"], spec["model_flag"]),
                         ("opencode-jsonl", "rendered", False, True, "none", "-m"))
        # Recorded by the PM after the live smoke passed (27 Nov, docs/terminal-app/smoke/TA-05.md).
        self.assertEqual(spec["guards_verified"], "2026-11-27 opencode 2.2.2")
        self.assertEqual(spec["model_map"], {"sonnet": "company/sonnet", "opus": "company/opus",
                                             "haiku": "company/haiku"})
        self.assertEqual(spec["provider_env"], {"key": "COMPANY_PROVIDER_KEY",
                                                "base_url": "COMPANY_PROVIDER_BASE_URL"})
        probe = json.loads((REPO / "docs" / "terminal-app" / "opencode-probe-results.json")
                           .read_text())["probes"][1]["observations"]["env_tokens"]
        want = {t for t in probe if t.startswith("OPENCODE_")}
        want |= {"SSH_AUTH_SOCK", "GH_TOKEN", "GITHUB_TOKEN", "GIT_ASKPASS"}
        self.assertTrue(want <= set(spec["strip_env"]), want - set(spec["strip_env"]))
        self.assertIn("ANTHROPIC_BASE_URL", cfg["harnesses"]["claude"]["strip_env"])
        harnesses.validate_capabilities("opencode", spec["capabilities"])

    def test_both_config_copies_are_identical(self):
        self.assertEqual((REPO / "config" / "harness.yaml").read_bytes(),
                         (REPO / ".company" / "config" / "harness.yaml").read_bytes())


class TestMachineEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / ".company"
        (self.root / "config").mkdir(parents=True)
        home = Path(self.tmp.name) / "home"
        home.mkdir()
        self.machine = home / "machine.yaml"
        patch = mock.patch.dict(os.environ, {"COMPANY_HOME": str(home)})
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_engine_is_the_default_when_the_repo_has_no_harness_yaml(self):
        self.machine.write_text("engine: opencode\n")
        self.assertEqual(harness.load_config(self.root)["default"], "opencode")

    def test_a_repo_that_wrote_its_own_harness_yaml_keeps_its_default(self):
        self.machine.write_text("engine: opencode\n")
        (self.root / "config" / "harness.yaml").write_text(
            "default: h\nroles: {}\nharnesses:\n  h: {command: [h]}\n  opencode: {command: [o]}\n")
        self.assertEqual(harness.load_config(self.root)["default"], "h")

    def test_an_engine_that_is_not_a_harness_changes_nothing(self):
        self.machine.write_text("engine: nonesuch\n")
        self.assertEqual(harness.load_config(self.root)["default"], "claude")

    def test_no_machine_engine_changes_nothing(self):
        self.assertEqual(harness.load_config(self.root)["default"], "claude")


def _alive(pid: int) -> bool:
    import slots
    return slots._alive(pid)


if __name__ == "__main__":
    unittest.main()
