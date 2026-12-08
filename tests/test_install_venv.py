"""TC2-01: setup's private Python venv (tools/install/pyvenv.py), its step in
setup.py, the prerequisite rows, the bin/company and install.sh launchers, and
the guard hooks staying on the stdlib. Commands go through a fake runner:
nothing is downloaded and no venv is built, except the empty one the sandbox
test makes with --without-pip."""

import ast
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "install"))
sys.path.insert(0, str(ROOT / "tools" / "company"))

import prereqs  # noqa: E402
import pyvenv  # noqa: E402
import sandboxrun  # noqa: E402
import setup  # noqa: E402
import worker  # noqa: E402


class FakeRun:
    """Stands in for subprocess.run: records each argv and does to the disk
    what the real command would."""

    def __init__(self, runs=True, pip_fails=False, versions=None):
        self.calls, self.runs, self.pip_fails = [], runs, pip_fails
        # What the venv's package list says; the listing is not a `call`.
        self.versions = versions or {}

    def __call__(self, argv, **kwargs):
        if argv[-1] == pyvenv._LISTS:
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.versions), "")
        self.calls.append(list(argv))
        if argv[1:3] == ["-m", "venv"]:
            venv = Path(argv[-1])
            if "--clear" in argv:
                shutil.rmtree(venv)
            (venv / "bin").mkdir(parents=True)
            (venv / "pyvenv.cfg").write_text("home = /usr/bin\n")
            self.runs = True
        elif argv[1:3] == ["-m", "pip"] and self.pip_fails:
            raise subprocess.CalledProcessError(1, argv)
        elif argv[1] == "-I" and not self.runs:
            raise subprocess.CalledProcessError(1, argv)
        return subprocess.CompletedProcess(argv, 0, "", "")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        self.home = self.base / "home"
        self.venv = self.home / "venv"
        env = mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def make_venv(self, stamp=True):
        (self.venv / "bin").mkdir(parents=True)
        (self.venv / "pyvenv.cfg").write_text("home = /usr/bin\n")
        if stamp:
            (self.venv / pyvenv.STAMP).write_text(pyvenv.digest() + "\n")


class TestRequirements(unittest.TestCase):
    def test_every_package_is_pinned_exactly(self):
        lines = [ln for ln in pyvenv.REQUIREMENTS.read_text().splitlines()
                 if ln.strip() and not ln.startswith("#")]
        self.assertRegex(lines[0], r"^PyYAML==\d+\.\d+\.\d+$")
        self.assertEqual(lines[1:], ["-r tui/requirements.txt"])
        tui = ROOT / "tools" / "company" / "tui" / "requirements.txt"
        self.assertRegex(tui.read_text(), r"(?m)^textual==\d+\.\d+\.\d+$")

    def test_the_digest_follows_both_files(self):
        before = pyvenv.digest()
        other = self.enterContext(tempfile.NamedTemporaryFile("w", suffix=".txt"))
        other.write("PyYAML==0.0.0\n")
        other.flush()
        with mock.patch.object(pyvenv, "_PINNED", (Path(other.name), *pyvenv._PINNED[1:])):
            self.assertNotEqual(pyvenv.digest(), before)
        self.assertEqual(pyvenv.digest(), before)


class TestStatus(Base):
    def status(self, run=None):
        return pyvenv.status(run or FakeRun())["state"]

    def test_each_state(self):
        self.assertEqual(self.status(), "missing")
        (self.home / "venv").mkdir(parents=True)
        self.assertEqual(self.status(), "foreign")  # not ours to touch
        (self.venv / "pyvenv.cfg").write_text("home = /usr/bin\n")
        self.assertEqual(self.status(), "stale")  # never finished installing
        (self.venv / pyvenv.STAMP).write_text("an older pin set\n")
        self.assertEqual(self.status(), "stale")
        (self.venv / pyvenv.STAMP).write_text(pyvenv.digest() + "\n")
        self.assertEqual(self.status(), "ok")
        self.assertEqual(self.status(FakeRun(runs=False)), "broken")

    def test_a_python_that_cannot_start_is_broken(self):
        self.make_venv()

        def gone(argv, **kwargs):
            raise FileNotFoundError(argv[0])

        self.assertEqual(self.status(gone), "broken")

    def test_the_probe_ignores_the_current_directory(self):
        self.make_venv()
        run = FakeRun()
        pyvenv.status(run)
        self.assertEqual(run.calls, [[str(self.venv / "bin" / "python"), "-I", "-c",
                                      pyvenv._RUNS]])


