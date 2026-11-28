"""TA-07: tools/install/engines. HOME, CLAUDE_CONFIG_DIR, CODEX_HOME and
COMPANY_HOME are temp dirs and the CLIs are stub scripts on a temp PATH; nothing
here touches the real ~/.claude, ~/.codex or ~/.config/opencode."""

import fnmatch
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools" / "install"))
sys.path.insert(0, str(ROOT / "tools" / "company"))

import authority  # noqa: E402
import engines  # noqa: E402
from engines import agy, claude, codex, opencode  # noqa: E402
import harness  # noqa: E402
import opencode_config  # noqa: E402
import providers  # noqa: E402

PERSONA = "---\nname: company-pm\n---\n\nYou run the company.\n"
GATEWAY = {"freellmapi": {"auth": "env", "key_ref": "FREELLMAPI_API_KEY", "trust": "third_party",
                          "free_tier": True, "base_url": "http://127.0.0.1:3001/v1"}}


def write_stub(directory: Path, name: str, version: str) -> None:
    path = directory / name
    path.write_text(f'#!/bin/sh\necho "{name} {version}"\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(os.path.realpath(tmp.name))
        self.home = base / "home"
        self.claude_dir = base / "claude-config"
        self.codex_dir = base / "codex-home"
        self.machine_home = base / "chome"
        self.bin = base / "bin"
        self.plugin = base / "plugin"
        for d in (self.home, self.bin, self.plugin / "agents", self.plugin / "skills" / "s1"):
            d.mkdir(parents=True)
        (self.plugin / "agents" / "company-pm.md").write_text(PERSONA)
        (self.plugin / "agents" / "other.md").write_text("other\n")
        (self.plugin / "skills" / "s1" / "SKILL.md").write_text("skill\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPANY_", "CLAUDE_", "CODEX_"))}
        env.update(HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.claude_dir),
                   CODEX_HOME=str(self.codex_dir), COMPANY_HOME=str(self.machine_home),
                   PATH=str(self.bin))
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def wire(self, engine, dry_run=False):
        return engines.module(engine).wire(self.plugin, self.home, self.machine_home,
                                           dry_run=dry_run)

    def tree(self, *roots):
        return sorted(str(p) for r in roots for p in Path(r).rglob("*")) if roots else []


class TestTables(Base):
    def test_engines_and_install_commands(self):
        self.assertEqual(engines.ENGINES, ["claude", "opencode", "codex", "agy"])
        self.assertEqual(set(engines.INSTALL_COMMANDS), set(engines.ENGINES))
        for engine, by_platform in engines.INSTALL_COMMANDS.items():
            self.assertEqual(set(by_platform), {"macos", "linux", "wsl2"})
            for platform, entries in by_platform.items():
                self.assertTrue(entries, (engine, platform))
                for description, argv, url in entries:
                    self.assertTrue(description)
                    self.assertTrue(url.startswith("https://"), (engine, platform))
                    self.assertEqual(argv == [], engine == "agy", (engine, platform, argv))
                self.assertEqual(engines.module(engine).install_commands(platform),
                                 engines.commands(engine, platform))
        with self.assertRaises(ValueError):
            engines.commands("claude", "windows")

    def test_detect_reads_the_stub_version(self):
        write_stub(self.bin, "claude", "9.8.7")
        found = claude.detect()
        self.assertEqual((found["installed"], found["version"]), (True, "9.8.7"))
        self.assertEqual(found["path"], str(self.bin / "claude"))
        for module in (opencode, codex, agy):
            self.assertEqual(module.detect(), {"installed": False, "path": None, "version": None})


