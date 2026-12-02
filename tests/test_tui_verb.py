"""TC2-01: `company tui` finds Textual in the private venv setup makes (the
machine home's venv), still honours the older tui-venv, and never installs
anything. The CLI is stubbed through run=, textual through sys.modules:
nothing launches. (Moved from test_tui_backend.py, which tests the backend.)"""

import contextlib
import importlib
import io
import json
import os
import shlex
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

import cli  # noqa: E402
from tui import backend, screens  # noqa: E402
from verbs import tui as tui_verb  # noqa: E402


class Verb(unittest.TestCase):
    def setUp(self):
        # A temp machine home, so this computer's real venv is never found,
        # and an execv that cannot replace the test process.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "machine home"
        self.venv = self.home / "venv"
        self.python = self.venv / "bin" / "python"
        env = mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        execv = mock.patch.object(tui_verb.os, "execv", side_effect=SystemExit(97))
        self.execv = execv.start()
        self.addCleanup(execv.stop)

    def fake_venv(self, body=None, **found):
        """A venv whose python is a shell script answering the probe."""
        self.python.parent.mkdir(parents=True, exist_ok=True)
        found = {"textual": tui_verb.pinned_version(), "yaml": "6.0", **found}
        body = body or f"echo '{json.dumps(found)}'"
        self.python.write_text(f"#!/bin/sh\n{body}\n")
        self.python.chmod(0o755)

    def setup_lines(self):
        return (shlex.join([sys.executable, "-m", "venv", str(self.venv)]) + "\n"
                + shlex.join([str(self.python), "-m", "pip", "install", "-r",
                              str(tui_verb.COMPANY_REQUIREMENTS)]) + "\n")

    def company(self, argv, modules):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with mock.patch.dict(sys.modules, modules), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main(argv)
            except SystemExit as exc:
                code = exc.code or 0
        return code, out.getvalue(), err.getvalue()

    @staticmethod
    def textual():
        return types.SimpleNamespace(__version__="9.9.9")

    def test_requirements_pin_an_exact_version(self):
        self.assertRegex(tui_verb.pinned_version(), r"^\d+\.\d+\.\d+$")

    def test_textual_absent_and_no_venv_prints_the_two_setup_commands(self):
        code, out, _ = self.company(["tui"], {"textual": None})
        self.assertEqual((code, out), (2, self.setup_lines()))
        self.assertNotIn("--break-system-packages", out)
        self.assertNotIn("--user", out)
        self.execv.assert_not_called()
        self.assertFalse(self.venv.exists())  # nothing is installed for you

    def test_a_venv_that_cannot_run_the_app_prints_the_commands(self):
        cases = {"another textual": {"textual": "0.0.1"}, "no textual": {"textual": None},
                 "no PyYAML": {"yaml": None}, "python fails": {"body": "exit 1"},
                 "garbage": {"body": "echo hello"}}
        for case, venv in cases.items():
            with self.subTest(case):
                self.fake_venv(**venv)
                code, out, _ = self.company(["tui"], {"textual": None})
                self.assertEqual((code, out), (2, self.setup_lines()))
                self.execv.assert_not_called()

    def test_textual_absent_and_venv_ready_reexecs_there(self):
        self.fake_venv()
        cli_py = str(ROOT / "tools" / "company" / "cli.py")
        cases = (
            (["tui"], ["tui", "--refresh-s", "5"]),
            (["--root", "/x/.company", "tui", "--refresh-s", "2", "--check"],
             ["--root", "/x/.company", "tui", "--refresh-s", "2.0", "--check"]))
        for argv, passed in cases:
            with self.subTest(argv):
                code, out, _ = self.company(argv, {"textual": None})
                self.assertEqual((code, out), (97, ""))
                self.execv.assert_called_with(str(self.python),
                                              [str(self.python), cli_py, *passed])
                cli.build_parser().parse_args(passed)

    def test_no_second_reexec_from_inside_the_venv(self):
        self.fake_venv()
        with mock.patch.object(sys, "prefix", str(self.venv)):
            code, out, _ = self.company(["tui"], {"textual": None})
        self.assertEqual((code, out), (2, self.setup_lines()))
        self.execv.assert_not_called()

    def test_textual_present_never_looks_at_the_venv(self):
        self.fake_venv()
        with mock.patch.object(tui_verb, "venv_report") as report:
            self.company(["tui"], {"textual": self.textual(), "tui.app": None})
        report.assert_not_called()
        self.execv.assert_not_called()

    def test_probe_ignores_modules_in_the_current_directory(self):
        self.fake_venv(body=f'exec {shlex.quote(sys.executable)} "$@"')
        repo = self.home / "repo"
        repo.mkdir()
        for name in ("textual", "yaml"):
            (repo / f"{name}.py").write_text("__version__ = 'planted'\n")
        previous = os.getcwd()
        os.chdir(repo)
        self.addCleanup(os.chdir, previous)
        report = tui_verb.venv_report()
        self.assertNotEqual(report["textual"], "planted")
        self.assertNotIn(report["yaml"], (None, "planted"))

    def test_app_not_built(self):
        code, out, err = self.company(["tui"], {"textual": self.textual(), "tui.app": None})
        self.assertEqual((code, out, err), (2, "TUI app not built yet\n", ""))

    def test_broken_app_says_why(self):
        missing = ModuleNotFoundError("No module named 'gone'", name="gone")
        real = importlib.import_module

        def fake(name, *a):
            if name == "tui.app":
                raise missing
            return real(name, *a)

        with mock.patch.object(tui_verb.importlib, "import_module", fake):
            code, out, err = self.company(["tui"], {"textual": self.textual()})
        self.assertEqual((code, out), (2, "TUI app not built yet\n"))
        self.assertIn("gone", err)

    def test_launches_the_app_with_the_backend_and_refresh(self):
        app = types.SimpleNamespace(main=mock.Mock())
        for argv, refresh in ((["tui"], 5), (["tui", "--refresh-s", "2"], 2)):
            with self.subTest(argv):
                code, _, _ = self.company(argv, {"textual": self.textual(), "tui.app": app})
                self.assertEqual(code, 0)
                company, got = app.main.call_args.args
                self.assertIsInstance(company, backend.CompanyCLI)
                self.assertEqual((company.cwd, got), (Path.cwd(), refresh))

    def test_root_flag_reaches_the_child_processes(self):
        app = types.SimpleNamespace(main=mock.Mock())
        with mock.patch.dict(os.environ):
            self.company(["--root", "/x/.company", "tui"],
                         {"textual": self.textual(), "tui.app": app})
            self.assertEqual(os.environ["COMPANY_ROOT"],
                             str(Path("/x/.company").resolve()))

    def test_check_reports_version_screens_and_venv(self):
        found = [{"key": "k", "title": "K", "factory": dict}]
        absent = {"path": str(self.venv), "textual": None, "yaml": None, "ready": False}
        for module, version in ((self.textual(), "9.9.9"), (None, None)):
            with self.subTest(version), \
                    mock.patch.object(screens, "discover", return_value=found):
                code, out, _ = self.company(["tui", "--check"], {"textual": module})
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(out), {"textual": version, "screens": ["k"],
                                                   "venv": absent})
        self.fake_venv()
        # Stub textual: real screens (TC-02/TC-03) would fail to import against it.
        with mock.patch.object(screens, "discover", return_value=found):
            _, out, _ = self.company(["tui", "--check"], {"textual": self.textual()})
        self.assertEqual(json.loads(out)["venv"],
                         {**absent, "textual": tui_verb.pinned_version(), "yaml": "6.0",
                          "ready": True})
        self.execv.assert_not_called()

    def test_check_without_textual_survives_screens_that_need_it(self):
        needs = ModuleNotFoundError("no textual", name="textual.screen")
        with mock.patch.object(screens, "discover", side_effect=needs):
            code, out, _ = self.company(["tui", "--check"], {"textual": None})
        report = json.loads(out)
        self.assertEqual((code, report["textual"], report["screens"]), (0, None, []))


if __name__ == "__main__":
    unittest.main()
