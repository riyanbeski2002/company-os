"""TC2-05: nodecheck counts Company OS's own Node (the machine home's node
folder) when the Node on PATH is missing or out of range, and offers no
Homebrew-only fix."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "install"))

import nodecheck  # noqa: E402


class Fake:
    """`run` for a PATH Node (bare names) and a managed one (absolute paths)."""

    def __init__(self, path=None, managed=None):
        self.path, self.managed, self.calls = path, managed, []

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs.get("env")))
        versions = self.managed if Path(argv[0]).is_absolute() else self.path
        if versions is None:
            raise FileNotFoundError(argv[0])
        return subprocess.CompletedProcess(argv, 0, stdout=versions[Path(argv[0]).name])


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        patch = mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.home), "PATH": "/usr/bin"})
        patch.start()
        self.addCleanup(patch.stop)
        self.bin = self.home / "node" / "bin"

    def put_managed(self):
        self.bin.mkdir(parents=True)
        (self.bin / "node").write_text("")


GOOD = {"node": "v22.12.0\n", "npm": "10.9.0\n"}
OLD = {"node": "v18.0.0\n", "npm": "9.0.0\n"}


class ManagedNodeTests(Base):
    def test_managed_dir_is_in_the_machine_home(self):
        self.assertEqual(nodecheck.managed_dir(), self.home / "node")
        self.assertEqual(nodecheck.managed_bin(), self.bin)

    def test_a_good_path_node_is_used_and_the_managed_one_never_asked(self):
        self.put_managed()
        run = Fake(path=GOOD, managed=GOOD)
        self.assertEqual(nodecheck.check_node(run), [])
        self.assertTrue(all(not Path(argv[0]).is_absolute() for argv, _ in run.calls))
        self.assertFalse(nodecheck.managed_in_use(run))

    def test_no_managed_node_leaves_the_path_problems(self):
        run = Fake(path=OLD)
        self.assertEqual(len(nodecheck.check_node(run)), 2)
        self.assertFalse(nodecheck.managed_in_use(run))

    def test_the_managed_node_covers_for_a_missing_or_old_one(self):
        self.put_managed()
        for path in (None, OLD):
            with self.subTest(path=path):
                run = Fake(path=path, managed=GOOD)
                self.assertEqual(nodecheck.check_node(run), [])
                self.assertTrue(nodecheck.managed_in_use(run))

    def test_a_broken_managed_node_does_not_count(self):
        self.put_managed()
        run = Fake(path=None, managed=OLD)
        self.assertEqual(len(nodecheck.check_node(run)), 2)
        self.assertFalse(nodecheck.managed_in_use(run))

    def test_the_managed_node_is_probed_with_its_own_bin_first_on_path(self):
        # npm's shebang is `env node`: it must find the managed node, not another.
        self.put_managed()
        run = Fake(path=None, managed=GOOD)
        nodecheck.check_node(run)
        argv, env = next(c for c in run.calls if c[0][0].endswith("npm") and c[1])
        self.assertEqual(argv[0], str(self.bin / "npm"))
        self.assertEqual(env["PATH"].split(os.pathsep)[0], str(self.bin))


class FixTests(Base):
    def problems(self, brew):
        with mock.patch.object(nodecheck.shutil, "which", return_value=brew):
            return nodecheck.check_node(Fake())

    def test_no_fix_requires_homebrew(self):
        for problem in self.problems(None):
            self.assertNotIn("brew", problem)
            self.assertIn("nodejs.org", problem)
            self.assertIn("nvm", problem)

    def test_homebrew_is_one_option_when_present(self):
        for problem in self.problems("/opt/homebrew/bin/brew"):
            self.assertIn("brew install node@22", problem)
            self.assertIn("nodejs.org", problem)


if __name__ == "__main__":
    unittest.main()