class TestClaude(Base):
    def expected_settings(self, extra=None):
        root = str(self.plugin)

        def entry(matcher, script):
            return {**({"matcher": matcher} if matcher else {}),
                    "hooks": [{"type": "command", "command": f'python3 "{root}/hooks/{script}"'}]}
        data = {**(extra or {}), "hooks": {
            "PreToolUse": [entry("Write|Edit|NotebookEdit|MultiEdit", "guard_paths.py"),
                           entry("Bash", "protect_branches.py"),
                           entry("Read|Grep", "guard_secrets.py")],
            "SessionEnd": [entry(None, "emit_exit.py")]}}
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    def expected_pointer(self):
        root = str(self.plugin)
        return f"""<!-- company-os:start -->
# Company OS

An organisational layer for delivering work with evidence. Installed at
`{root}`. The `company` CLI is on PATH.

**Use it when** a task is big enough to need more than one worker, needs an
independent review, or touches something risky (auth, permissions, payments,
migrations, secrets). For a one-file change, just do the work.

- Is this repo onboarded? `.company/` exists at the repo root.
- To onboard one: `company onboard` (init + detect + baseline + doctor, stops at the first real failure)
- To run the loop: `claude --agent company-pm`, then give it one outcome.
- Read `{root}/README.md` before the first run on a live repo.

`.company/events/events.jsonl` is the authoritative state; `.company/tasks/*.json`
are a derived view. Never hand-edit either.
<!-- company-os:end -->"""

    def test_fresh_install_then_idempotent(self):
        lines = self.wire("claude")
        self.assertEqual(len(lines), 5, lines)  # 2 agents, 1 skill, hooks, pointer
        for name in ("company-pm.md", "other.md"):
            link = self.claude_dir / "agents" / name
            self.assertEqual(os.readlink(link), str(self.plugin / "agents" / name))
        self.assertEqual(os.readlink(self.claude_dir / "skills" / "s1"),
                         str(self.plugin / "skills" / "s1"))
        self.assertEqual((self.claude_dir / "settings.json").read_text(), self.expected_settings())
        self.assertEqual((self.claude_dir / "CLAUDE.md").read_text(),
                         self.expected_pointer() + "\n")
        self.assertFalse((self.claude_dir / "settings.json.bak-company-os").exists())
        before = self.tree(self.claude_dir)
        self.assertEqual(self.wire("claude"), [])
        self.assertEqual(self.tree(self.claude_dir), before)

    def test_real_files_are_skipped_and_reported(self):
        (self.claude_dir / "agents").mkdir(parents=True)
        (self.claude_dir / "agents" / "other.md").write_text("mine\n")
        (self.claude_dir / "skills").mkdir()
        (self.claude_dir / "skills" / "s1").mkdir()
        lines = self.wire("claude")
        self.assertIn("agents: SKIPPED other.md: a real file is already there", lines)
        self.assertIn("skills: SKIPPED s1: a real directory is already there", lines)
        self.assertEqual((self.claude_dir / "agents" / "other.md").read_text(), "mine\n")
        self.assertFalse((self.claude_dir / "agents" / "other.md").is_symlink())
        self.assertTrue((self.claude_dir / "agents" / "company-pm.md").is_symlink())

    def test_settings_keeps_the_rest_backs_up_and_drops_the_bogus_key(self):
        self.claude_dir.mkdir()
        existing = {"theme": "dark", "pluginDirectories": ["/x"],
                    "hooks": {"SessionEnd": [{"hooks": [{"type": "command", "command": "mine"}]}]}}
        path = self.claude_dir / "settings.json"
        original = json.dumps(existing)
        path.write_text(original)
        lines = self.wire("claude")
        self.assertTrue(any("pluginDirectories" in line for line in lines))
        data = json.loads(path.read_text())
        self.assertNotIn("pluginDirectories", data)
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(len(data["hooks"]["SessionEnd"]), 2)  # theirs kept, ours added
        self.assertEqual(Path(str(path) + ".bak-company-os").read_text(), original)
        self.assertEqual(self.wire("claude"), [])
        self.assertEqual(json.loads(path.read_text()), data)

    def test_pointer_is_replaced_in_place_between_its_markers(self):
        self.claude_dir.mkdir()
        md = self.claude_dir / "CLAUDE.md"
        md.write_text("# mine\n\n<!-- company-os:start -->\nold\n<!-- company-os:end -->\n\ntail\n")
        lines = self.wire("claude")
        self.assertIn("CLAUDE.md: pointer updated", lines)
        self.assertEqual(md.read_text(),
                         "# mine\n\n" + self.expected_pointer() + "\n\ntail\n")
        self.assertNotIn("CLAUDE.md: pointer updated", self.wire("claude"))

    def test_pointer_is_appended_to_existing_text(self):
        self.claude_dir.mkdir()
        md = self.claude_dir / "CLAUDE.md"
        md.write_text("# mine\n\nrules\n")
        self.assertIn("CLAUDE.md: pointer added", self.wire("claude"))
        self.assertEqual(md.read_text(), "# mine\n\nrules\n\n" + self.expected_pointer() + "\n")

    def test_dry_run_reports_and_writes_nothing(self):
        lines = self.wire("claude", dry_run=True)
        self.assertEqual(len(lines), 5)
        self.assertFalse(self.claude_dir.exists())

    def test_default_dir_is_dot_claude_under_home(self):
        del os.environ["CLAUDE_CONFIG_DIR"]
        self.wire("claude")
        self.assertTrue((self.home / ".claude" / "settings.json").exists())


