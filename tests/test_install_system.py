"""TC2-06: system packages come in ONE command for the detected package manager,
asked once; sudo only at a terminal and only on a yes (`--yes` alone never
authorises it, `--yes-sudo` does); macOS offers xcode-select for git and never
requires Homebrew; re-running compares each managed dependency with its pin.
No network, no sudo: `run` is a fake that records argv and, for the package
command, installs the packages into the facts."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools" / "install"))

import deps  # noqa: E402
import freellmapi  # noqa: E402
import nodeinstall  # noqa: E402
import prereqs  # noqa: E402
import pyvenv  # noqa: E402
import setup  # noqa: E402
import sysdeps  # noqa: E402
import test_install_node as node_tests  # noqa: E402
import test_install_python as shell_tests  # noqa: E402
import test_install_setup as base  # noqa: E402
import test_install_venv as venv_tests  # noqa: E402

BASE_ARGS = ("--accept-terms", "--skip-self-test")
SANDBOX_TOOLS = ("git", "curl", "bwrap", "socat", "tmux")


class SystemBase(base.Base):
    installs = True

    def linux(self, manager="apt", **over):
        """Facts for a Linux box that has nothing a package manager provides."""
        tools = {t: None for t in SANDBOX_TOOLS}
        tools["curl"] = "/usr/bin/curl"
        tools.update(over.pop("tools", {}))
        over.setdefault("sandbox", "none")
        return self.info(platform="linux", distro="debian", manager=manager, tools=tools,
                         **over)

    def fake_run(self, argv, **kwargs):
        """A package command puts what it names into `self.facts`; AppArmor's
        command makes bwrap work."""
        if argv[0] in ("sudo", "apt", "dnf") and self.installs:
            for package in argv:
                for dep in deps.MANIFEST:
                    if dep.packages.get("apt") == package:
                        self.facts["tools"][dep.binaries[0]] = f"/usr/bin/{dep.binaries[0]}"
            self.facts["sandbox"] = "bwrap"
        if argv[:2] == ["sh", "-c"] and "apparmor" in argv[2]:
            self.facts["sandbox"] = "bwrap"
        if argv == ["xcode-select", "--install"]:
            self.facts["tools"]["git"] = "/usr/bin/git"
        return super().fake_run(argv, **kwargs)

    def go(self, engine, *args, facts, **kwargs):
        self.facts = facts
        return self.setup_run("--engine", engine, *BASE_ARGS, *args, info=facts, **kwargs)

    def sudo_calls(self):
        return [c for c in self.calls if c[0] == "sudo"]


PACKAGES = ("git", "bubblewrap", "socat", "tmux")


class TestOneCommand(SystemBase):
    def test_apt_and_dnf_get_one_command_naming_everything_missing(self):
        for manager, expected in (("apt", ["sudo", "apt", "install", "-y", *PACKAGES]),
                                  ("dnf", ["sudo", "dnf", "install", "-y", *PACKAGES]),
                                  ("pacman", ["sudo", "pacman", "-S", "--needed", "--noconfirm",
                                              *PACKAGES]),
                                  ("zypper", ["sudo", "zypper", "--non-interactive", "install",
                                              *PACKAGES])):
            plan = sysdeps.plan(self.linux(manager), "claude")
            self.assertEqual(plan["argv"], expected, manager)
            self.assertEqual(plan["required"], ["git", "bwrap", "socat"])
            self.assertEqual(plan["optional"], ["tmux"])

    def test_the_choice_decides_what_is_required(self):
        self.assertEqual(sysdeps.plan(self.linux(), "free")["required"], ["git", "bwrap"])
        self.assertEqual(sysdeps.plan(self.linux(), "codex")["required"], ["git"])
        # Root needs no sudo.
        self.assertEqual(sysdeps.plan(self.linux(), "codex", root=True)["argv"][:2],
                         ["apt", "install"])

    def test_unknown_package_manager_names_the_packages_and_stops(self):
        before = base.snapshot(self.base)
        code = self.go("claude", "--non-interactive", "--yes", facts=self.linux(manager=None))
        self.assertEqual(code, 1)
        self.assertIn("no supported package manager", self.err)
        self.assertIn("git bubblewrap socat tmux", self.err)
        self.assertEqual(self.calls, [])
        self.assertEqual(base.snapshot(self.base), before)

    def test_without_a_terminal_nothing_runs_even_with_yes_and_yes_sudo(self):
        for flags in ((), ("--yes",), ("--yes-sudo",), ("--yes", "--yes-sudo")):
            code = self.go("claude", "--non-interactive", *flags, facts=self.linux())
            self.assertEqual(code, 1, flags)
            self.assertIn("sudo apt install -y git bubblewrap socat tmux", self.out, flags)
            self.assertIn("--yes-sudo", self.err)
            self.assertEqual(self.calls, [], flags)

    def test_at_a_terminal_a_yes_runs_it_once_and_setup_goes_on(self):
        code = self.go("claude", facts=self.linux(), interactive=True, answers=["y"])
        self.assertEqual(code, 0, self.err)
        self.assertEqual(self.sudo_calls(),
                         [["sudo", "apt", "install", "-y", *PACKAGES]])
        self.assertEqual(len([p for p in self.prompts if "Run it?" in p]), 1)

    def test_at_a_terminal_anything_but_yes_runs_nothing(self):
        for answer in ("n", "", "later"):
            code = self.go("claude", facts=self.linux(), interactive=True, answers=[answer])
            self.assertEqual(code, 1, answer)
            self.assertEqual(self.sudo_calls(), [], answer)
            self.assertIn("Nothing was changed", self.err)

    def test_yes_alone_does_not_authorise_sudo_at_a_terminal(self):
        code = self.go("claude", "--yes", facts=self.linux(), interactive=True, answers=["n"])
        self.assertEqual(code, 1)
        self.assertEqual(self.sudo_calls(), [])
        self.assertTrue(any("Run it?" in p for p in self.prompts))  # it still asked

    def test_yes_sudo_at_a_terminal_runs_it_without_asking(self):
        code = self.go("claude", "--yes-sudo", facts=self.linux(), interactive=True)
        self.assertEqual(code, 0, self.err)
        self.assertEqual(len(self.sudo_calls()), 1)
        self.assertFalse(any("Run it?" in p for p in self.prompts))

    def test_root_runs_it_without_sudo_on_yes(self):
        with mock.patch("os.geteuid", return_value=0):
            code = self.go("claude", "--non-interactive", "--yes", facts=self.linux())
        self.assertEqual(code, 0, self.err)
        self.assertEqual([c for c in self.calls if c[0] == "apt"],
                         [["apt", "install", "-y", *PACKAGES]])
        self.assertEqual(self.sudo_calls(), [])

    def test_a_command_that_leaves_something_missing_stops_setup(self):
        self.installs = False  # the command "succeeds" and installs nothing
        code = self.go("claude", "--yes-sudo", facts=self.linux(), interactive=True)
        self.assertEqual(code, 1)
        self.assertIn("still not found", self.err)

    def test_dry_run_shows_the_command_and_runs_nothing(self):
        code = self.go("claude", "--dry-run", facts=self.linux())
        self.assertEqual(code, 1)  # the prerequisites it lists are still missing
        self.assertIn("would ask before running it", self.out)
        self.assertIn("sudo apt install -y git bubblewrap socat tmux", self.out)
        self.assertEqual(self.sudo_calls(), [])

    def test_tmux_alone_is_optional_and_never_stops_setup(self):
        facts = self.linux(tools={"git": "/usr/bin/git", "curl": "/usr/bin/curl"})
        code = self.go("codex", "--non-interactive", facts=facts)
        self.assertEqual(code, 0, self.err)
        self.assertIn("tmux (optional)", self.out)
        self.assertEqual(self.calls[0][0] == "sudo", False)

    def test_nothing_missing_prints_and_runs_nothing(self):
        facts = self.linux(tools={t: f"/usr/bin/{t}" for t in SANDBOX_TOOLS}, sandbox="bwrap")
        code = self.go("claude", "--non-interactive", facts=facts)
        self.assertEqual(code, 0, self.err)
        self.assertNotIn("System packages", self.out)
        self.assertEqual(self.sudo_calls(), [])


class TestAppArmor(SystemBase):
    def facts_with_bwrap(self):
        return self.linux(tools={t: f"/usr/bin/{t}" for t in SANDBOX_TOOLS})

    def test_offered_the_same_way_as_one_command(self):
        os.environ["MY_KEY"] = base.KEY
        code = self.go("free", "--key-env", "MY_KEY", facts=self.facts_with_bwrap(),
                       interactive=True, answers=["y", "n"], keys=[base.KEY])
        self.assertEqual(code, 0, self.err)
        ran = [c for c in self.calls if c[:2] == ["sh", "-c"] and "apparmor" in c[2]]
        self.assertEqual(ran, [sysdeps.apparmor_argv()])
        self.assertTrue(any("Run it?" in p for p in self.prompts))

    def test_without_a_terminal_it_is_not_run_and_the_fix_is_listed(self):
        os.environ["MY_KEY"] = base.KEY
        code = self.go("free", "--key-env", "MY_KEY", "--non-interactive", "--yes-sudo",
                       facts=self.facts_with_bwrap())
        self.assertEqual(code, 1)
        self.assertEqual([c for c in self.calls if "apparmor" in " ".join(c)], [])
        self.assertIn("apparmor", self.out)  # the prerequisite row's fix


class TestMacOS(SystemBase):
    def mac(self, **tools):
        return self.info(platform="macos", manager=None, tools=tools)

    def test_git_missing_offers_xcode_select_and_says_to_rerun(self):
        code = self.go("codex", "--yes", "--non-interactive", facts=self.mac(git=None))
        self.assertEqual(code, 1)
        self.assertEqual([c for c in self.calls if c[0] == "xcode-select"],
                         [["xcode-select", "--install"]])
        self.assertIn("re-run setup after it finishes", self.err)
        self.assertEqual(self.sudo_calls(), [])  # never sudo on a Mac

    def test_git_missing_without_a_yes_is_shown_not_run(self):
        code = self.go("codex", "--non-interactive", facts=self.mac(git=None))
        self.assertEqual(code, 1)
        self.assertEqual(self.calls, [])
        self.assertIn("xcode-select --install", self.out)

    def test_tmux_missing_is_not_an_error_and_brew_is_not_offered_without_brew(self):
        code = self.go("codex", "--yes", "--non-interactive", facts=self.mac(tmux=None))
        self.assertEqual(code, 0, self.err)
        self.assertIn("gallery is unavailable", self.out)
        self.assertNotIn("brew", self.out)
        self.assertEqual([c for c in self.calls if c[0] == "brew"], [])

    def test_brew_is_offered_for_tmux_only_when_it_is_on_path(self):
        self.stub("brew")
        code = self.go("codex", "--non-interactive", facts=self.mac(tmux=None))
        self.assertEqual(code, 0, self.err)
        self.assertIn("brew install tmux", self.out)
        self.assertEqual([c for c in self.calls if c[0] == "brew"], [])  # no yes: not run
        code = self.go("codex", "--yes", "--non-interactive", facts=self.mac(tmux=None))
        self.assertEqual([c for c in self.calls if c[0] == "brew"], [["brew", "install", "tmux"]])
        self.assertEqual(code, 0, self.err)

    def test_codex_prefers_npm_over_brew_even_with_brew(self):
        self.stub("brew")
        argvs = [a[0] for _, a, _ in setup.engines.commands("codex", "macos")]
        self.assertEqual(argvs, ["npm", "brew"])


class TestNothingMissingPrintsNoHomebrew(SystemBase):
    def test_no_prerequisite_fix_asks_for_brew(self):
        for platform in ("macos", "linux"):
            rows = prereqs.check("free", self.info(
                platform=platform, python=(3, 9, 6), tomllib=False,
                tools={"git": None}, node_problems=["node not found: x"]))
            for row in rows:
                self.assertNotIn("brew", row["fix"])


class TestCheckTable(SystemBase):
    def versions(self, **over):
        seen = {d.name: {"found": "1.0", "own": None} for d in deps.MANIFEST}
        seen["python"]["found"] = "3.12.3"
        seen["node"] = {"found": "22.12.0", "own": None}
        seen["npm"] = {"found": "10.9.0", "own": None}
        seen.update(over)
        return seen

    def rows(self, engine="free", platform="linux", **over):
        tools = {b: f"/usr/bin/{b}" for b in deps.binaries()}
        info = self.info(platform=platform, tools=tools, versions=self.versions(**over))
        return {r["name"]: r for r in prereqs.report(engine, info)}

    def test_the_whole_manifest_for_this_platform_with_a_status_each(self):
        rows = self.rows()
        self.assertEqual(set(rows), {d.name for d in deps.MANIFEST
                                     if deps.applies(d, "linux")})
        self.assertTrue({r["status"] for r in rows.values()} <= set(deps.STATUSES))
        self.assertNotIn("launchd", rows)
        self.assertIn("launchd", self.rows(platform="macos"))
        for row in rows.values():
            self.assertEqual(set(row), {"name", "needed_by", "found", "status"})

    def test_each_status(self):
        rows = self.rows(
            PyYAML={"found": None, "own": None},                     # managed, missing
            uv={"found": "0.9.0", "own": "0.9.0"},                   # managed, older than the pin
            git={"found": None, "own": None},                        # system, needed
            tmux={"found": None, "own": None},                       # system, optional
            node={"found": "22.1.0", "own": "22.1.0"})               # managed copy in use, older
        self.assertEqual(rows["PyYAML"]["status"], "will install")
        self.assertEqual(rows["uv"]["status"], "will upgrade")
        self.assertEqual(rows["git"]["status"], "needs system package")
        self.assertEqual(rows["tmux"]["status"], "optional missing")
        self.assertEqual(rows["node"]["status"], "will upgrade")
        self.assertEqual(rows["python"]["status"], "ok")
        self.assertEqual(rows["curl"]["status"], "ok")

    def test_a_system_node_that_meets_the_minimum_is_ok_not_replaced(self):
        row = self.rows(node={"found": "20.18.0", "own": None})["node"]
        self.assertEqual(row["status"], "ok")

    def test_the_table_prints_through_setup_check(self):
        tools = {b: f"/usr/bin/{b}" for b in deps.binaries()}
        info = self.info(platform="linux", tools=tools, versions=self.versions())
        self.assertEqual(self.setup_run("--check", "--engine", "claude", info=info), 0)
        header = self.out.splitlines()[0].split()
        self.assertEqual(header[:3], ["dependency", "needed", "by"])
        self.assertIn("socat", self.out)
        self.assertEqual(self.calls, [])


class TestUpgrades(SystemBase):
    def test_venv_packages_say_ok_or_upgraded(self):
        pins = {n: v for n, v in pyvenv.pins().items()}
        self.assertEqual(pyvenv.changes(pins), [f"{n} ok ({v})" for n, v in pins.items()])
        older = {n: "0.0.1" for n in pins}
        after = pins
        self.assertEqual(pyvenv.changes(older, after),
                         [f"upgraded {n} 0.0.1 -> {v}" for n, v in pins.items()])
        self.assertEqual(pyvenv.changes({}, after),
                         [f"installed {n} {v}" for n, v in pins.items()])

    def test_a_stale_venv_is_upgraded_in_place_and_reports_it(self):
        env = mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.chome)})
        env.start()
        self.addCleanup(env.stop)
        venv = pyvenv.venv_dir()
        (venv / "bin").mkdir(parents=True)
        (venv / "pyvenv.cfg").write_text("home = /usr/bin\n")
        run = venv_tests.FakeRun(versions={n: "0.0.1" for n in pyvenv.pins()})
        lines = pyvenv.install(run, venv)
        # FakeRun's listing is fixed, so "after" shows the old versions: the
        # pip command ran, which is what upgrades; the lines carry the change.
        self.assertTrue(any(c[1:3] == ["-m", "pip"] for c in run.calls))
        self.assertEqual(len(lines), len(pyvenv.pins()))

    def test_a_venv_built_from_an_older_python_is_rebuilt(self):
        env = mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.chome)})
        env.start()
        self.addCleanup(env.stop)
        venv = pyvenv.venv_dir()
        (venv / "bin").mkdir(parents=True)
        (venv / pyvenv.STAMP).write_text(pyvenv.digest() + "\n")
        (venv / "pyvenv.cfg").write_text("home = /usr/bin\nversion = 3.9.6\n")
        run = venv_tests.FakeRun()
        self.assertEqual(pyvenv.status(run, venv)["state"], "outdated")
        pyvenv.install(run, venv)
        self.assertIn("--clear", next(c for c in run.calls if "venv" in c))

    def test_re_run_with_a_current_venv_changes_nothing(self):
        env = mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.chome)})
        env.start()
        self.addCleanup(env.stop)
        venv = pyvenv.venv_dir()
        (venv / "bin").mkdir(parents=True)
        (venv / "pyvenv.cfg").write_text("home = /usr/bin\n")
        (venv / pyvenv.STAMP).write_text(pyvenv.digest() + "\n")
        before = base.snapshot(venv)
        run = venv_tests.FakeRun(versions=pyvenv.pins())
        lines = pyvenv.install(run, venv)
        self.assertEqual(lines, [f"{n} ok ({v})" for n, v in pyvenv.pins().items()])
        self.assertEqual(run.calls[1:], [])
        self.assertEqual(base.snapshot(venv), before)


class TestFreeLLMAPIUpgrade(SystemBase):
    def checkout(self, head):
        dest = self.chome / "freellmapi"
        (dest / ".git").mkdir(parents=True)
        (dest / "server" / "dist").mkdir(parents=True)
        (dest / "server" / "dist" / "index.js").write_text("")
        (dest / ".env").write_text("HOST=127.0.0.1\nPORT=3001\n")
        self.head = head
        return dest

    def fake_run(self, argv, **kwargs):
        if argv[-2:] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(argv, 0, self.head + "\n", "")
        return super().fake_run(argv, **kwargs)

    def setting(self):
        args = setup.parser().parse_args([])
        return setup.Setup(args, None, None, self.fake_run, False, None)

    def test_at_the_pin_and_built_nothing_runs(self):
        dest = self.checkout(freellmapi.PINNED_COMMIT)
        self.setting().install_freellmapi(freellmapi, dest, 3001)
        self.install.assert_not_called()
        self.assertEqual(self.calls, [])
        self.assertIn(f"FreeLLMAPI ok ({freellmapi.PINNED_COMMIT[:12]})", self.out_text())

    def test_an_older_commit_is_moved_to_the_pin_and_says_so(self):
        dest = self.checkout("a" * 40)
        self.setting().install_freellmapi(freellmapi, dest, 3001)
        self.install.assert_called_once()
        self.assertIn(f"upgraded FreeLLMAPI {'a' * 12} -> {freellmapi.PINNED_COMMIT[:12]}",
                      self.out_text())

    def test_missing_is_installed(self):
        self.head = ""
        self.setting().install_freellmapi(freellmapi, self.chome / "freellmapi", 3001)
        self.install.assert_called_once()
        self.assertIn(f"installed FreeLLMAPI {freellmapi.PINNED_COMMIT[:12]}", self.out_text())

    def out_text(self):
        return self._captured.getvalue()

    def setUp(self):
        super().setUp()
        import contextlib
        import io
        self._captured = io.StringIO()
        redirect = contextlib.redirect_stdout(self._captured)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)


class TestManagedNodeUpgrade(node_tests.NodeBase):
    OLD = "22.1.0"

    def fake_run(self, argv, **kwargs):
        if argv[-1] == "--version" and Path(argv[0]).name == "node" and Path(argv[0]).is_absolute():
            return setup.subprocess.CompletedProcess(argv, 0, f"v{self.node_version}\n", "")
        return super().fake_run(argv, **kwargs)

    def run_it(self, *args, **kwargs):
        """Node on PATH is out of range; Company OS's own is in use."""
        return self.run_free("--yes", "--non-interactive", "--accept-terms", *args,
                             problems=[], **kwargs)

    def test_an_older_managed_node_is_replaced_and_says_so(self):
        self.put_managed()
        self.node_version = self.OLD
        self.assertEqual(self.run_it(), 0, self.err)
        self.assertIn(f"upgraded node {self.OLD} -> {nodeinstall.NODE_VERSION}", self.out)
        self.assertEqual(self.fetched, [f"{node_tests.BASE_URL}/SHASUMS256.txt",
                                        f"{node_tests.BASE_URL}/{self.name}"])

    def test_a_current_managed_node_is_left_alone(self):
        self.put_managed()
        self.node_version = nodeinstall.NODE_VERSION
        before = base.snapshot(self.managed)
        self.assertEqual(self.run_it(), 0, self.err)
        self.assertIn(f"node ok ({nodeinstall.NODE_VERSION})", self.out)
        self.assertEqual(self.fetched, [])
        self.assertEqual(base.snapshot(self.managed), before)

    def test_declining_keeps_the_old_one_and_goes_on(self):
        self.put_managed()
        self.node_version = self.OLD
        os.environ["MY_KEY"] = base.KEY
        code = self.setup_run("--engine", "free", "--key-env", "MY_KEY", "--skip-self-test",
                              "--accept-terms", "--non-interactive",
                              info=self.info(node_problems=[]))
        self.assertEqual(code, 0, self.err)
        self.assertIn(f"kept node {self.OLD}", self.out)
        self.assertEqual(self.fetched, [])


