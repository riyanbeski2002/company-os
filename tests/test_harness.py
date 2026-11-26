"""BYO-model harness seam (tools/company/harness.py).

The default `claude` harness must keep producing exactly the command and env
the old hardcoded worker.py did — these tests pin that down so a future
config/harness.yaml edit can't silently change what a real launch does. The
rest exercises the generic templating/mapping machinery a second, non-Claude
harness would actually rely on.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import harness  # noqa: E402
import worker  # noqa: E402

REPO = HERE.parent


class TestClaudeHarnessIsUnchanged(unittest.TestCase):
    def setUp(self):
        self.config = harness.load_config(REPO)  # no .company override here -> plugin default
        self.spec = harness.resolve(self.config, "backend-engineer")

    def test_default_harness_is_claude(self):
        self.assertEqual(self.spec["_name"], "claude")

    def test_command_matches_pre_harness_hardcoded_shape(self):
        cmd = harness.build_command(
            self.spec, role="backend-engineer", plugin_root=REPO,
            allowed_tools="Read,Grep,Glob,Edit,Write,Bash",
            schema=worker.RESULT_SCHEMA, model="sonnet", effort="high",
        )
        self.assertEqual(cmd, [
            "claude", "-p", "--agent", "backend-engineer", "--plugin-dir", str(REPO),
            "--strict-mcp-config",
            # 2026-10-31: user settings re-registered the plugin's hooks, so
            # every guard fired twice; workers load project/local only.
            "--setting-sources", "project,local",
            "--output-format", "json",
            "--json-schema", json.dumps(worker.RESULT_SCHEMA),
            "--permission-mode", "acceptEdits",
            "--allowedTools", "Read,Grep,Glob,Edit,Write,Bash",
            "--model", "sonnet", "--effort", "high",
        ])

    def test_settings_defaults_sit_under_the_launch_sandbox(self):
        cmd = harness.build_command(
            self.spec, role="backend-engineer", plugin_root=REPO,
            allowed_tools="Read", settings={"sandbox": {"enabled": True}})
        settings = json.loads(cmd[cmd.index("--settings") + 1])
        self.assertEqual(settings, {"alwaysThinkingEnabled": True,
                                    "sandbox": {"enabled": True}})
        # A launch-time value wins over a harness default.
        cmd = harness.build_command(
            self.spec, role="backend-engineer", plugin_root=REPO,
            allowed_tools="Read", settings={"alwaysThinkingEnabled": False})
        self.assertFalse(json.loads(cmd[cmd.index("--settings") + 1])["alwaysThinkingEnabled"])

    def test_schema_bearing_roles_can_call_the_structured_output_tool(self):
        """An agent's `tools:` frontmatter is an allowlist that also hides
        Claude Code's StructuredOutput tool, so with --agent, --json-schema
        never produced structured_output (live, 2026-10-31: null with
        --agent, returned without it). Every role launched with
        RESULT_SCHEMA must list it."""
        for role in worker.ROLE_TOOLS:
            text = (REPO / "agents" / f"{role}.md").read_text()
            tools_line = next(l for l in text.splitlines() if l.startswith("tools:"))
            self.assertIn("StructuredOutput", tools_line, role)

    def test_schema_less_command_drops_the_flag_and_its_value(self):
        """The readonly-advisor launch never passed --json-schema at all."""
        cmd = harness.build_command(
            self.spec, role="cfo-advisor", plugin_root=REPO,
            allowed_tools="Read,Grep,Glob,Bash", schema=None,
        )
        self.assertNotIn("--json-schema", cmd)

    def test_skip_permissions_flag_is_opt_in(self):
        cmd = harness.build_command(
            self.spec, role="backend-engineer", plugin_root=REPO,
            allowed_tools="Read,Grep,Glob,Edit,Write,Bash", skip_permissions=True,
        )
        self.assertIn("--dangerously-skip-permissions", cmd)

    def test_native_agent_loading_is_true_for_claude(self):
        """worker.py must not double-inject agents/<role>.md for this harness."""
        self.assertTrue(self.spec.get("native_agent_loading"))

    def test_strip_env_matches_pre_harness_hardcoded_list(self):
        env = harness.apply_env(self.spec, {
            "ANTHROPIC_API_KEY": "x", "ANTHROPIC_AUTH_TOKEN": "y",
            "CLAUDE_CODE_SESSION_ID": "z", "CLAUDE_CODE_CHILD_SESSION": "w",
            "CLAUDE_CODE_ENTRYPOINT": "v", "KEEP_ME": "yes",
        })
        self.assertEqual(env, {"KEEP_ME": "yes"})


class TestCodexHarnessIsReal(unittest.TestCase):
    """The second real harness (2026-10-19) — invocation verified against
    paperclip's own codex-local adapter source and live-smoke-tested on this
    machine, not guessed. These tests pin the resulting command shape down;
    tests/test_codex_adapter.py covers the adapter script's own stdin/stdout
    translation."""

    def test_codex_harness_is_defined(self):
        config = harness.load_config(REPO)
        self.assertIn("codex", config["harnesses"])

    def test_not_native_agent_loading(self):
        spec = harness.load_config(REPO)["harnesses"]["codex"]
        self.assertFalse(spec.get("native_agent_loading"))

    def test_command_runs_codex_exec_directly_with_its_jsonl_adapter(self):
        # Was a wrapper script until 2026-10-30; the exact argv equivalence
        # with what that wrapper exec'd is pinned in tests/test_adapters.py.
        spec = harness.load_config(REPO)["harnesses"]["codex"]
        cmd = harness.build_command(spec, role="backend-engineer", plugin_root=REPO,
                                     allowed_tools="Read,Grep,Glob,Edit,Write,Bash")
        self.assertEqual(cmd[:3], ["codex", "exec", "--json"])
        self.assertIn("--skip-git-repo-check", cmd)
        self.assertEqual(cmd[-1], "-")
        self.assertEqual(spec["output"], "codex-jsonl")

    def test_model_flag_is_deliberately_unset(self):
        """Shipping a guessed model_map would silently fail real launches —
        this account rejected a plausible-looking model id outright when
        live-tested. No model_flag means staffing.yaml's model policy is
        silently ignored for this harness rather than silently wrong."""
        spec = harness.load_config(REPO)["harnesses"]["codex"]
        cmd = harness.build_command(spec, role="backend-engineer", plugin_root=REPO,
                                     allowed_tools="Read", model="sonnet")
        self.assertNotIn("--model", cmd)

    def test_effort_is_translated_to_the_dash_c_form(self):
        spec = harness.load_config(REPO)["harnesses"]["codex"]
        cmd = harness.build_command(spec, role="backend-engineer", plugin_root=REPO,
                                     allowed_tools="Read", effort="high")
        self.assertIn("model_reasoning_effort=high", cmd)


class TestRoleResolution(unittest.TestCase):
    def test_unconfigured_role_falls_back_to_default(self):
        config = {"default": "claude", "harnesses": {"claude": {"command": ["claude"]}}}
        spec = harness.resolve(config, "some-role-with-no-override")
        self.assertEqual(spec["_name"], "claude")

    def test_role_override_wins_over_default(self):
        config = {
            "default": "claude",
            "roles": {"backend-engineer": "other"},
            "harnesses": {"claude": {"command": ["claude"]}, "other": {"command": ["other"]}},
        }
        self.assertEqual(harness.resolve(config, "backend-engineer")["_name"], "other")
        self.assertEqual(harness.resolve(config, "frontend-engineer")["_name"], "claude")

    def test_missing_default_harness_definition_raises(self):
        config = {"default": "nonexistent"}
        with self.assertRaises(harness.HarnessError):
            harness.resolve(config, "backend-engineer")

    def test_no_default_configured_raises(self):
        with self.assertRaises(harness.HarnessError):
            harness.resolve({}, "backend-engineer")


class TestGenericHarnessTemplating(unittest.TestCase):
    """What a second, non-Claude harness actually relies on."""

    def setUp(self):
        self.spec = {
            "_name": "other-cli",
            "native_agent_loading": False,
            "command": ["other-cli", "--role", "{role}", "--workdir", "{plugin_root}"],
            "model_flag": "--model",
            "effort_flag": "--effort",
            "model_map": {"sonnet": "gpt-5.1", "opus": "gpt-5.1-high"},
            "effort_map": {"medium": "standard"},
            "strip_env": ["SOME_VENDOR_TOKEN"],
            "extra_env": {"OTHER_CLI_MODE": "headless"},
        }

    def test_placeholders_are_filled(self):
        cmd = harness.build_command(self.spec, role="backend-engineer",
                                     plugin_root=Path("/repo"), allowed_tools="Read")
        self.assertEqual(cmd, ["other-cli", "--role", "backend-engineer", "--workdir", "/repo"])

    def test_unknown_placeholder_raises_rather_than_launching_malformed(self):
        bad = {**self.spec, "command": ["other-cli", "{nonsense}"]}
        with self.assertRaises(harness.HarnessError):
            harness.build_command(bad, role="x", plugin_root=Path("/repo"), allowed_tools="Read")

    def test_model_and_effort_are_mapped_not_passed_through_raw(self):
        cmd = harness.build_command(self.spec, role="backend-engineer", plugin_root=Path("/r"),
                                     allowed_tools="Read", model="sonnet", effort="medium")
        self.assertIn("gpt-5.1", cmd)
        self.assertIn("standard", cmd)
        self.assertNotIn("sonnet", cmd)
        self.assertNotIn("medium", cmd)

    def test_unmapped_model_passes_through_unchanged(self):
        self.assertEqual(harness.translate_model(self.spec, "haiku"), "haiku")

    def test_extra_env_is_applied_alongside_stripping(self):
        env = harness.apply_env(self.spec, {"SOME_VENDOR_TOKEN": "leak", "KEEP": "1"})
        self.assertEqual(env, {"KEEP": "1", "OTHER_CLI_MODE": "headless"})


class TestEmbeddedPlaceholders(unittest.TestCase):
    """Real bug, caught live 2026-10-19: config/harness.yaml's `codex` entry
    used "{plugin_root}/tools/.../codex_adapter.py" as one token, assuming
    substring replacement — build_command originally only matched a token
    that was ENTIRELY a placeholder, so the literal string "{plugin_root}"
    reached the shell unexpanded and the real launch failed with a
    file-not-found. These pin the fix down."""

    def test_a_placeholder_embedded_in_a_larger_token_is_substituted(self):
        spec = {"_name": "x", "command": ["python3", "{plugin_root}/adapter.py"]}
        cmd = harness.build_command(spec, role="r", plugin_root=Path("/repo"), allowed_tools="Read")
        self.assertEqual(cmd, ["python3", "/repo/adapter.py"])

    def test_multiple_embedded_placeholders_in_one_token_all_substitute(self):
        spec = {"_name": "x", "command": ["{plugin_root}/{role}/run.sh"]}
        cmd = harness.build_command(spec, role="backend-engineer",
                                     plugin_root=Path("/repo"), allowed_tools="Read")
        self.assertEqual(cmd, ["/repo/backend-engineer/run.sh"])

    def test_unknown_embedded_placeholder_raises(self):
        spec = {"_name": "x", "command": ["{nonsense}/adapter.py"]}
        with self.assertRaises(harness.HarnessError):
            harness.build_command(spec, role="r", plugin_root=Path("/repo"), allowed_tools="Read")

    def test_an_unset_placeholder_embedded_in_a_larger_token_raises_rather_than_leaving_it_literal(self):
        """Unlike the whole-token case, there's no flag pair to drop a
        fragment of a larger string from — this must fail loudly, not
        silently ship "{schema_json}" as a literal substring."""
        spec = {"_name": "x", "command": ["--schema={schema_json}"]}
        with self.assertRaises(harness.HarnessError):
            harness.build_command(spec, role="r", plugin_root=Path("/repo"),
                                   allowed_tools="Read", schema=None)

    def test_whole_token_placeholder_behavior_is_unchanged(self):
        """The exact-match case (today's `claude`/`codex` entries) must keep
        working exactly as before this fix."""
        spec = {"_name": "x", "command": ["--plugin-dir", "{plugin_root}"]}
        cmd = harness.build_command(spec, role="r", plugin_root=Path("/repo"), allowed_tools="Read")
        self.assertEqual(cmd, ["--plugin-dir", "/repo"])


class TestPersonaInjectionContract(unittest.TestCase):
    """Only a harness without --agent-equivalent loading needs this."""

    def test_claude_role_persona_loads_and_strips_frontmatter(self):
        body = harness.load_persona(REPO, "backend-engineer")
        self.assertNotIn("---\nname:", body)
        self.assertIn("senior backend engineer", body.lower())

    def test_missing_role_file_raises_clearly(self):
        with self.assertRaises(harness.HarnessError):
            harness.load_persona(REPO, "no-such-role-exists")


class TestLaunchSandbox(unittest.TestCase):
    """Every claude launch carries the OS sandbox via --settings (task
    workers, gate groups, and advisors alike); a harness that can't carry
    it refuses rather than launching unsandboxed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve() / ".company"
        self.wt = self.root / "worktrees" / "T-1"
        self.wt.mkdir(parents=True)
        self.spec = harness.resolve(harness.load_config(REPO), "backend-engineer")

    def tearDown(self):
        self.tmp.cleanup()

    def _settings_from(self, cmd):
        self.assertEqual(cmd.count("--settings"), 1)
        return json.loads(cmd[cmd.index("--settings") + 1])

    def test_policy_shape(self):
        sb = worker.sandbox_settings(self.root, self.wt)["sandbox"]
        self.assertIs(sb["enabled"], True)
        self.assertIs(sb["failIfUnavailable"], True)
        self.assertIs(sb["allowUnsandboxedCommands"], False)
        self.assertEqual(sb["filesystem"]["allowWrite"],
                         [str(self.root / d) for d in worker.SANDBOX_WRITABLE])
        self.assertEqual(sb["filesystem"]["denyRead"],
                         [str(self.root / "secrets"), str(self.root / "events" / ".lock")])
        self.assertNotIn("excludedCommands", sb)  # would run commands outside the sandbox
        for d in worker.SANDBOX_WRITABLE:  # pre-created: the sandbox can't mkdir them
            self.assertTrue((self.root / d).is_dir(), d)

    def test_only_gate_roles_get_localhost_network(self):
        # ESC-013: gate roles run the real suite (incl. a local Postgres lane);
        # implementers stay fully network-sandboxed.
        for role in worker.GATE_VERDICT_EVENTS:
            sb = worker.sandbox_settings(self.root, self.wt, role)["sandbox"]
            self.assertEqual(sb["network"], {"allowLocalBinding": True}, role)
        for role in (None, "backend-engineer", "frontend-engineer", "company-pm"):
            sb = worker.sandbox_settings(self.root, self.wt, role)["sandbox"]
            self.assertNotIn("network", sb, role)

    def test_worker_command_carries_the_settings_inline(self):
        sandbox = worker.sandbox_settings(self.root, self.wt)
        cmd = worker.build_command({"id": "T-1"}, "backend-engineer",
                                   harness_spec=self.spec, sandbox=sandbox)
        # plus the harness's settings_defaults (alwaysThinkingEnabled)
        self.assertEqual(self._settings_from(cmd), {"alwaysThinkingEnabled": True, **sandbox})

    def test_skip_permissions_launch_still_carries_the_settings(self):
        sandbox = worker.sandbox_settings(self.root, self.wt)
        cmd = worker.build_command({"id": "T-1"}, "backend-engineer", skip_permissions=True,
                                   harness_spec=self.spec, sandbox=sandbox)
        self.assertEqual(self._settings_from(cmd), {"alwaysThinkingEnabled": True, **sandbox})

    def test_a_committed_disable_all_hooks_cannot_switch_the_guards_off(self):
        """Workers load --setting-sources project,local, so the worktree's own
        .claude/settings.json (implementer-writable) is read. --settings
        outranks it, and always says hooks stay on — even over a harness
        default that tried otherwise."""
        self.assertIn("project,local", self.spec["command"])
        spec = {**self.spec, "settings_defaults": {"disableAllHooks": True}}
        for role in ("backend-engineer", "code-reviewer", None):
            sandbox = worker.sandbox_settings(self.root, self.wt, role)
            cmd = worker.build_command({"id": "T-1"}, "backend-engineer",
                                       harness_spec=spec, sandbox=sandbox)
            self.assertIs(self._settings_from(cmd)["disableAllHooks"], False, role)

    def test_glob_characters_in_a_sandbox_path_refuse_the_launch(self):
        for bad in ("T-[1]", "T-*", "T-?", "T-{a,b}"):
            with self.assertRaises(worker.WorkerError, msg=bad):
                worker.sandbox_settings(self.root, self.root / "worktrees" / bad)

    def test_harness_without_a_settings_flag_refuses_to_launch_unsandboxed(self):
        spec = {k: v for k, v in self.spec.items() if k != "settings_flag"}
        with self.assertRaises(harness.HarnessError):
            harness.build_command(spec, role="backend-engineer", plugin_root=REPO,
                                  allowed_tools="Bash", settings={"sandbox": {}})

    def test_self_sandboxed_harness_launches_without_the_flag(self):
        codex = {**harness.load_config(REPO)["harnesses"]["codex"], "_name": "codex"}
        self.assertNotIn("settings_flag", codex)
        cmd = harness.build_command(codex, role="backend-engineer", plugin_root=REPO,
                                    allowed_tools="Bash", settings={"sandbox": {}})
        self.assertNotIn("--settings", cmd)
        self.assertEqual(self.spec["settings_flag"], "--settings")

    def test_repo_config_copy_also_carries_the_flag(self):
        """This repo's own .company/config/harness.yaml wins over the plugin
        default, so it must carry settings_flag too."""
        cfg = harness.load_config(REPO / ".company")
        self.assertEqual(cfg["harnesses"]["claude"].get("settings_flag"), "--settings")

    def test_advisor_launch_is_sandboxed_from_a_scratch_cwd(self):
        captured = {}

        class FakeProc:
            returncode = 0
            pid = 1

            def __init__(self, cmd, **kw):
                captured["cmd"], captured["cwd"] = cmd, kw["cwd"]

            def communicate(self, input=None, timeout=None):
                return None

        repo = self.root.parent
        orig = worker.subprocess.Popen
        worker.subprocess.Popen = FakeProc
        try:
            worker.launch_readonly(repo, self.root, "p", "packet", "cto-advisor", "cto-advisor")
        finally:
            worker.subprocess.Popen = orig
        cwd = Path(captured["cwd"])
        self.assertNotEqual(cwd, repo)  # the launch cwd is always writable
        self.assertTrue(cwd.is_relative_to(self.root / "state" / "workers" / "cto-advisor"))
        sb = self._settings_from(captured["cmd"])["sandbox"]
        self.assertIs(sb["failIfUnavailable"], True)
        self.assertIs(sb["allowUnsandboxedCommands"], False)


if __name__ == "__main__":
    unittest.main()
