"""TC2-02: `company onboard --keep-engine`, the one place that removes the
unedited default providers.yaml and harness.yaml `init` copies into a repo. It
is run for real in a throwaway repo, through the terminal app's backend (the
Setup screen's onboard key) as well as directly."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

from tui.backend import CompanyCLI  # noqa: E402
from verbs.onboard import MACHINE_CHOICE_FILES  # noqa: E402

CLI = ROOT / "tools" / "company" / "cli.py"
PASSING = '{"scripts":{"test":"node -e \\"process.exit(0)\\""}}'


class KeepEngine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "repo"
        self.repo.mkdir()
        self.config = self.repo / ".company" / "config"
        # What every worker session has, and `init` deliberately ignores.
        env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPANY_", "GIT_"))}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.git("init", "-q")
        self.git("config", "user.email", "t@t.co")
        self.git("config", "user.name", "t")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def commit(self, scripts=PASSING):
        (self.repo / "package.json").write_text(scripts)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")

    def edit(self, name):
        """A copy someone made their own, there before onboarding."""
        self.config.mkdir(parents=True)
        mine = (ROOT / "config" / name).read_bytes() + b"# mine\n"
        (self.config / name).write_bytes(mine)
        return mine

    def test_through_the_backend_an_unedited_copy_is_gone_and_an_edited_one_kept(self):
        self.commit()
        mine = self.edit("harness.yaml")
        company = CompanyCLI(self.repo)
        action = company.onboard()
        self.assertEqual(action["argv"], ["onboard", "--keep-engine"])
        self.assertIn("install.sh --onboard", action["confirm_text"])
        self.assertIn("engine you chose at setup", action["confirm_text"])

        result = company.execute(action["argv"])

        self.assertEqual(result["exit_code"], 0, result)
        self.assertFalse((self.config / "providers.yaml").exists())
        self.assertEqual((self.config / "harness.yaml").read_bytes(), mine)
        self.assertTrue((self.config / "staffing.yaml").exists())  # only these two go
        self.assertIn(f"removed {self.config / 'providers.yaml'}", result["stdout"])
        self.assertIn(f"kept {self.config / 'harness.yaml'}", result["stdout"])

    def test_a_failed_step_still_removes_what_init_copied(self):
        self.commit(scripts="{}")  # nothing for baseline to run
        result = CompanyCLI(self.repo).execute(["onboard", "--keep-engine"])
        self.assertNotEqual(result["exit_code"], 0)
        self.assertIn("stopped_at", result["stdout"])
        for name in MACHINE_CHOICE_FILES:
            self.assertFalse((self.config / name).exists(), name)

    def test_without_the_flag_the_defaults_stay(self):
        self.commit(scripts="{}")
        subprocess.run([sys.executable, str(CLI), "onboard"], cwd=self.repo,
                       capture_output=True)
        for name in MACHINE_CHOICE_FILES:
            self.assertTrue((self.config / name).exists(), name)

    def test_the_root_flag_names_the_config_it_cleans(self):
        self.commit()
        other = self.repo.parent / "elsewhere"
        other.mkdir()
        result = subprocess.run(
            [sys.executable, str(CLI), "--root", str(self.repo / ".company"), "onboard",
             "--keep-engine"], cwd=other, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.config / "providers.yaml").exists())


if __name__ == "__main__":
    unittest.main()