class TestInstall(Base):
    def pip(self):
        return [str(self.venv / "bin" / "python"), "-m", "pip", "install",
                "--disable-pip-version-check", "-r", str(pyvenv.REQUIREMENTS)]

    def test_a_fresh_machine_gets_a_venv_and_the_pins(self):
        run = FakeRun()
        pyvenv.install(run)
        self.assertEqual(run.calls, [[sys.executable, "-m", "venv", str(self.venv)], self.pip()])
        self.assertEqual((self.venv / pyvenv.STAMP).read_text(), pyvenv.digest() + "\n")
        self.assertEqual(pyvenv.status(run)["state"], "ok")

    def test_a_current_venv_is_left_alone(self):
        self.make_venv()
        before = sorted(p.name for p in self.venv.rglob("*"))
        run = FakeRun()
        pyvenv.install(run)
        self.assertEqual([c[1] for c in run.calls], ["-I"])  # the probe, nothing else
        self.assertEqual(sorted(p.name for p in self.venv.rglob("*")), before)

    def test_a_stale_venv_only_runs_pip_again(self):
        self.make_venv(stamp=False)
        run = FakeRun()
        pyvenv.install(run)
        self.assertEqual(run.calls[1:], [self.pip()])
        self.assertEqual(pyvenv.status(run)["state"], "ok")

    def test_a_broken_venv_is_rebuilt(self):
        self.make_venv()
        run = FakeRun(runs=False)
        pyvenv.install(run)
        self.assertEqual(run.calls[1:], [[sys.executable, "-m", "venv", "--clear",
                                          str(self.venv)], self.pip()])
        self.assertEqual(pyvenv.status(run)["state"], "ok")

    def test_a_directory_that_is_not_a_venv_is_never_touched(self):
        self.venv.mkdir(parents=True)
        (self.venv / "mine.txt").write_text("keep")
        run = FakeRun()
        with self.assertRaisesRegex(pyvenv.VenvError, "not a venv"):
            pyvenv.install(run)
        self.assertEqual(run.calls, [])
        self.assertEqual([p.name for p in self.venv.iterdir()], ["mine.txt"])

    def test_a_failed_pip_leaves_no_stamp_so_nothing_uses_the_venv(self):
        with self.assertRaisesRegex(pyvenv.VenvError, "pip"):
            pyvenv.install(FakeRun(pip_fails=True))
        self.assertFalse((self.venv / pyvenv.STAMP).exists())
        self.assertEqual(pyvenv.status(FakeRun())["state"], "stale")


class Step(Base):
    """Setup.private_venv, with a fake runner and a fake execv."""

    def step(self, *flags, answers=(), interactive=False, run=None, engine="codex"):
        argv = ["--engine", engine, *flags]
        answers = list(answers)
        self.prompts = []

        def input_fn(prompt):
            self.prompts.append(prompt)
            if not answers:
                raise EOFError
            return answers.pop(0)

        self.run, self.execv = run or FakeRun(), mock.Mock()
        out = io.StringIO()
        error = None
        args = setup.parser().parse_args(argv)
        setting = setup.Setup(args, input_fn, None, self.run, interactive, None, argv, self.execv)
        with contextlib.redirect_stdout(out):
            try:
                self.result = setting.private_venv(engine)
            except (setup.SetupError, pyvenv.VenvError) as exc:  # as main() reports both
                error = str(exc)
        self.out = out.getvalue()
        return error

    def assert_nothing_changed(self):
        self.assertEqual(self.run.calls, [])
        self.assertFalse(self.home.exists())
        self.execv.assert_not_called()


