"""A-6: the governance-mechanism trigger covers company-os's own enforcement code."""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools" / "company"))

import staffing  # noqa: E402

CFG = staffing.load_config(Path("/nonexistent"), "risk-triggers.yaml")


def _fired(path: str) -> bool:
    result = staffing.evaluate(CFG, "", [path])
    return any(t["trigger"] == "governance-mechanism" for t in result["triggers_fired"])


class TestGovernancePaths(unittest.TestCase):
    def test_enforcement_code_fires_governance_mechanism(self):
        for path in (
            "tools/company/gatesig.py", "tools/company/integrate.py",
            "tools/company/gitutil.py", "tools/company/routines.py",
            "tools/company/escalations.py", "agents/company-pm.md",
            "hooks/policy.py", "bin/company", "config/budgets.yaml",
            ".company/config/project.yaml",
        ):
            with self.subTest(path=path):
                self.assertTrue(_fired(path))

    def test_ordinary_app_code_does_not_fire(self):
        # This table is the plugin default for client repos, where config/ and
        # hooks/agents directories nested in app code are ordinary.
        for path in ("src/hooks/useCart.ts", "config/settings.yaml", "app/agents/run.py"):
            with self.subTest(path=path):
                self.assertFalse(_fired(path))

    def test_every_named_config_file_fires(self):
        for name in ("budgets", "harness", "providers", "playbooks", "capability-map",
                     "capability-registry", "authority", "authorized-targets"):
            with self.subTest(name=name):
                self.assertTrue(_fired(f"config/{name}.yaml"))

    def test_no_bare_config_glob(self):
        trigger = next(t for t in CFG["triggers"] if t["name"] == "governance-mechanism")
        self.assertNotIn("config/**", trigger["paths"])

    def test_config_copies_are_byte_identical(self):
        self.assertEqual((ROOT / "config" / "risk-triggers.yaml").read_bytes(),
                         (ROOT / ".company" / "config" / "risk-triggers.yaml").read_bytes())


if __name__ == "__main__":
    unittest.main()
