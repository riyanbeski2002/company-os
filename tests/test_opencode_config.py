"""tools/company/opencode_config.py: the per-launch opencode.json."""

import json
import os
import sys
import unittest
from fnmatch import fnmatchcase
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "company"))
sys.path.insert(0, str(ROOT / "hooks"))

import authority  # noqa: E402
import opencode_config as oc  # noqa: E402
import policy  # noqa: E402
import providers  # noqa: E402

TABLE = authority.load(ROOT)
WORKER_TOOLS = "Read,Grep,Glob,Edit,Write,Bash"
READONLY_TOOLS = "Read,Grep,Glob,Bash"
TASK = {"owned_globs": ["src/**", "tests/test_x.py"], "forbidden_globs": ["src/vendor/**"]}
MODELS = {"sonnet": "llama-3.3-70b", "opus": "big-model"}


def render(task=TASK, tools=WORKER_TOOLS, provider_spec=None, models=MODELS):
    return oc.render(task, tools, provider_spec=provider_spec or {}, authority_table=TABLE,
                     secret_globs=policy.SECRET_GLOBS, models=models)


def decide(rules, subject):
    """opencode's rule, as its wildcard matcher reads `*` (any characters,
    `/` included): the last matching entry wins."""
    verdict = None
    for pattern, action in rules.items():
        if fnmatchcase(subject, pattern):
            verdict = action
    return verdict


class TestEdit(unittest.TestCase):
    def setUp(self):
        self.edit = render()["permission"]["edit"]

    def test_owned_allowed(self):
        self.assertEqual("allow", decide(self.edit, "src/app/main.py"))
        self.assertEqual("allow", decide(self.edit, "tests/test_x.py"))

    def test_unowned_denied(self):
        self.assertEqual("deny", decide(self.edit, "docs/readme.md"))
        self.assertEqual("deny", decide(self.edit, "forbidden.txt"))

    def test_forbidden_beats_owned(self):
        self.assertEqual("deny", decide(self.edit, "src/vendor/lib.py"))

    def test_forbidden_beats_owned_when_the_same_glob_is_both(self):
        task = {"owned_globs": ["src/**", "src/a/**"], "forbidden_globs": ["src/**"]}
        self.assertEqual("deny", decide(render(task)["permission"]["edit"], "src/a/x.py"))

    def test_no_owned_globs_denies_everything(self):
        edit = render({"owned_globs": [], "forbidden_globs": []})["permission"]["edit"]
        self.assertEqual("deny", decide(edit, "src/x.py"))

    def test_read_only_role_denies_all_edits(self):
        self.assertEqual("deny", render(tools=READONLY_TOOLS)["permission"]["edit"])

    def test_role_tools_may_be_a_list(self):
        self.assertIsInstance(render(tools=WORKER_TOOLS.split(","))["permission"]["edit"], dict)


class TestRead(unittest.TestCase):
    def test_every_secret_pattern_denied(self):
        read = render()["permission"]["read"]
        self.assertEqual("allow", read["*"])
        for glob in policy.SECRET_GLOBS:
            self.assertEqual("deny", read[glob], glob)

    def test_top_level_env_file_denied(self):
        read = render()["permission"]["read"]
        self.assertEqual("deny", decide(read, ".env"))
        self.assertEqual("deny", decide(read, "deep/dir/.env.local"))
        self.assertEqual("allow", decide(read, "src/main.py"))


class TestBash(unittest.TestCase):
    def test_shell_commands_naming_a_secret_file_are_denied(self):
        bash = render()["permission"]["bash"]
        for command in ("cat " + ".env", "head -n1 config/secrets.yaml", "cat keys/prod.pem",
                        "less ~/.ssh/id_rsa", "tail .env.local"):
            self.assertEqual("deny", decide(bash, command), command)
        self.assertEqual("allow", decide(bash, "python3 -m unittest"))

    def test_push_always_denied_even_with_an_empty_table(self):
        out = oc.render(TASK, WORKER_TOOLS, provider_spec={}, authority_table={"ask": []},
                        secret_globs=policy.SECRET_GLOBS, models={})
        self.assertEqual("deny", out["permission"]["bash"]["git push*"])
        self.assertEqual("deny", decide(out["permission"]["bash"], "git push --force origin main"))

    def test_authority_table_denied_for_a_worker(self):
        bash = render()["permission"]["bash"]
        self.assertEqual("deny", bash["vercel --prod*"])
        self.assertEqual("deny", bash["gh pr merge*"])

    def test_role_without_bash_gets_no_shell(self):
        self.assertEqual("deny", render(tools="Read,Grep,Glob")["permission"]["bash"])

    def test_external_directory_denied(self):
        self.assertEqual("deny", render()["permission"]["external_directory"])

    def test_no_ask_anywhere_in_a_worker_config(self):
        self.assertNotIn('"ask"', json.dumps(render()))


