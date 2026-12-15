"""TA-08: install.sh, get.sh and tools/install/setup.py. HOME, COMPANY_HOME,
CLAUDE_CONFIG_DIR and CODEX_HOME are temp dirs, the engine CLIs are stub scripts
on a temp PATH, and FreeLLMAPI's install, the gateway probe and `run` are
stubbed: nothing is cloned, built, started or sent anywhere."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "install"))
sys.path.insert(0, str(ROOT / "tools" / "company"))

import freellmapi  # noqa: E402
import harness  # noqa: E402
import machine  # noqa: E402
import opencode_config  # noqa: E402
import providers  # noqa: E402
import services  # noqa: E402
import setup  # noqa: E402
import yaml  # noqa: E402
from verbs import onboard as onboard_verb  # noqa: E402
from verbs import pm  # noqa: E402

# Built at run time: no key-shaped literal belongs in the tree.
KEY = "sk-" + "Fake0Key" * 5
STATUS = ("engine:      opencode\nlaunchable:  no\n  - harness 'opencode' has guards none\n"
          "guards:      none\n")


def snapshot(base: Path) -> dict:
    out = {}
    for path in sorted(base.rglob("*")):
        if path.is_symlink():
            out[str(path)] = ("link", os.readlink(path))
        elif path.is_file():
            out[str(path)] = (path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
        else:
            out[str(path)] = "dir"
    return out


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        self.home = self.base / "home"
        self.chome = self.base / "chome"
        self.claude_dir = self.home / ".claude"
        self.codex_dir = self.home / ".codex"
        self.bin = self.base / "bin"
        for d in (self.home, self.chome, self.bin):
            d.mkdir()
        for name in ("claude", "opencode", "codex", "agy", "node", "npm"):
            self.stub(name)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("COMPANY_", "CLAUDE_", "CODEX_", "RELEASE_"))}
        env.update(HOME=str(self.home), COMPANY_HOME=str(self.chome), SHELL="/bin/zsh",
                   CLAUDE_CONFIG_DIR=str(self.claude_dir), CODEX_HOME=str(self.codex_dir),
                   PATH=str(self.bin))
        self.patch(mock.patch.dict(os.environ, env, clear=True))
        self.install = self.patch(mock.patch.object(freellmapi, "install"))
        self.healthy = {"ok": True, "models": ["a", "b"], "error": None}
        self.health = self.patch(mock.patch.object(
            services, "health", side_effect=lambda *a, **k: self.healthy))
        self.patch(mock.patch.object(setup.time, "sleep"))
        # The venv step is tests/test_install_venv.py's: here setup carries on in-process.
        self.venv_step = self.patch(mock.patch.object(setup.Setup, "private_venv",
                                                      return_value=False))
        self.calls = []
        self.test_exit = 0

    def patch(self, patcher):
        started = patcher.start()
        self.addCleanup(patcher.stop)
        return started

    def stub(self, name):
        path = self.bin / name
        path.write_text(f'#!/bin/sh\necho "{name} 1.2.3"\n')
        path.chmod(0o755)

    def info(self, **over):
        tools = {"git": "/usr/bin/git", "curl": "/usr/bin/curl", "tmux": "/usr/bin/tmux",
                 **over.pop("tools", {})}
        return {"platform": "macos", "distro": None, "manager": None, "python": (3, 12, 0),
                "tomllib": True, "venv_module": True,
                "venv": {"state": "ok", "path": "~/.company/venv"}, "tools": tools,
                "node_problems": [], "sandbox": None,
                "root": str(ROOT), "cwd": str(self.base), **over}

    def fake_run(self, argv, **kwargs):
        self.calls.append(list(argv))
        code = self.test_exit if "test.sh" in " ".join(argv) else 0
        out = STATUS if argv[-2:] == ["engine", "status"] else ""
        return subprocess.CompletedProcess(argv, code, out, "FAIL: x\n" if code else "")

    def setup_run(self, *args, answers=(), keys=(), interactive=False, info=None):
        answers, keys = list(answers), list(keys)
        self.prompts = []

        def input_fn(prompt):
            self.prompts.append(prompt)
            if not answers:
                raise EOFError
            return answers.pop(0)

        def getpass_fn(prompt):
            self.prompts.append(prompt)
            return keys.pop(0)

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = setup.main(list(args), input_fn=input_fn, getpass_fn=getpass_fn,
                              run=self.fake_run, interactive=interactive,
                              info=info or self.info())
        self.out, self.err = out.getvalue(), err.getvalue()
        return code

    def unattended(self, engine, *extra, **kwargs):
        os.environ["MY_KEY"] = KEY
        args = ["--non-interactive", "--accept-terms", "--engine", engine, *extra]
        if engine == "free":
            args += ["--key-env", "MY_KEY"]
        if engine == "byok" and "--provider" not in extra:
            args += ["--provider", "openai", "--key-env", "MY_KEY"]
        return self.setup_run(*args, **kwargs)

    def provider_cfg(self):
        return yaml.safe_load((self.chome / "config" / "providers.yaml").read_text())


class TestEachEngine(Base):
    def assert_common(self, engine):
        self.assertEqual(machine.load()["engine"], engine)
        self.assertEqual(machine.load()["terms_ack"]["license_name"], setup.license_name())
        rc = (self.home / ".zshrc").read_text()
        self.assertEqual(rc, f'\nexport PATH="{ROOT}/bin:$PATH"  # company-os\n')
        company = str(ROOT / "bin" / "company")
        self.assertEqual(self.calls[-3:], [[company, "--help"], [company, "engine", "status"],
                                           ["sh", str(ROOT / "tools" / "test.sh"), "--smoke"]])
        self.assertIn("company pm", self.out)
        self.assertIn("launchable:  no\n  - harness 'opencode' has guards none", self.out)
        self.assertIn("guards_verified", self.out)

    def test_free(self):
        self.assertEqual(self.unattended("free", "--yes"), 0, self.err)
        self.assert_common("opencode")
        self.install.assert_called_once()
        cfg = self.provider_cfg()
        self.assertEqual(cfg["default"], "freellmapi")
        self.assertTrue(cfg["providers"]["freellmapi"]["free_tier"])
        self.assertEqual(machine.credentials()[freellmapi.KEY_NAME], KEY)
        self.assertEqual(machine.load()["freellmapi"], {"url": "http://127.0.0.1:3001/v1"})
        self.assertTrue((self.chome / "opencode" / "pm.json").exists())
        self.assertIn("company consent free-tier", self.out)
        self.assertIn("FREE-TIER MODELS AND YOUR CODE", self.out)

    def test_free_interactive_reads_the_key_without_echoing_it(self):
        code = self.setup_run("--skip-self-test", interactive=True,
                              answers=["", "yes", "n"], keys=[KEY])
        self.assertEqual(code, 0, self.err)
        self.assertEqual(machine.load()["engine"], "opencode")
        self.assertNotIn(KEY, self.out + self.err)
        self.assertIn("https://freellmapi.co/models", self.out)
        self.assertEqual(machine.credentials()[freellmapi.KEY_NAME], KEY)
        # Declined: no service file written, no activation command run.
        self.assertFalse((self.home / "Library").exists())
        self.assertFalse((self.home / ".config").exists())
        self.assertEqual([c for c in self.calls if c[:2] == ["sh", "-c"]], [])

    def activations(self):
        return [c for c in self.calls if c[:2] == ["sh", "-c"]]

    def test_free_runs_the_service_only_after_yes(self):
        unit = self.base / "unit" / "gateway.service"
        self.patch(mock.patch.object(freellmapi, "service", return_value={
            "kind": "systemd", "files": {unit: "[Service]\n"}, "port": 3001,
            "activation": "activate-it"}))
        self.assertEqual(self.unattended("free"), 0, self.err)
        self.assertIn("activate-it", self.out)
        self.assertEqual(self.activations(), [])
        self.assertFalse(unit.exists())
        self.assertEqual(self.unattended("free", "--yes"), 0, self.err)
        self.assertEqual(self.activations(), [["sh", "-c", "activate-it"]])
        self.assertEqual(unit.read_text(), "[Service]\n")
        # In place and answering: not activated a second time.
        self.assertEqual(self.unattended("free", "--yes"), 0, self.err)
        self.assertEqual(len(self.activations()), 1)

    def test_free_without_a_service_manager_only_prints_the_command(self):
        self.patch(mock.patch.object(freellmapi, "service", return_value={
            "kind": "foreground", "files": {}, "port": 3001, "activation": "node gateway"}))
        self.assertEqual(self.unattended("free", "--yes"), 0, self.err)
        self.assertIn("node gateway", self.out)
        self.assertEqual(self.activations(), [])

    def test_free_moves_the_default_off_an_earlier_provider(self):
        self.assertEqual(self.unattended("byok"), 0, self.err)
        self.assertEqual(self.unattended("free"), 0, self.err)
        self.assertEqual(self.provider_cfg()["default"], "freellmapi")

    def test_free_unhealthy_gateway_exits_1_with_the_error(self):
        self.healthy = {"ok": False, "models": [], "error": "HTTP 401"}
        self.assertEqual(self.unattended("free"), 1)
        self.assertIn("HTTP 401", self.err)
        self.assertNotIn("engine", machine.load())
        self.assertNotIn(KEY, self.out + self.err)

    def test_byok(self):
        self.assertEqual(self.unattended("byok"), 0, self.err)
        self.assert_common("opencode")
        self.assertEqual(self.provider_cfg(), {"providers": {"openai": {
            "auth": "env", "key_ref": "OPENAI_API_KEY", "trust": "first_party",
            "max_classification": "INTERNAL", "base_url": "https://api.openai.com/v1",
            "models": setup.BYOK_MODELS["openai"]}}, "default": "openai"})
        self.assertEqual(machine.credentials()["OPENAI_API_KEY"], KEY)
        self.install.assert_not_called()

    def test_byok_trust(self):
        for provider, extra, trust in (
                ("anthropic", [], "first_party"), ("openrouter", [], "third_party"),
                ("other", ["--base-url", "https://llm.example.com/v1", "--model", "m1"],
                 "third_party"),
                ("openai", ["--base-url", "https://proxy.example.com/v1"], "third_party")):
            code = self.unattended("byok", "--provider", provider, "--key-env", "MY_KEY",
                                   "--max-classification", "public", *extra)
            self.assertEqual(code, 0, self.err)
            spec = self.provider_cfg()["providers"][provider]
            self.assertEqual((spec["trust"], spec["max_classification"]), (trust, "PUBLIC"))

    def test_byok_interactive(self):
        code = self.setup_run("--skip-self-test", interactive=True, keys=[KEY],
                              answers=["2", "yes", "4", "https://llm.example.com/v1", "",
                                       "my-model"])
        self.assertEqual(code, 0, self.err)
        spec = self.provider_cfg()["providers"]["other"]
        self.assertEqual(spec["base_url"], "https://llm.example.com/v1")
        self.assertEqual(spec["max_classification"], "INTERNAL")
        self.assertEqual(spec["models"], dict.fromkeys(setup.TIERS, "my-model"))
        self.assertNotIn(KEY, self.out + self.err)

    def test_byok_bad_base_url_stores_no_key(self):
        code = self.unattended("byok", "--provider", "other", "--base-url", "ftp://x",
                               "--key-env", "MY_KEY")
        self.assertEqual(code, 1)
        self.assertFalse((self.chome / "credentials.env").exists())

    def test_claude(self):
        self.assertEqual(self.unattended("claude"), 0, self.err)
        self.assert_common("claude")
        self.assertTrue((self.claude_dir / "agents" / "company-pm.md").is_symlink())
        self.assertTrue(any((self.claude_dir / "skills").iterdir()))
        settings = (self.claude_dir / "settings.json").read_text()
        for script in ("guard_paths.py", "protect_branches.py", "guard_secrets.py",
                       "emit_exit.py"):
            self.assertIn(script, settings)
        self.assertNotIn("pluginDirectories", settings)
        self.assertFalse((self.chome / "config").exists())

    def test_codex(self):
        self.assertEqual(self.unattended("codex"), 0, self.err)
        self.assert_common("codex")
        self.assertIn("company-os:start", (self.codex_dir / "AGENTS.md").read_text())

    def test_agy_wires_nothing(self):
        self.assertEqual(self.unattended("agy"), 0, self.err)
        self.assert_common("agy")
        self.assertIn("agy: PM launch unverified", self.out)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".zshrc"])

    def test_native_engine_resets_an_earlier_default_provider(self):
        self.assertEqual(self.unattended("byok"), 0, self.err)
        self.assertEqual(self.unattended("claude"), 0, self.err)
        self.assertEqual(self.provider_cfg()["default"], "native")
        self.assertIn("openai", self.provider_cfg()["providers"])

    def test_default_engine_without_a_terminal_is_free(self):
        os.environ["MY_KEY"] = KEY
        code = self.setup_run("--accept-terms", "--key-env", "MY_KEY")
        self.assertEqual(code, 0, self.err)
        self.assertEqual(self.provider_cfg()["default"], "freellmapi")

    def test_failing_suite_exits_1(self):
        self.test_exit = 1
        self.assertEqual(self.unattended("codex"), 1)
        self.assertIn("tests FAILED", self.err)

    def test_the_suite_cannot_see_the_machine_layer_setup_wrote(self):
        seen = []

        def run(argv, **kwargs):
            if "test.sh" in " ".join(argv):
                env = kwargs["env"]
                seen.append(env)
                self.assertEqual(list(Path(env["HOME"]).iterdir()), [])
            return Base.fake_run(self, argv, **kwargs)

        self.fake_run = run
        self.assertEqual(self.unattended("free"), 0, self.err)
        (env,) = seen
        self.assertNotEqual(env["HOME"], str(self.home))
        self.assertFalse(Path(env["HOME"]).exists())  # removed afterwards
        self.assertNotIn("CLAUDE_CONFIG_DIR", env)
        self.assertNotIn("CODEX_HOME", env)

    def test_skip_self_test(self):
        self.assertEqual(self.unattended("codex", "--skip-self-test"), 0, self.err)
        self.assertFalse(any("test.sh" in " ".join(c) for c in self.calls))

    def test_full_self_test_runs_the_whole_suite(self):
        self.assertEqual(self.unattended("codex", "--full-self-test"), 0, self.err)
        self.assertIn(["sh", str(ROOT / "tools" / "test.sh")], self.calls)
        self.assertIn("full suite", self.out)

    def test_release_build_is_refused_by_the_self_check(self):
        license_path = self.base / "LICENSE"
        license_path.write_text("# L\n\nCommercial licence: available on request from "
                                f"{setup.CONTACT_PLACEHOLDER}\n")
        self.patch(mock.patch.object(setup, "LICENSE_PATH", license_path))
        self.assertEqual(self.unattended("codex"), 0, self.err)
        self.assertIn("NOT releasable", self.out)
        os.environ["RELEASE_BUILD"] = "1"
        self.assertEqual(self.unattended("codex"), 1)
        self.assertIn("release build refused", self.err)


class TestByokModels(Base):
    def pm_models(self) -> dict:
        config = json.loads((self.chome / "opencode" / "pm.json").read_text())
        return {tier: m["id"] for tier, m in
                config["provider"][opencode_config.PROVIDER]["models"].items()}

    def worker_models(self, spec) -> dict:
        """As worker.py renders a launch's opencode.json."""
        config = opencode_config.render({}, "", provider_spec=spec, authority_table={},
                                        secret_globs=(), models=spec.get("models") or {})
        return {tier: m["id"] for tier, m in
                config["provider"][opencode_config.PROVIDER]["models"].items()}

    def test_tiers_are_opencodes(self):
        self.assertEqual(set(setup.TIERS), set(opencode_config.TIERS))
        for models in setup.BYOK_MODELS.values():
            self.assertEqual(set(models), set(opencode_config.TIERS))

    def test_no_vendor_is_asked_for_auto_by_workers_or_the_pm(self):
        for name, models in setup.BYOK_MODELS.items():
            code = self.unattended("byok", "--provider", name, "--key-env", "MY_KEY",
                                   "--skip-self-test")
            self.assertEqual(code, 0, self.err)
            spec = self.provider_cfg()["providers"][name]
            self.assertEqual(self.worker_models(spec), models)
            self.assertEqual(self.pm_models(), models)
            self.assertNotIn("auto", models.values())

    def test_a_given_model_serves_every_tier_and_survives_a_re_run(self):
        wanted = dict.fromkeys(setup.TIERS, "gpt-x")
        self.assertEqual(self.unattended("byok", "--model", "gpt-x"), 0, self.err)
        self.assertEqual(self.pm_models(), wanted)
        self.assertEqual(self.unattended("byok"), 0, self.err)
        self.assertEqual(self.provider_cfg()["providers"]["openai"]["models"], wanted)
        self.assertEqual(self.pm_models(), wanted)
        self.assertIn("already wired", self.out)

    def test_a_typed_id_replaces_the_defaults(self):
        code = self.setup_run("--skip-self-test", "--engine", "byok", "--provider", "openai",
                              interactive=True, keys=[KEY], answers=["yes", "", "typed-id"])
        self.assertEqual(code, 0, self.err)
        self.assertEqual(self.pm_models(), dict.fromkeys(setup.TIERS, "typed-id"))

    def test_auto_or_no_model_stops_before_any_write(self):
        os.environ["MY_KEY"] = KEY
        before = snapshot(self.base)
        for extra in (["--provider", "openai", "--model", "auto"],
                      ["--provider", "anthropic", "--model", "auto"],
                      ["--provider", "openrouter", "--model", "auto"],
                      ["--provider", "other", "--base-url", "https://x.example.com/v1"]):
            self.assertEqual(self.unattended("byok", "--key-env", "MY_KEY", *extra), 1, extra)
            self.assertIn("model", self.err)
            self.assertEqual(snapshot(self.base), before, extra)

    def test_the_live_model_list_is_reported(self):
        self.healthy = {"ok": True, "models": ["gpt-x"], "error": None}
        self.assertEqual(self.unattended("byok", "--model", "gpt-x"), 0, self.err)
        self.assertIn("listed by the provider", self.out)
        self.assertEqual(self.unattended("byok", "--model", "gpt-gone"), 0, self.err)
        self.assertIn("does not list gpt-gone", self.out)
        self.healthy = {"ok": False, "models": [], "error": "HTTP 401"}
        self.assertEqual(self.unattended("byok"), 0, self.err)
        self.assertIn("could not check the model ids", self.out)
        self.assertNotIn(KEY, self.out + self.err)


