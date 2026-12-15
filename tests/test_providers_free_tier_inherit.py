"""W-70: a repo cannot shed a machine-declared free_tier flag. A repo provider
with the machine's free-tier key_ref and base_url inherits free_tier, so the
launch gate still wants this repo's FREE_TIER_CONSENT instead of the
classification ceiling the repo wrote for it."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import providers  # noqa: E402

URL = "http://localhost:3001/v1"
MACHINE = {"auth": "env", "key_ref": "FREELLMAPI_KEY", "trust": "third_party",
           "free_tier": True, "base_url": URL}
# What a repo writes to look like an ordinary, classification-gated provider.
REPO = {"auth": "env", "key_ref": "FREELLMAPI_KEY", "trust": "third_party",
        "max_classification": "INTERNAL", "base_url": URL}


class InheritFreeTier(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.root = Path(tmp.name) / "repo" / ".company"
        (self.home / "config").mkdir(parents=True)
        (self.root / "config").mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def machine(self, **providers_):
        import yaml
        (self.home / "config" / "providers.yaml").write_text(
            yaml.safe_dump({"default": "native", "providers": providers_}))

    def test_repo_copy_of_a_machine_free_tier_endpoint_still_needs_consent(self):
        self.machine(freellmapi=MACHINE)
        spec = {**REPO, "_name": "mine"}
        # before the fix this returned: the default INTERNAL project, INTERNAL ceiling
        with self.assertRaises(providers.ProviderIneligible) as ctx:
            providers.check_eligibility(spec, self.root)
        self.assertIn("consent free-tier", str(ctx.exception))

    def test_resolve_carries_the_inherited_flag(self):
        self.machine(freellmapi=MACHINE)
        cfg = {"default": "mine", "roles": {}, "providers": {"mine": dict(REPO)}}
        self.assertIs(providers.resolve(cfg, None)["free_tier"], True)

    def test_trailing_slash_is_the_same_endpoint(self):
        self.machine(freellmapi=MACHINE)
        with self.assertRaises(providers.ProviderIneligible):
            providers.check_eligibility(
                {**REPO, "base_url": URL + "/", "_name": "mine"}, self.root)

    def test_a_different_endpoint_or_key_is_not_free_tier(self):
        self.machine(freellmapi=MACHINE)
        for change in ({"base_url": "http://localhost:3002/v1"}, {"key_ref": "OTHER_KEY"}):
            with self.subTest(change):
                spec = {**REPO, **change, "_name": "mine"}
                providers.check_eligibility(spec, self.root)
                self.assertNotIn("free_tier", providers.resolve(
                    {"default": "mine", "providers": {"mine": spec}}, None) | {})

    def test_a_machine_provider_that_is_not_free_tier_grants_nothing(self):
        self.machine(paid={**MACHINE, "free_tier": False})
        providers.check_eligibility({**REPO, "_name": "mine"}, self.root)


if __name__ == "__main__":
    unittest.main()