class TestShellUpgrades(shell_tests.Base):
    """install.sh compares the uv and Python it installed earlier with its pins."""

    def uv(self, version):
        return self.stub(self.machine / "bin" / "uv",
                         f'[ "$1" = --version ] && echo "uv {version} (abc 2026-01-01)" && exit 0\n'
                         f'echo "uv $* [dir=$UV_PYTHON_INSTALL_DIR]" >> "{self.log}"\n'
                         f'mkdir -p "$UV_PYTHON_INSTALL_DIR/cpython-3.12.4-linux-x86_64-gnu/bin"\n'
                         f'cp "{self.base}/py312" '
                         f'"$UV_PYTHON_INSTALL_DIR/cpython-3.12.4-linux-x86_64-gnu/bin/python3"')

    def python(self, version):
        return self.stub(self.machine / "python" / f"cpython-{version}-linux-x86_64-gnu"
                         / "bin" / "python3",
                         f'[ "$1" = -c ] && exit 0\necho "managed {version} $*" >> "{self.log}"')

    def setUp(self):
        super().setUp()
        self.stub(self.base / "py312", f'[ "$1" = -c ] && exit 0\necho "managed 3.12.4 $*" '
                                       f'>> "{self.log}"')
        self.old_python()
        self.new_python()  # a system python3 that meets the minimum
        shell_tests_cp = shell_tests.shutil.which("cp")
        (self.bin / "cp").symlink_to(shell_tests_cp)

    def test_an_older_uv_is_upgraded_in_place(self):
        self.new_python()
        self.uv("0.9.0")
        self.curl()
        r = self.install("--engine", "free")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"upgraded uv 0.9.0 -> {deps.UV_VERSION}", r.stderr)
        self.assertEqual(len([c for c in self.calls() if c.startswith("curl ")]), 1)

    def test_a_current_uv_and_python_change_nothing(self):
        self.new_python()
        self.uv(deps.UV_VERSION)
        self.python("3.12.4")
        r = self.install("--engine", "free")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"uv ok ({deps.UV_VERSION})", r.stderr)
        self.assertIn("python ok (3.12.4)", r.stderr)
        self.assertNotIn("upgraded", r.stderr)
        self.assertEqual(self.downloads(), [])

    def test_an_older_managed_python_is_upgraded_and_the_venv_stamp_dropped(self):
        self.new_python()
        self.uv(deps.UV_VERSION)
        self.python("3.11.9")
        stamp = self.machine / "venv" / ".company-ready"
        stamp.parent.mkdir(parents=True)
        stamp.write_text("x")
        r = self.install("--engine", "free")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("upgraded python 3.11.9 -> 3.12.4", r.stderr)
        self.assertFalse(stamp.exists())
        self.assertTrue(any(c.startswith("uv python install --no-bin 3.12")
                            for c in self.calls()))

    def test_a_dry_run_only_says_what_it_would_do(self):
        self.new_python()
        self.uv("0.9.0")
        self.python("3.11.9")
        r = self.install("--dry-run", "--engine", "free")
        self.assertIn(f"would upgrade uv 0.9.0 -> {deps.UV_VERSION}", r.stderr)
        self.assertIn("would upgrade python 3.11.9 -> 3.12", r.stderr)
        self.assertEqual(self.downloads(), [])

    def test_a_system_python_with_no_managed_copy_is_used_and_nothing_is_installed(self):
        self.new_python()
        r = self.install("--engine", "free")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("uv", r.stderr)
        self.assertEqual(self.downloads(), [])

    def test_the_newest_managed_python_runs_setup(self):
        self.python("3.11.9")
        self.python("3.12.4")
        self.uv(deps.UV_VERSION)
        for tool in ("python3",):
            (self.bin / tool).unlink()
        r = self.install("--engine", "free")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("managed 3.12.4", self.log.read_text())

    def test_no_curl_stops_at_the_first_line_of_work(self):
        (self.bin / "curl").unlink()
        r = self.install("--engine", "free")
        self.assertEqual(r.returncode, 1)
        self.assertIn(deps.STOP_MESSAGES["curl"], r.stderr)
        self.assertEqual(self.calls(), [])

    def test_check_and_help_need_no_curl(self):
        (self.bin / "curl").unlink()
        self.old_python()
        r = self.install("--check")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("python: not found", r.stderr)
        self.assertNotIn(deps.STOP_MESSAGES["curl"], r.stderr)


if __name__ == "__main__":
    unittest.main()