class TestMachineEntry(Base):
    def test_the_stored_key_reaches_a_launch_on_both_paths(self):
        """credentials.env is read only for an endpoint the machine's own
        providers.yaml declares."""
        carry = {"provider_env": {"key": "K", "base_url": "U"}, "_name": "opencode"}
        for engine, name in (("free", "freellmapi"), ("byok", "openai")):
            self.assertEqual(self.unattended(engine, "--skip-self-test"), 0, self.err)
            spec = {**self.provider_cfg()["providers"][name], "_name": name}
            env, _ = providers.worker_env(spec, carry, environ={})
            self.assertEqual(env["K"], KEY, engine)


class TestOnboard(Base):
    """`company init` is the real one, run in a temp git repo; the rest of
    `company onboard` (baseline, doctor) is not what is under test."""

    def setUp(self):
        super().setUp()
        self.git_path = os.pathsep.join([str(self.bin), os.defpath])
        self.repo = self.base / "repo"
        self.repo.mkdir()
        for args in (["init", "-q"],
                     ["commit", "-qm", "init", "--allow-empty"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost",
                            "-c", "commit.gpgsign=false", *args], cwd=self.repo, check=True,
                           env={**os.environ, "PATH": self.git_path})
        self.company = self.repo / ".company"
        self.onboard_exit = 0

    def fake_run(self, argv, **kwargs):
        """`company onboard` is init, then (--keep-engine) the real removal of
        the default copies: baseline and doctor are not what is under test,
        and test_onboard.py runs the whole verb."""
        if argv[1] != "onboard":
            return super().fake_run(argv, **kwargs)
        self.calls.append(list(argv))
        subprocess.run([sys.executable, str(ROOT / "tools" / "company" / "cli.py"), "init"],
                       cwd=kwargs["cwd"], check=True, capture_output=True,
                       env={**os.environ, "PATH": self.git_path})
        if argv[2:] == ["--keep-engine"]:
            onboard_verb.keep_engine(Path(kwargs["cwd"]) / ".company" / "config")
        return subprocess.CompletedProcess(argv, self.onboard_exit)

    def onboard(self, *args):
        with contextlib.chdir(self.repo), mock.patch.dict(os.environ, PATH=self.git_path):
            return self.setup_run("--onboard", *args)

    def chosen(self):
        return (harness.load_config(self.company)["default"],
                providers.resolve(providers.load_config(self.company), "company-pm")["_name"])

    def test_after_onboard_the_pm_and_workers_use_what_setup_chose(self):
        self.assertEqual(self.unattended("byok", "--skip-self-test"), 0, self.err)
        self.assertIn(f"{ROOT / 'install.sh'} --onboard\n  company pm", self.out)
        self.assertIn("company          opens the app: press o to set this repo up, p to "
                      "start the PM", self.out)
        # What a bare `company onboard` leaves behind: the defaults win.
        with contextlib.chdir(self.repo):
            self.fake_run(["company", "onboard"], cwd=self.repo)
        self.assertEqual(self.chosen(), ("claude", "native"))

        self.calls.clear()
        self.assertEqual(self.onboard(), 0, self.err)
        # one place does the removal: the verb, which this runs
        self.assertEqual(self.calls, [[str(ROOT / "bin" / "company"), "onboard", "--keep-engine"]])
        for name in onboard_verb.MACHINE_CHOICE_FILES:
            self.assertFalse((self.company / "config" / name).exists(), name)
        self.assertTrue((self.company / "config" / "staffing.yaml").exists())
        self.assertEqual(self.chosen(), ("opencode", "openai"))
        argv, env, _ = pm.build("opencode", self.company)
        self.assertEqual(argv[0], "opencode")
        self.assertEqual(env["COMPANY_PROVIDER_KEY"], KEY)

    def test_an_edited_copy_is_kept_and_named(self):
        self.assertEqual(self.unattended("codex", "--skip-self-test"), 0, self.err)
        path = self.company / "config" / "harness.yaml"
        path.parent.mkdir(parents=True)
        mine = (ROOT / "config" / "harness.yaml").read_bytes() + b"# mine\n"
        path.write_bytes(mine)
        self.onboard_exit = 3
        self.assertEqual(self.onboard(), 3)
        self.assertEqual(path.read_bytes(), mine)
        self.assertIn(f"kept {path.resolve()}", self.out)
        self.assertFalse((path.parent / "providers.yaml").exists())

    def test_dry_run_writes_nothing(self):
        before = snapshot(self.repo)
        self.assertEqual(self.onboard("--dry-run"), 0, self.err)
        self.assertEqual(snapshot(self.repo), before)
        self.assertEqual(self.calls, [])