class TestStep(Step):
    def test_it_says_what_and_from_where_then_asks_once(self):
        self.assertIsNone(self.step(interactive=True, answers=["y"]))
        self.assertEqual(len(self.prompts), 1)
        for text in (str(self.venv), str(pyvenv.REQUIREMENTS), "PyPI", "-m venv", "pip install",
                     "system Python"):
            self.assertIn(text, self.out)
        self.assertEqual(len(self.run.calls), 2)
        self.assertEqual(pyvenv.status(self.run)["state"], "ok")

    def test_then_setup_runs_again_under_the_venv_python(self):
        self.step("--yes", "--accept-terms", "--non-interactive")
        python = str(self.venv / "bin" / "python")
        argv = ["--engine", "codex", "--yes", "--accept-terms", "--non-interactive"]
        self.execv.assert_called_once_with(python, [
            python, str(ROOT / "tools" / "install" / "setup.py"), *argv, "--engine", "codex",
            "--resumed"])
        self.assertTrue(self.result)

    def test_yes_skips_the_question_for_an_unattended_run(self):
        self.assertIsNone(self.step("--yes", "--accept-terms"))
        self.assertEqual(self.prompts, [])
        self.assertEqual(len(self.run.calls), 2)

    def test_an_unattended_run_without_yes_does_not_install(self):
        error = self.step("--accept-terms")
        self.assertEqual(self.prompts, [])
        self.assertIn("Nothing was changed", error)
        self.assert_nothing_changed()

    def test_declining_stops_with_nothing_changed(self):
        for answer in ("n", "", "no", "later"):
            with self.subTest(answer):
                error = self.step(interactive=True, answers=[answer])
                self.assertIn("Nothing was changed", error)
                self.assert_nothing_changed()

    def test_an_unattended_run_that_would_stop_later_stops_before_the_venv(self):
        error = self.step("--yes")  # no --accept-terms
        self.assertIn("--accept-terms", error)
        self.assert_nothing_changed()

    def test_dry_run_prints_the_step_and_does_nothing(self):
        self.assertIsNone(self.step("--dry-run"))
        self.assertIn(str(self.venv), self.out)
        self.assertIn("would ask", self.out)
        self.assertFalse(self.result)  # PyYAML is importable here: the rest can be shown
        self.assert_nothing_changed()

    def test_dry_run_without_pyyaml_and_without_a_venv_stops_there(self):
        with mock.patch.object(setup.importlib.util, "find_spec", return_value=None):
            self.assertIsNone(self.step("--dry-run"))
        self.assertTrue(self.result)
        self.assert_nothing_changed()

    def test_a_current_venv_is_not_asked_about_or_rebuilt(self):
        self.make_venv()
        self.assertIsNone(self.step(interactive=True))
        self.assertEqual(self.prompts, [])
        self.assertEqual([c[1] for c in self.run.calls], ["-I"])
        self.assertEqual(self.execv.call_count, 1)  # but setup still moves under it

    def test_inside_the_venv_setup_just_goes_on(self):
        self.make_venv()
        with mock.patch.object(pyvenv, "running_in", return_value=True):
            self.assertIsNone(self.step())
        self.assertFalse(self.result)
        self.execv.assert_not_called()

    def test_a_broken_venv_is_rebuilt_after_the_same_question(self):
        self.make_venv()
        self.assertIsNone(self.step(interactive=True, answers=["y"], run=FakeRun(runs=False)))
        self.assertTrue(any("--clear" in c for c in self.run.calls))
        self.assertEqual(len(self.prompts), 1)

    def test_a_foreign_directory_stops_setup_untouched(self):
        self.venv.mkdir(parents=True)
        error = self.step("--yes", "--accept-terms")
        self.assertIn("not a venv", error)
        self.assertEqual(list(self.venv.iterdir()), [])

    def test_the_resumed_run_that_is_not_in_the_venv_does_not_loop(self):
        self.make_venv()
        error = self.step("--resumed")
        self.assertIn("not inside", error)
        self.execv.assert_not_called()

    def test_the_resumed_run_skips_what_the_first_one_did(self):
        for resumed in (False, True):
            args = setup.parser().parse_args(["--engine", "codex", "--dry-run",
                                              *(["--resumed"] if resumed else [])])
            setting = setup.Setup(args, None, None, FakeRun(), False, None)
            with mock.patch.object(setup.Setup, "check_prereqs") as prereq, \
                    mock.patch.object(setup.Setup, "private_venv", return_value=True), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                setting.main()
            self.assertEqual(prereq.called, not resumed)
        self.assertIn("run this again once it exists", out.getvalue())


