"""TC-01: the TUI backend, its screen registry and `company tui`. The CLI is
stubbed through run=, textual through sys.modules: nothing launches."""

import ast
import contextlib
import importlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

import cli  # noqa: E402
from tui import backend, screens  # noqa: E402
from verbs import tui as tui_verb  # noqa: E402

PACKAGE = ROOT / "tools" / "company" / "tui"


class Stub:
    """Stands in for subprocess.run, answering by verb."""

    def __init__(self, holder=None, returncode=0, stdout=None, stderr=""):
        self.calls = []
        self.holder, self.returncode = holder, returncode
        self.stdout, self.stderr = stdout, stderr

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        stdout = self.stdout
        if stdout is None:
            stdout = json.dumps({"orchestrator": self.holder, "argv": cmd[2:]})
        return subprocess.CompletedProcess(cmd, self.returncode, stdout, self.stderr)


def client(**kw):
    stub = Stub(**kw)
    return backend.CompanyCLI("/repo", run=stub), stub


class Reads(unittest.TestCase):
    CASES = {
        "status": ["status", "--json"],
        "escalations": ["escalate", "--list", "open"],
        "harnesses": ["harnesses"],
        "engine": ["engine", "status", "--json"],
        "costs": ["costs"],
        "metrics": ["metrics", "--json"],
    }

    def test_each_read_runs_its_verb_and_parses_the_json(self):
        for name, argv in self.CASES.items():
            with self.subTest(name):
                company, stub = client()
                self.assertEqual(getattr(company, name)()["argv"], argv)
                cmd, kw = stub.calls[0]
                self.assertEqual(cmd[:2], [sys.executable,
                                           str(ROOT / "tools" / "company" / "cli.py")])
                self.assertEqual((kw["cwd"], kw["timeout"]), ("/repo", 30))
                self.assertEqual(kw["stdin"], subprocess.DEVNULL)

    def test_every_read_is_a_verb_the_cli_accepts(self):
        for argv in [*self.CASES.values(), ["session", "list"]]:
            with self.subTest(argv):
                cli.build_parser().parse_args(argv)

    def test_escalations_filter(self):
        company, _ = client()
        self.assertEqual(company.escalations("all")["argv"], ["escalate", "--list", "all"])

    def test_failure_carries_exit_code_and_last_stderr_line(self):
        for name in self.CASES:
            with self.subTest(name):
                company, _ = client(returncode=3, stdout="", stderr="note: x\nerror: boom\n")
                with self.assertRaises(backend.CLIError) as caught:
                    getattr(company, name)()
                self.assertEqual((caught.exception.exit_code, caught.exception.message),
                                 (3, "error: boom"))

    def test_non_json_output_is_a_cli_error(self):
        company, _ = client(stdout="a table\n")
        with self.assertRaisesRegex(backend.CLIError, "did not print JSON"):
            company.status()

    def test_timeout_and_unrunnable_are_cli_errors(self):
        for exc, code in ((subprocess.TimeoutExpired("company", 7), 124),
                          (FileNotFoundError("no such directory"), 1)):
            with self.subTest(code):
                company = backend.CompanyCLI("/repo", timeout=7,
                                             run=mock.Mock(side_effect=exc))
                with self.assertRaises(backend.CLIError) as caught:
                    company.costs()
                self.assertEqual(caught.exception.exit_code, code)


class Actions(unittest.TestCase):
    HOLDER = {"actor": "session-other", "host": "mac", "age_s": 12}

    def setUp(self):
        env = mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "session-me"})
        env.start()
        self.addCleanup(env.stop)

    def build_all(self, company):
        return {"resolve": company.resolve("ESC-001", "yes"),
                "run": company.run_task("TC-01", "backend-engineer", "ship it"),
                "gate": company.gate_group("g1", "code-reviewer", "gate it"),
                "onboard": company.onboard()}

    def test_exact_argv_and_nothing_executed(self):
        company, stub = client()
        built = self.build_all(company)
        self.assertEqual({k: v["argv"] for k, v in built.items()}, {
            "resolve": ["resolve", "ESC-001", "--resolution", "yes"],
            "run": ["run", "TC-01", "--role", "backend-engineer", "--detach",
                    "--why", "ship it"],
            "gate": ["gate-group", "g1", "--role", "code-reviewer", "--detach",
                     "--why", "gate it"],
            "onboard": ["onboard"]})
        for action in built.values():
            self.assertEqual(set(action), {"argv", "confirm_text"})
            self.assertTrue(action["confirm_text"])
            cli.build_parser().parse_args(action["argv"])
        # only the lock was read, once per launch builder
        self.assertEqual([c[0][2:] for c in stub.calls], [["session", "list"]] * 2)

    def test_lock_held_by_another_session_refuses_launches_only(self):
        company, _ = client(holder=self.HOLDER)
        built = self.build_all(company)
        for name in ("run", "gate"):
            self.assertNotIn("argv", built[name])
            self.assertEqual(built[name]["holder"], "session-other")
            self.assertIn("session-other", built[name]["refusal"])
        for name in ("resolve", "onboard"):
            self.assertIn("argv", built[name])

    def test_lock_held_by_this_session_launches(self):
        company, _ = client(holder={**self.HOLDER, "actor": "session-me"})
        self.assertIn("argv", company.run_task("TC-01", "qa", "why"))

    def test_any_holder_refuses_a_caller_with_no_session_id(self):
        os.environ.pop("CLAUDE_CODE_SESSION_ID")
        company, _ = client(holder=self.HOLDER)
        self.assertIn("refusal", company.gate_group("g1", "qa", "why"))

    def test_unreadable_lock_builds_no_launch(self):
        company, _ = client(returncode=1, stdout="", stderr="error: no repo")
        with self.assertRaises(backend.CLIError):
            company.run_task("TC-01", "qa", "why")

    def test_execute_returns_the_outcome_without_a_timeout(self):
        company, stub = client(returncode=3, stdout="out", stderr="err")
        self.assertEqual(company.execute(["onboard"]),
                         {"exit_code": 3, "stdout": "out", "stderr": "err"})
        self.assertEqual(stub.calls[0][0][2:], ["onboard"])
        self.assertIsNone(stub.calls[0][1]["timeout"])