class TestEngineCliMissing(Base):
    def setUp(self):
        super().setUp()
        (self.bin / "opencode").unlink()
        self.stub("sh")
        self.patch(mock.patch.object(
            sys.modules.get("engines.opencode") or __import__("engines.opencode").opencode,
            "detect", return_value={"installed": False, "path": None, "version": None}))

    def installs(self):
        return [c for c in self.calls if c[0] in ("sh", "npm") and "opencode" in " ".join(c)]

    def test_shown_with_source_and_not_run_without_yes(self):
        self.assertEqual(self.unattended("byok", "--skip-self-test"), 0, self.err)
        self.assertIn("https://opencode.ai/docs/", self.out)
        self.assertIn("curl -fsSL https://opencode.ai/install", self.out)
        self.assertEqual(self.installs(), [])

    def test_yes_runs_one_way(self):
        self.assertEqual(self.unattended("byok", "--skip-self-test", "--yes"), 0, self.err)
        self.assertEqual(len(self.installs()), 1)

    def test_typed_n_then_y_runs_the_second(self):
        code = self.setup_run("--engine", "byok", "--provider", "openai", "--skip-self-test",
                              "--max-classification", "INTERNAL", interactive=True,
                              answers=["yes", "n", "y", ""], keys=[KEY])
        self.assertEqual(code, 0, self.err)
        self.assertEqual(self.installs(), [["npm", "install", "-g", "opencode-ai"]])