class TestPrereqRows(unittest.TestCase):
    def info(self, **over):
        tools = {b: f"/usr/bin/{b}" for b in ("git", "curl", "bwrap", "socat", "tmux")}
        return {"platform": "linux", "distro": "debian", "manager": "apt", "python": (3, 12, 3),
                "tomllib": True, "venv_module": True,
                "venv": {"state": "missing", "path": "/h/.company/venv"}, "tools": tools,
                "node_problems": [], "sandbox": "bwrap", "root": "/h/os", "cwd": "/h", **over}

    def rows(self, engine="codex", **over):
        return {r["name"]: r for r in prereqs.check(engine, self.info(**over))}

    def test_the_venv_is_reported_not_demanded(self):
        for state, found in (("missing", "will be created"), ("ok", "present"),
                             ("stale", "will be updated"), ("broken", "will be rebuilt")):
            row = self.rows(venv={"state": state, "path": "/v"})["private venv"]
            self.assertTrue(row["ok"], state)
            self.assertIn(found, row["found"])
            self.assertIn("/v", row["found"])
            self.assertEqual(row["fix"], "")

    def test_no_row_or_fix_asks_for_pyyaml_by_hand(self):
        for platform, distro in (("macos", None), ("linux", "debian"), ("linux", "fedora"),
                                 ("wsl2", "debian")):
            for state in ("missing", "ok"):
                for engine in ("free", "byok", "claude", "codex", "agy"):
                    rows = prereqs.check(engine, self.info(
                        platform=platform, distro=distro, python=(3, 9, 6), tomllib=False,
                        venv_module=False, venv={"state": state, "path": "/v"}))
                    self.assertNotIn("PyYAML", [r["name"] for r in rows])
                    text = " ".join(f"{r['found']} {r['fix']}" for r in rows)
                    self.assertNotRegex(text.lower(), r"pip install|python3-yaml|python3-pyyaml")

    def test_missing_venv_module_prints_the_apt_fix_on_debian_and_ubuntu(self):
        row = self.rows(venv_module=False)["private venv"]
        self.assertEqual((row["ok"], row["fix"]), (False, "sudo apt install python3-venv"))
        row = self.rows(venv_module=False, platform="wsl2")["private venv"]
        self.assertEqual(row["fix"], "sudo apt install python3-venv")

    def test_the_venv_module_only_matters_while_a_venv_must_be_made(self):
        for state, ok in (("missing", False), ("broken", False), ("stale", True), ("ok", True)):
            row = self.rows(venv_module=False, venv={"state": state, "path": "/v"})["private venv"]
            self.assertEqual(row["ok"], ok, state)

    def test_a_directory_that_is_not_a_venv_fails_the_check(self):
        row = self.rows(venv={"state": "foreign", "path": "/v"})["private venv"]
        self.assertFalse(row["ok"])
        self.assertIn("move it aside", row["fix"])

    def test_python_older_than_3_11_prints_the_exact_fix(self):
        for platform, distro in (("macos", None), ("linux", "debian"), ("linux", "fedora")):
            row = self.rows(platform=platform, distro=distro, python=(3, 9, 6),
                            tomllib=False)["python3 >= 3.11"]
            self.assertFalse(row["ok"])
            self.assertIn("run ./install.sh", row["fix"])  # managed: no package, no brew
            self.assertNotIn("brew", row["fix"])
        mac = self.rows(platform="macos", distro=None, python=(3, 9, 6), tomllib=False)
        self.assertIn("https://www.python.org/downloads/", mac["python3 >= 3.11"]["fix"])
        self.assertEqual(mac["python3 >= 3.11"]["found"], "3.9.6")

    def test_gather_needs_no_pyyaml(self):
        code = ("import sys; sys.modules['yaml'] = None; "
                f"sys.path.insert(0, {str(ROOT / 'tools' / 'install')!r}); import prereqs; "
                "info = prereqs.gather('free'); "
                "assert info['node_problems'] is not None and 'venv' in info")
        result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True,
                                text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