class TestPermissions(unittest.TestCase):
    def test_translates_claude_patterns(self):
        got = oc.opencode_permissions({"ask": ["Bash(git push:*)", "Bash(vercel --prod:*)"]}, "worker")
        self.assertEqual({"git push*": "deny", "vercel --prod*": "deny"}, got)

    def test_exact_pattern_without_prefix_marker(self):
        self.assertEqual({"make deploy": "deny"},
                         oc.opencode_permissions({"ask": ["Bash(make deploy)"]}, "worker"))

    def test_non_bash_patterns_are_skipped(self):
        self.assertEqual({}, oc.opencode_permissions({"ask": ["WebFetch(domain:x.com)"]}, "worker"))

    def test_worker_map_has_no_ask(self):
        got = oc.opencode_permissions(TABLE, "worker")
        self.assertTrue(got)
        self.assertNotIn("ask", got.values())

    def test_pm_map_keeps_ask(self):
        got = oc.opencode_permissions(TABLE, "pm")
        self.assertEqual({"ask"}, set(got.values()))
        self.assertIn("git push*", got)

    def test_every_table_entry_is_rendered(self):
        self.assertEqual(len(TABLE["ask"]), len(oc.opencode_permissions(TABLE, "worker")))

    def test_unknown_audience_refused(self):
        with self.assertRaises(ValueError):
            oc.opencode_permissions(TABLE, "nobody")


class TestProvider(unittest.TestCase):
    def test_provider_block_is_the_probe_shape(self):
        out = render(provider_spec={"name": "FreeLLMAPI"})
        self.assertEqual("https://opencode.ai/config.json", out["$schema"])
        self.assertEqual("company/sonnet", out["model"])
        provider = out["provider"]["company"]
        self.assertEqual("@ai-sdk/openai-compatible", provider["npm"])
        self.assertEqual("FreeLLMAPI", provider["name"])
        self.assertEqual({"baseURL": "{env:COMPANY_PROVIDER_BASE_URL}",
                          "apiKey": "{env:COMPANY_PROVIDER_KEY}"}, provider["options"])

    def test_tiers_map_to_models_with_auto_default(self):
        models = render()["provider"]["company"]["models"]
        self.assertEqual({"sonnet", "opus", "haiku"}, set(models))
        self.assertEqual("llama-3.3-70b", models["sonnet"]["id"])
        self.assertEqual("big-model", models["opus"]["id"])
        self.assertEqual("auto", models["haiku"]["id"])

    def test_output_limit_is_optional_and_per_model(self):
        models = render()["provider"]["company"]["models"]
        self.assertNotIn("limit", models["sonnet"])
        models = render(provider_spec={"output_limits": {"llama-3.3-70b": 16384}}
                        )["provider"]["company"]["models"]
        self.assertEqual({"output": 16384}, models["sonnet"]["limit"])
        self.assertNotIn("limit", models["opus"])

    def test_no_snapshot_key(self):
        # P3b: --standalone leaves no process with or without it.
        self.assertNotIn("snapshot", render())

    def test_no_key_shaped_string_even_with_the_key_env_set(self):
        key = "sk-live-AbCdEf0123456789AbCdEf0123456789"
        with mock.patch.dict(os.environ, {"COMPANY_PROVIDER_KEY": key}):
            out = render()
        text = json.dumps(out)
        self.assertNotIn(key, text)
        self.assertFalse(providers._looks_like_key(text))
        for _, value in providers._strings(out, "opencode.json"):
            self.assertFalse(providers._looks_like_key(value), value)


if __name__ == "__main__":
    unittest.main()