class TestTerms(Base):
    def assert_nothing_written(self, before):
        self.assertEqual(snapshot(self.base), before)
        self.assertEqual(self.calls, [])
        self.install.assert_not_called()

    def test_without_accept_terms_a_non_interactive_run_writes_nothing(self):
        for engine in setup.CHOICES:
            before = snapshot(self.base)
            self.assertEqual(self.setup_run("--engine", engine, "--yes"), 1)
            self.assertIn("--accept-terms", self.err)
            self.assert_nothing_written(before)

    def test_any_answer_but_yes_writes_nothing(self):
        for answer in ("y", "YES", "Yes", " yes", "yes ", "", "no"):
            before = snapshot(self.base)
            self.assertEqual(self.setup_run("--engine", "claude", interactive=True,
                                            answers=[answer]), 1, answer)
            self.assert_nothing_written(before)
        self.assertEqual(self.setup_run("--engine", "claude", interactive=True), 1)
        self.assert_nothing_written(before)

    def test_terms_ack_records_the_name_read_from_license(self):
        license_path = self.base / "LICENSE"
        license_path.write_text("# Temp Licence 9.9\n\nbody\n")
        self.patch(mock.patch.object(setup, "LICENSE_PATH", license_path))
        self.assertEqual(self.unattended("codex", "--skip-self-test"), 0, self.err)
        ack = machine.load()["terms_ack"]
        self.assertEqual(ack["license_name"], "Temp Licence 9.9")
        text = setup.terms_text()
        self.assertIn("Temp Licence 9.9", text)
        self.assertIn(text, self.out)
        self.assertEqual(ack["text_sha256"], hashlib.sha256(text.encode()).hexdigest())
        self.assertRegex(ack["date"], r"^\d{4}-\d\d-\d\d$")

    def test_license_without_title_stops_setup_naming_the_file(self):
        license_path = self.base / "LICENSE"
        license_path.write_text("no title\n")
        self.patch(mock.patch.object(setup, "LICENSE_PATH", license_path))
        before = snapshot(self.base)
        self.assertEqual(self.unattended("codex"), 1)
        self.assertIn(str(license_path), self.err)
        self.assert_nothing_written(before)

    def test_missing_answers_stop_before_any_write(self):
        before = snapshot(self.base)
        for args in (["--engine", "byok"], ["--engine", "byok", "--provider", "openai"],
                     ["--engine", "byok", "--provider", "other"], ["--engine", "free"],
                     ["--engine", "free", "--key-env", "NOT_SET_ANYWHERE"]):
            self.assertEqual(self.setup_run("--accept-terms", *args), 1, args)
            self.assert_nothing_written(before)