class TestOpencode(Base):
    def register_gateway(self):
        import yaml
        (self.machine_home / "config").mkdir(parents=True)
        (self.machine_home / "config" / "providers.yaml").write_text(
            yaml.safe_dump({"default": "freellmapi", "providers": GATEWAY}))

    def test_writes_only_pm_json_and_is_idempotent(self):
        self.register_gateway()
        before = self.tree(self.home, self.machine_home)
        lines = self.wire("opencode")
        pm_json = self.machine_home / "opencode" / "pm.json"
        self.assertEqual(lines, [f"opencode: wrote {pm_json} (provider freellmapi)"])
        self.assertEqual(sorted(set(self.tree(self.home, self.machine_home)) - set(before)),
                         [str(pm_json.parent), str(pm_json)])
        self.assertFalse((self.home / ".config").exists())
        self.assertEqual(self.wire("opencode"), [])

    def test_content_is_the_rendered_provider_persona_and_pm_permissions(self):
        self.register_gateway()
        self.wire("opencode")
        text = (self.machine_home / "opencode" / "pm.json").read_text()
        data = json.loads(text)
        spec = {**GATEWAY["freellmapi"], "_name": "freellmapi"}
        rendered = opencode_config.render({}, "", provider_spec=spec,
                                          authority_table={"ask": []}, secret_globs=(), models={})
        self.assertEqual(data["provider"], rendered["provider"])
        self.assertEqual(data["model"], rendered["model"])
        pm = data["agent"]["company-pm"]
        self.assertEqual(pm["prompt"], harness.load_persona(self.plugin, "company-pm"))
        asked = opencode_config.opencode_permissions(authority.load(self.plugin), "pm")
        self.assertTrue(asked)
        denied = {glob: "deny" for glob in opencode.PM_DENIED}
        self.assertEqual(pm["permission"], {"bash": {"*": "allow", **asked, **denied}})
        self.assertEqual(set(asked.values()), {"ask"})
        # the base URL and key are launch-env placeholders, never values
        self.assertEqual(data["provider"]["company"]["options"],
                         {"baseURL": "{env:COMPANY_PROVIDER_BASE_URL}",
                          "apiKey": "{env:COMPANY_PROVIDER_KEY}"})
        self.assertFalse(providers._looks_like_key(text))
        self.assertNotIn("FREELLMAPI_API_KEY", text)

    def test_pm_json_asks_for_the_providers_configured_models(self):
        spec = {**GATEWAY["freellmapi"], "_name": "freellmapi",
                "models": {"sonnet": "vendor/mid", "opus": "vendor/big"},
                "output_limits": {"vendor/mid": 16384}}
        data = opencode.render_pm(self.plugin, spec)
        models = data["provider"]["company"]["models"]
        # a tier the provider leaves out takes sonnet's id, never `auto`
        self.assertEqual({tier: m["id"] for tier, m in models.items()},
                         {"sonnet": "vendor/mid", "opus": "vendor/big", "haiku": "vendor/mid"})
        self.assertEqual(models["sonnet"]["limit"], {"output": 16384})
        only_opus = opencode.render_pm(self.plugin, {**spec, "models": {"opus": "vendor/big"}})
        self.assertEqual({m["id"] for m in only_opus["provider"]["company"]["models"].values()},
                         {"vendor/big"})

    def test_the_pm_shell_denies_company_consent(self):
        self.register_gateway()
        self.wire("opencode")
        data = json.loads((self.machine_home / "opencode" / "pm.json").read_text())
        rules = data["agent"]["company-pm"]["permission"]["bash"]

        def verdict(command):  # opencode: `*` wildcards, the last matching rule wins
            return [v for glob, v in rules.items() if fnmatch.fnmatchcase(command, glob)][-1]

        for command in ("company consent free-tier", "yes | company consent free-tier",
                        "echo yes | /usr/local/bin/company consent free-tier",
                        "script -q /dev/null company consent free-tier",
                        "company --root .company consent free-tier",
                        "python3 tools/company/cli.py consent free-tier"):
            self.assertEqual(verdict(command), "deny", command)
        self.assertEqual(verdict("company status"), "allow")

    def test_no_provider_writes_nothing(self):
        lines = self.wire("opencode")
        self.assertEqual(len(lines), 1)
        self.assertIn("no non-native provider", lines[0])
        self.assertFalse((self.machine_home / "opencode").exists())

    def test_dry_run_writes_nothing(self):
        self.register_gateway()
        self.assertEqual(len(self.wire("opencode", dry_run=True)), 1)
        self.assertFalse((self.machine_home / "opencode").exists())