def stamp_only(test, stamp):
    def make():
        test.venv.mkdir(parents=True)
        stamp()
    return make


class TestLaunchers(Base):
    BASH = shutil.which("bash")

    def stub(self, path: Path, body: str, mode=0o755):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(mode)

    def launch(self, script: str, *args):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.base), "COMPANY_HOME": str(self.home)}
        return subprocess.run([self.BASH, str(ROOT / script), *args], capture_output=True,
                              text=True, env=env)

    def test_bin_company_runs_cli_py_under_a_ready_venv(self):
        self.stub(self.venv / "bin" / "python", 'echo "venv $@"')
        (self.venv / pyvenv.STAMP).write_text("x\n")
        result = self.launch("bin/company", "event", "--x")
        self.assertEqual(result.stdout,
                         f"venv {ROOT / 'tools' / 'company' / 'cli.py'} event --x\n")

    def test_bin_company_falls_back_to_python3_without_a_ready_venv(self):
        system = self.base / "path" / "python3"
        self.stub(system, 'echo "system $@"')
        env = {"PATH": f"{system.parent}:/usr/bin:/bin", "HOME": str(self.base), "COMPANY_HOME": str(self.home)}
        stamp = lambda: (self.venv / pyvenv.STAMP).write_text("x\n")  # noqa: E731
        cases = {
            "no venv": lambda: None,
            "no stamp (an install that stopped half way)": lambda: self.stub(
                self.venv / "bin" / "python", "echo venv"),
            "stamp, python gone": stamp_only(self, stamp),
            "stamp, python not executable": lambda: (
                self.stub(self.venv / "bin" / "python", "echo venv", mode=0o644), stamp()),
        }
        for case, make in cases.items():
            with self.subTest(case):
                shutil.rmtree(self.home, ignore_errors=True)
                make()
                result = subprocess.run([self.BASH, str(ROOT / "bin" / "company"), "a"],
                                        capture_output=True, text=True, env=env)
                self.assertEqual(result.stdout,
                                 f"system {ROOT / 'tools' / 'company' / 'cli.py'} a\n")

    def test_bin_company_still_runs_without_any_venv(self):
        result = self.launch("bin/company", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage:", result.stdout)

    def test_company_home_is_where_the_launchers_look(self):
        # The same folder as machine.home(): the venv setup made is the one they find.
        import machine
        self.assertEqual(machine.home(), self.home)
        self.assertEqual(pyvenv.venv_dir(), self.venv)

    def test_install_sh_prefers_a_ready_venv_python(self):
        log = self.base / "args"
        self.stub(self.venv / "bin" / "python",
                  f'[ "$1" = -c ] && exit 0\nprintf "%s\\n" "$@" > "{log}"')
        (self.venv / pyvenv.STAMP).write_text("x\n")
        result = self.launch("install.sh", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log.read_text().splitlines(),
                         [str(ROOT / "tools" / "install" / "setup.py"), "--dry-run"])

    def test_install_sh_and_bin_company_agree_on_the_ready_stamp(self):
        for script in ("install.sh", "bin/company"):
            self.assertIn(f"{pyvenv.STAMP}", (ROOT / script).read_text(), script)


class TestHooksStayOnTheStdlib(unittest.TestCase):
    """hooks.json runs `python3` hooks, which may have no venv's packages."""
    LOCAL = (ROOT / "hooks", ROOT / "tools" / "company")

    def imports(self, path: Path) -> set[str]:
        names = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names.add(node.module.split(".")[0])
        return names

    def third_party(self, path: Path, seen=None) -> set[str]:
        """Imports of `path` and of the Company OS modules it reaches that are
        neither stdlib nor ours."""
        seen = set() if seen is None else seen
        found = set()
        for name in self.imports(path):
            if name in sys.stdlib_module_names or name in seen:
                continue
            seen.add(name)
            local = next((p for d in self.LOCAL for p in (d / f"{name}.py", d / name / "__init__.py")
                         if p.is_file()), None)
            found |= self.third_party(local, seen) if local else {name}
        return found

    def test_no_hook_imports_a_third_party_package(self):
        hooks = sorted((ROOT / "hooks").glob("*.py"))
        self.assertGreaterEqual(len(hooks), 5)
        for hook in hooks:
            with self.subTest(hook.name):
                self.assertEqual(self.third_party(hook), set())

    def test_the_scan_sees_a_third_party_import_through_a_local_module(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        (Path(tmp) / "helper.py").write_text("import yaml\n")
        (Path(tmp) / "hook.py").write_text("import json\nimport helper\n")
        with mock.patch.object(self, "LOCAL", (Path(tmp),)):
            self.assertEqual(self.third_party(Path(tmp) / "hook.py"), {"yaml"})


class TestSandboxedChildUnderAVenvPython(Base):
    def make_real_venv(self) -> Path:
        # No pip: nothing to download, and the child only needs to start.
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(self.venv)],
                       check=True, capture_output=True)
        python = self.venv / "bin" / "python"
        self.assertTrue(python.is_symlink() or python.exists())
        return python

    def test_a_sandboxed_child_starts_under_the_venv_python(self):
        backend = sandboxrun.mode()
        if backend not in ("seatbelt", "bwrap"):
            self.skipTest(f"no usable OS sandbox here ({backend})")
        python = self.make_real_venv()
        policy = sandboxrun.Policy(writable=(self.base,), deny_write=(), deny_read=(),
                                   network="none", readable=(self.venv,))
        argv = sandboxrun.wrap_argv(
            [str(python), "-c", "import sys; print(sys.prefix); print(sys.base_prefix)"], policy)
        result = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        prefix, base = result.stdout.split()
        self.assertEqual(os.path.realpath(prefix), os.path.realpath(self.venv))
        self.assertNotEqual(prefix, base)

    def test_the_relay_forwarder_runs_on_the_resolved_interpreter_and_the_venv_is_kept(self):
        python = self.make_real_venv()
        hidden = os.path.realpath(self.base)  # as /tmp is hidden on Linux
        relay = types.SimpleNamespace(dir=str(self.home), hosts_file=None, port=3001,
                                      path=str(self.home / "relay.sock"))
        policy = sandboxrun.Policy(writable=(), deny_write=(), deny_read=(), network="none",
                                   relay=relay)
        with mock.patch.object(sandboxrun, "_hidden_dirs", return_value=[hidden]), \
                mock.patch.object(sandboxrun.sys, "executable", str(python)), \
                mock.patch.object(sandboxrun.sys, "prefix", str(self.venv)):
            argv = sandboxrun._bwrap_argv(["cli"], policy)
        real = os.path.realpath(self.venv)
        binds = [argv[i + 1] for i, a in enumerate(argv) if a == "--ro-bind"]
        self.assertIn(real, binds)  # the symlinked interpreter's venv stays readable
        forward = argv[argv.index("--") + 1:]
        self.assertEqual(forward[0], os.path.realpath(python))  # not the symlink
        self.assertEqual(forward[1:3], ["-I", os.path.realpath(sandboxrun.__file__)])


class TestWorkerReadsTheVenv(Base):
    def test_a_ready_venv_and_its_interpreter_prefix_are_readable(self):
        self.make_venv()
        (self.venv / "pyvenv.cfg").write_text("home = /opt/py/bin\nversion = 3.12\n")
        self.assertEqual(worker._venv_reads(), (self.venv, Path("/opt/py")))

    def test_no_venv_or_an_unfinished_one_adds_nothing(self):
        self.assertEqual(worker._venv_reads(), ())
        self.make_venv(stamp=False)
        self.assertEqual(worker._venv_reads(), ())


if __name__ == "__main__":
    unittest.main()