class TestPrereqFailure(Base):
    def test_every_fix_listed_and_nothing_written(self):
        before = snapshot(self.base)
        bad = self.info(node_problems=["node not found: fix-node"], python=(3, 9, 6),
                        tomllib=False)
        self.assertEqual(self.unattended("free", "--yes", info=bad), 1)
        for fix in ("fix-node", "run ./install.sh"):
            self.assertIn(fix, self.out)
        self.assertIn("Nothing was changed", self.err)
        self.assertEqual(snapshot(self.base), before)
        self.assertEqual(self.calls, [])
        self.install.assert_not_called()

    def test_missing_system_packages_stop_with_the_one_command_and_write_nothing(self):
        before = snapshot(self.base)
        bad = self.info(platform="linux", distro="debian", manager="apt", sandbox="none",
                        tools={"git": None, "bwrap": None})
        self.assertEqual(self.unattended("free", "--yes", info=bad), 1)
        self.assertIn("sudo apt install -y git bubblewrap", self.out)
        self.assertIn("Nothing was changed", self.err)
        self.assertEqual(snapshot(self.base), before)
        self.assertEqual(self.calls, [])
        self.install.assert_not_called()


class TestRepeatAndDryRun(Base):
    def test_second_run_changes_nothing(self):
        for engine in setup.CHOICES:
            self.assertEqual(self.unattended(engine, "--yes", "--skip-self-test"), 0, self.err)
            first = snapshot(self.base)
            self.assertEqual(self.unattended(engine, "--yes", "--skip-self-test"), 0, self.err)
            self.assertEqual(snapshot(self.base), first, engine)

    def test_a_healthy_gateway_keeps_its_stored_key_unasked(self):
        self.assertEqual(self.unattended("free", "--skip-self-test"), 0, self.err)
        code = self.setup_run("--skip-self-test", "--engine", "free", interactive=True,
                              answers=["yes", "n"])
        self.assertEqual(code, 0, self.err)
        self.assertIn("keeping the unified key", self.out)

    def test_dry_run_leaves_both_homes_byte_identical(self):
        (self.home / ".zshrc").write_text("# mine\n")
        # The real `opencode --version` writes into HOME: a dry run runs none.
        for name in ("claude", "opencode", "codex", "agy"):
            (self.bin / name).write_text(f'#!/bin/sh\n: > "$HOME/ran-{name}"\n')
        for engine in setup.CHOICES:
            for interactive in (False, True):
                before = snapshot(self.base)
                code = self.setup_run("--dry-run", "--yes", "--engine", engine,
                                      interactive=interactive, answers=["", ""])
                self.assertEqual(code, 0, (engine, self.err))
                self.assertEqual(snapshot(self.base), before, engine)
                self.assertEqual(self.calls, [], engine)
                self.install.assert_not_called()
                self.assertIn("would", self.out)
                self.assertIn("nothing was written", self.out)

    def test_dry_run_over_an_existing_setup_writes_nothing(self):
        self.assertEqual(self.unattended("byok", "--skip-self-test"), 0, self.err)
        before = snapshot(self.base)
        self.assertEqual(self.setup_run("--dry-run", "--engine", "claude"), 0, self.err)
        self.assertEqual(snapshot(self.base), before)
        self.assertIn("would change the default provider", self.out)

    def test_unknown_shell_prints_the_line(self):
        os.environ["SHELL"] = "/usr/bin/fish"
        self.assertEqual(self.unattended("agy", "--skip-self-test"), 0, self.err)
        self.assertIn("add this line yourself", self.out)
        self.assertEqual(list(self.home.iterdir()), [])