class TestCodex(Base):
    def test_appends_then_is_idempotent(self):
        self.codex_dir.mkdir()
        agents_md = self.codex_dir / "AGENTS.md"
        agents_md.write_text("# mine\n")
        self.assertEqual(self.wire("codex"), [f"codex: AGENTS.md pointer added in {agents_md}"])
        text = agents_md.read_text()
        self.assertTrue(text.startswith("# mine\n\n<!-- company-os:start -->\n"))
        self.assertTrue(text.endswith("<!-- company-os:end -->\n"))
        self.assertIn(f"`{self.plugin}`", text)
        self.assertIn("company pm --engine codex", text)
        self.assertEqual(self.wire("codex"), [])
        self.assertEqual(agents_md.read_text(), text)

    def test_replaces_a_stale_block_in_place(self):
        self.codex_dir.mkdir()
        agents_md = self.codex_dir / "AGENTS.md"
        stale = "STALE-BLOCK-7f3a"  # not "old": that is inside /var/folders/ temp paths
        agents_md.write_text(f"head\n<!-- company-os:start -->\n{stale}\n<!-- company-os:end -->\ntail\n")
        self.assertIn("pointer updated", self.wire("codex")[0])
        text = agents_md.read_text()
        self.assertTrue(text.startswith("head\n<!-- company-os:start -->\n# Company OS"))
        self.assertTrue(text.endswith("<!-- company-os:end -->\ntail\n"))
        self.assertNotIn(stale, text)

    def test_default_dir_is_dot_codex_under_home(self):
        del os.environ["CODEX_HOME"]
        self.wire("codex")
        self.assertTrue((self.home / ".codex" / "AGENTS.md").exists())

    def test_dry_run_writes_nothing(self):
        self.assertEqual(len(self.wire("codex", dry_run=True)), 1)
        self.assertFalse(self.codex_dir.exists())


class TestAgy(Base):
    def test_changes_nothing_and_says_why(self):
        expected = ["agy: PM launch unverified; workers parked (no shell sandbox), "
                    "see docs/terminal-app/ENGINES.md"]
        self.assertEqual(self.wire("agy"), expected)
        self.assertEqual(self.wire("agy"), expected)
        self.assertEqual(self.tree(self.home, self.machine_home), [])


class TestEnginesDoc(unittest.TestCase):
    def test_states_the_protections_it_lacks(self):
        text = (ROOT / "docs" / "terminal-app" / "ENGINES.md").read_text()
        rows = [ln for ln in text.splitlines() if ln.startswith("| ")]
        for engine in engines.ENGINES:
            for os_name in ("macOS", "Linux", "WSL2"):
                self.assertEqual(sum(ln.startswith(f"| {engine} | {os_name} |") for ln in rows), 1,
                                 (engine, os_name))
        for sentence in ("agy workers stay parked", "rendered subset",
                         "own network namespace", "every localhost port",
                         "Remote provider: open",
                         "codex's PM session is guarded only by the shim's command rules"):
            self.assertIn(sentence, text.replace("**", ""))


if __name__ == "__main__":
    unittest.main()