class Registry(unittest.TestCase):
    def package(self, **modules):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        name = f"screens_{uuid.uuid4().hex}"
        directory = Path(tmp.name) / name
        directory.mkdir()
        (directory / "__init__.py").write_text("")
        for module, body in modules.items():
            (directory / f"{module}.py").write_text(body)
        sys.path.insert(0, tmp.name)
        self.addCleanup(sys.path.remove, tmp.name)
        self.addCleanup(lambda: [sys.modules.pop(m) for m in list(sys.modules)
                                 if m.startswith(name)])
        return importlib.import_module(name)

    @staticmethod
    def screen(key):
        return f"SCREEN = {{'key': {key!r}, 'title': {key.upper()!r}, 'factory': dict}}\n"

    def test_collects_in_sorted_module_order_and_skips_private(self):
        package = self.package(zeta=self.screen("a"), alpha=self.screen("z"),
                               _helper="raise RuntimeError('imported')\n")
        found = screens.discover(package)
        self.assertEqual([s["key"] for s in found], ["z", "a"])
        self.assertEqual(found[0], {"key": "z", "title": "Z", "factory": dict})

    def test_missing_or_malformed_screen_names_the_module(self):
        for body in ("", "SCREEN = {'key': 'k', 'title': 't'}\n"):
            with self.subTest(body):
                with self.assertRaisesRegex(ImportError, r"\.broken defines no SCREEN"):
                    screens.discover(self.package(broken=body))

    def test_duplicate_keys(self):
        package = self.package(one=self.screen("k"), two=self.screen("k"))
        with self.assertRaisesRegex(ValueError, "duplicate screen key 'k'"):
            screens.discover(package)


def write_violations(source: str) -> list[str]:
    """Why `source` could write company state: it names the event log, or it
    names .company and opens something for writing."""
    found = [word for word in ("events.jsonl", "EventLog", "eventlog") if word in source]
    if ".company" not in source:
        return found
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", getattr(node.func, "attr", None))
        modes = [a.value for a in [*node.args, *(k.value for k in node.keywords)]
                 if isinstance(a, ast.Constant) and isinstance(a.value, str)
                 and re.fullmatch(r"[rwaxbt+]{1,3}", a.value)]
        if name in ("write_text", "write_bytes") or (
                name == "open" and any(set(m) & set("wax+") for m in modes)):
            found.append(f"{name} on line {node.lineno}")
    return found


class NoWrites(unittest.TestCase):
    def test_package_never_writes_company_state(self):
        sources = sorted(PACKAGE.rglob("*.py"))
        self.assertIn(PACKAGE / "backend.py", sources)
        for path in sources:
            with self.subTest(path.name):
                source = path.read_text(encoding="utf-8")
                self.assertEqual(write_violations(source), [])
                self.assertNotIn("--take-over", source)

    def test_the_scan_catches_each_kind_of_write(self):
        for source in ("import eventlog", "x = 'events.jsonl'", "EventLog(r)",
                       "open('.company/x', 'a')", "open(join('.company', x), mode='w')",
                       "Path('.company/x').open('w')",
                       "Path('.company/x').write_text('y')"):
            with self.subTest(source):
                self.assertTrue(write_violations(source))
        self.assertEqual(write_violations("open('.company/x'); open('.company/y', 'rb')"), [])

    def test_backend_imports_without_textual(self):
        code = ("import sys; sys.modules['textual'] = None; "
                "sys.path.insert(0, sys.argv[1]); import tui.backend")
        subprocess.run([sys.executable, "-c", code, str(PACKAGE.parent)], check=True)


class Verb(unittest.TestCase):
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

    def test_textual_absent_prints_the_pip_line(self):
        code, out, _ = self.company(["tui"], {"textual": None})
        self.assertEqual(code, 2)
        self.assertEqual(out, f"{sys.executable} -m pip install --user "
                              f"textual=={tui_verb.pinned_version()}\n")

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

    def test_check_reports_version_and_screens(self):
        found = [{"key": "k", "title": "K", "factory": dict}]
        for module, version in ((self.textual(), "9.9.9"), (None, None)):
            with self.subTest(version), \
                    mock.patch.object(screens, "discover", return_value=found):
                code, out, _ = self.company(["tui", "--check"], {"textual": module})
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(out), {"textual": version, "screens": ["k"]})

    def test_check_without_textual_survives_screens_that_need_it(self):
        needs = ModuleNotFoundError("no textual", name="textual.screen")
        with mock.patch.object(screens, "discover", side_effect=needs):
            code, out, _ = self.company(["tui", "--check"], {"textual": None})
        self.assertEqual((code, json.loads(out)), (0, {"textual": None, "screens": []}))


if __name__ == "__main__":
    unittest.main()