class TestNoKeyLeftBehind(Base):
    def test_only_credentials_env_holds_a_key(self):
        for engine in ("free", "byok"):
            self.assertEqual(self.unattended(engine, "--yes"), 0, self.err)
            self.assertNotIn(KEY, self.out + self.err)
        credentials = self.chome / "credentials.env"
        self.assertEqual(stat.S_IMODE(credentials.stat().st_mode), 0o600)
        self.assertIn(KEY, credentials.read_text())
        for path in self.base.rglob("*"):
            if path.is_file() and path != credentials:
                self.assertNotIn(KEY.encode(), path.read_bytes(), path)
        for path in (self.chome / "config").rglob("*"):
            self.assertFalse(providers._looks_like_key(path.read_text()), path)
        tracked = subprocess.run(
            [shutil.which("git", path=os.defpath), "-C", str(ROOT), "ls-files", "-z",
             "--cached", "--others", "--exclude-standard"],
            capture_output=True, check=True).stdout.split(b"\0")
        for name in filter(None, tracked):
            path = ROOT / os.fsdecode(name)
            if path.is_file():
                self.assertNotIn(KEY.encode(), path.read_bytes(), path)


class TestShellScripts(Base):
    BASH = shutil.which("bash")

    def real_path(self, *extra):
        return os.pathsep.join([*map(str, extra), "/usr/bin", "/bin"])

    def test_install_sh_hands_its_arguments_to_setup_py(self):
        log = self.base / "args"
        (self.bin / "python3").write_text(
            f'#!/bin/sh\n[ "$1" = -c ] && exit 0\nprintf "%s\\n" "$@" > "{log}"\n')
        (self.bin / "python3").chmod(0o755)
        subprocess.run([self.BASH, str(ROOT / "install.sh"), "--engine", "codex", "a b"],
                       env={"PATH": self.real_path(self.bin)}, check=True)
        self.assertEqual(log.read_text().splitlines(),
                         [str(ROOT / "tools" / "install" / "setup.py"), "--engine", "codex",
                          "a b"])

    def test_install_sh_refuses_an_old_python_with_the_install_line(self):
        (self.bin / "python3").write_text("#!/bin/sh\nexit 1\n")
        (self.bin / "python3").chmod(0o755)
        r = subprocess.run([self.BASH, str(ROOT / "install.sh")], capture_output=True,
                           text=True, env={"PATH": self.real_path(self.bin)})
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, r"(python\.org|apt install python|dnf install python)")

    def origin(self) -> Path:
        repo = self.base / "origin"
        repo.mkdir()
        (repo / "install.sh").write_text('#!/bin/sh\nprintf "ran %s\\n" "$*"\n')
        (repo / "install.sh").chmod(0o755)
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "init"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost",
                            "-c", "commit.gpgsign=false", *args], cwd=repo, check=True,
                           env={"PATH": self.real_path(), "HOME": str(self.home)})
        return repo

    def get(self, repo, target, *args):
        return subprocess.run(
            [self.BASH, str(ROOT / "get.sh"), *args], capture_output=True, text=True,
            # A session of its own has no /dev/tty to reattach to.
            start_new_session=True, stdin=subprocess.DEVNULL,
            env={"PATH": self.real_path(Path(sys.executable).parent), "HOME": str(self.home),
                 "COMPANY_OS_REPO": str(repo), "COMPANY_OS_DIR": str(target)})

    def test_get_sh_clones_then_pulls_and_passes_arguments(self):
        repo, target = self.origin(), self.base / "checkout"
        for _ in range(2):
            r = self.get(repo, target, "--dry-run", "--engine", "free")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("ran --dry-run --engine free", r.stdout)

    def test_get_sh_refuses_a_directory_that_is_not_a_checkout(self):
        repo, target = self.origin(), self.base / "mine"
        target.mkdir()
        (target / "keep").write_text("x")
        before = snapshot(target)
        r = self.get(repo, target)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a git checkout", r.stderr)
        self.assertEqual(snapshot(target), before)


if __name__ == "__main__":
    unittest.main()
