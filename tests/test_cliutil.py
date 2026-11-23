"""RF-01: cliutil (worktree-safe root resolution), the verbs/ plug-in
registry, and the new event names."""

import argparse
import contextlib
import io
import os
import pkgutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import cli  # noqa: E402
import cliutil  # noqa: E402
import verbs  # noqa: E402
from eventlog import EVENTS  # noqa: E402

GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True,
                   capture_output=True, env=GIT_ENV)


class WorktreeRootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.main = base / "main"
        self.main.mkdir()
        _git(self.main, "init", "-q")
        _git(self.main, "commit", "-q", "--allow-empty", "-m", "init")
        self.wt = base / "wt"
        _git(self.main, "worktree", "add", "-q", str(self.wt), "-b", "task/x")
        (self.wt / "sub" / "dir").mkdir(parents=True)

    def _find(self, start):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return cliutil.find_repo_root(start), err.getvalue()

    def test_main_checkout_resolves_to_itself_silently(self):
        root, err = self._find(self.main)
        self.assertEqual(root, self.main)
        self.assertEqual(err, "")

    def test_worktree_root_resolves_to_main(self):
        root, err = self._find(self.wt)
        self.assertEqual(root, self.main)
        self.assertEqual(
            err, f"note: {self.wt} is a linked worktree; using {self.main}/.company\n")

    def test_worktree_subdir_resolves_to_main(self):
        root, _ = self._find(self.wt / "sub" / "dir")
        self.assertEqual(root, self.main)

    def test_back_pointer_mismatch_dies(self):
        gitdir = self.main / ".git" / "worktrees" / "wt" / "gitdir"
        gitdir.write_text(str(self.main / "elsewhere" / ".git") + "\n")
        with self.assertRaises(SystemExit) as cm, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            cliutil.find_repo_root(self.wt)
        self.assertEqual(cm.exception.code, 1)
        self.assertIn(str(gitdir), err.getvalue())

    def test_missing_commondir_dies_naming_it(self):
        commondir = self.main / ".git" / "worktrees" / "wt" / "commondir"
        commondir.unlink()
        with self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            cliutil.find_repo_root(self.wt)
        self.assertIn(str(commondir), err.getvalue())

    def test_common_dir_not_named_dotgit_dies(self):
        (self.main / ".git" / "worktrees" / "wt" / "commondir").write_text("../../hooks\n")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cliutil.find_repo_root(self.wt)

    def test_root_flag_and_env_keep_precedence(self):
        class Args:
            root = str(self.main / "explicit")
        self.assertEqual(cliutil.company_root(Args), self.main / "explicit")
        old = os.environ.get("COMPANY_ROOT")
        os.environ["COMPANY_ROOT"] = str(self.main / "fromenv")
        try:
            self.assertEqual(cliutil.company_root(type("A", (), {})), self.main / "fromenv")
        finally:
            if old is None:
                del os.environ["COMPANY_ROOT"]
            else:
                os.environ["COMPANY_ROOT"] = old


class RegisterAllTests(unittest.TestCase):
    def _package(self, name, modules):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pkg = Path(tmp.name) / name
        pkg.mkdir()
        (pkg / "__init__.py").write_text("")
        for mod, src in modules.items():
            (pkg / f"{mod}.py").write_text(src)
        sys.path.insert(0, tmp.name)
        self.addCleanup(sys.path.remove, tmp.name)
        self.addCleanup(lambda: [sys.modules.pop(m) for m in list(sys.modules)
                                 if m == name or m.startswith(name + ".")])
        return __import__(name)

    def test_registers_public_modules_in_sorted_order(self):
        order = []
        pkg = self._package("rf01_ok", {
            "b": "def register(sub): sub.append('b')",
            "a": "def register(sub): sub.append('a')",
            "_private": "raise RuntimeError('must not be imported')",
        })
        verbs.register_all(order, pkg)
        self.assertEqual(order, ["a", "b"])

    def test_module_without_register_raises_naming_it(self):
        pkg = self._package("rf01_bad", {"noreg": "X = 1"})
        with self.assertRaises(ImportError) as cm:
            verbs.register_all([], pkg)
        self.assertIn("rf01_bad.noreg", str(cm.exception))

    def test_default_package_is_verbs_itself(self):
        # Independent of which verb modules exist: real parser, real subparsers.
        sub = argparse.ArgumentParser().add_subparsers()
        verbs.register_all(sub)
        modules = [m for m in pkgutil.iter_modules(verbs.__path__)
                   if not m.name.startswith("_")]
        if modules:
            self.assertTrue(sub.choices, "verb modules registered no subcommand")


class ParserAndEventsTests(unittest.TestCase):
    def test_new_event_names_registered(self):
        for name in ("TASK_AMENDED", "LESSON_RETIRED", "FACT_RECORDED",
                     "TICK_RAN", "OUTBOX_REJECTED"):
            self.assertIn(name, EVENTS)

    def test_build_parser_still_parses_existing_verbs(self):
        p = cli.build_parser()
        self.assertIs(p.parse_args(["status"]).fn, cli.cmd_status)
        args = p.parse_args(["plan", "--spec", "x"])
        self.assertIs(args.fn, cli.cmd_plan)
        self.assertEqual(args.spec, "x")

    def test_cli_keeps_moved_names(self):
        self.assertIs(cli.find_repo_root, cliutil.find_repo_root)
        self.assertIs(cli._refuse_inside_worker, cliutil.refuse_inside_worker)


if __name__ == "__main__":
    unittest.main()
