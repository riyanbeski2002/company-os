"""TC2-04: install.sh finds a Python 3.11+ or, after one question, installs
Python 3.12 for Company OS alone with uv. No network: PATH holds shims for
python3, curl (which "downloads" a fake uv installer) and the tools install.sh
uses, so a real python3.x or uv on the machine cannot change the outcome."""

import os
import pty
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASH = shutil.which("bash")
# What install.sh itself runs (the installer runs under `sh`).
TOOLS = ("uname", "dirname", "mkdir", "rm", "sh", "cat", "printf", "echo", "chmod")
UV_VERSION = "0.10.8"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        self.home = self.base / "home"
        self.machine = self.home / ".company"
        self.bin = self.base / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        self.log = self.base / "log"
        self.log.touch()
        for tool in TOOLS:
            found = shutil.which(tool)
            if found:
                (self.bin / tool).symlink_to(found)
        self.stub(self.bin / "curl", "exit 0")  # install.sh stops without one (self.curl() replaces it)

    def stub(self, path: Path, body: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def old_python(self):
        self.stub(self.bin / "python3",
                  f'echo "python3 $*" >> "{self.log}"\n'
                  '[ "$1" = -V ] && echo "Python 3.9.6" && exit 0\nexit 1')

    def new_python(self, name="python3"):
        self.stub(self.bin / name, f'[ "$1" = -c ] && exit 0\necho "{name} $*" >> "{self.log}"')

    def managed_python(self):
        """What `uv python install` leaves in the machine home."""
        return self.stub(self.machine / "python" / "cpython-3.12.4-linux-x86_64-gnu" / "bin" / "python3",
                         f'[ "$1" = -c ] && exit 0\necho "managed $*" >> "{self.log}"')

    def curl(self, fail=False):
        """Writes a fake uv installer to the -o path; the installer drops a uv."""
        installer = (f'echo "installer UV_UNMANAGED_INSTALL=$UV_UNMANAGED_INSTALL '
                     f'UV_NO_MODIFY_PATH=$UV_NO_MODIFY_PATH" >> "{self.log}"\n')
        body = (f'echo "curl $*" >> "{self.log}"\n'
                + ('exit 22\n' if fail else
                   'while [ $# -gt 0 ]; do [ "$1" = -o ] && out="$2"; shift; done\n'
                   f"cat > \"$out\" <<'INSTALLER'\n{installer}"
                   'mkdir -p "$UV_UNMANAGED_INSTALL"\n'
                   f"cat > \"$UV_UNMANAGED_INSTALL/uv\" <<'UV'\n{self.uv_script()}UV\n"
                   'chmod +x "$UV_UNMANAGED_INSTALL/uv"\nINSTALLER\n'))
        return self.stub(self.bin / "curl", body)

    def uv_script(self) -> str:
        managed = "$UV_PYTHON_INSTALL_DIR/cpython-3.12.4-linux-x86_64-gnu/bin"
        return (f'#!/bin/sh\n[ "$1" = --version ] && exit 0\necho "uv $* [dir=$UV_PYTHON_INSTALL_DIR]" >> "{self.log}"\n'
                f'[ "$1 $2" = "python install" ] || exit 0\nmkdir -p "{managed}"\n'
                f'cat > "{managed}/python3" <<\'PY\'\n#!/bin/sh\n[ "$1" = -c ] && exit 0\n'
                f'echo "managed $*" >> "{self.log}"\nPY\nchmod +x "{managed}/python3"\n')

    def env(self):
        return {"PATH": str(self.bin), "HOME": str(self.home), "COMPANY_HOME": str(self.machine)}

    def install(self, *args, stdin=subprocess.DEVNULL):
        return subprocess.run([BASH, str(ROOT / "install.sh"), *args], capture_output=True,
                              text=True, env=self.env(), stdin=stdin)

    def install_on_tty(self, answer: str, *args):
        """Runs install.sh with a pseudo-terminal as stdin, typing `answer`."""
        try:
            master, slave = pty.openpty()
        except OSError as exc:  # a sandbox without pseudo-terminals
            self.skipTest(f"no pseudo-terminal: {exc}")
        try:
            os.write(master, answer.encode())
            return subprocess.run([BASH, str(ROOT / "install.sh"), *args], capture_output=True,
                                  text=True, env=self.env(), stdin=slave)
        finally:
            os.close(master)
            os.close(slave)

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()

    def downloads(self) -> list[str]:
        return [c for c in self.calls() if c.startswith("curl ") or c.startswith("uv python")]

    def setup_py(self):
        return str(ROOT / "tools" / "install" / "setup.py")


class TestOffer(Base):
    def test_old_python_yes_runs_the_uv_steps_in_order_then_setup_under_the_managed_python(self):
        self.old_python()
        self.curl()
        r = self.install("--yes", "--engine", "free")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = [c for c in self.calls() if not c.startswith("python3")]
        self.assertEqual(len(calls), 4, calls)
        self.assertRegex(calls[0], rf"^curl .*-o {self.machine}/bin/\S+ https://astral\.sh/uv/{UV_VERSION}/install\.sh$")
        self.assertEqual(calls[1], f"installer UV_UNMANAGED_INSTALL={self.machine}/bin UV_NO_MODIFY_PATH=1")
        self.assertEqual(calls[2], f"uv python install --no-bin 3.12 [dir={self.machine}/python]")
        self.assertEqual(calls[3], f"managed {self.setup_py()} --yes --engine free")
        self.assertIn("astral.sh", r.stderr)
        self.assertIn("python-build-standalone", r.stderr)

    def test_nothing_outside_the_machine_home_is_written(self):
        self.old_python()
        self.curl()
        self.install("--yes")
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".company"])
        self.assertFalse((self.machine / "bin" / "uv-installer.sh").exists())

    def test_the_default_answer_at_a_terminal_is_yes(self):
        self.old_python()
        self.curl()
        r = self.install_on_tty("\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Install Python 3.12 for Company OS only (no admin rights; nothing "
                      "system-wide changes) using uv from astral.sh? [Y/n]", r.stderr)
        self.assertEqual(len(self.downloads()), 2)

    def test_no_prints_the_manual_fixes_and_changes_nothing(self):
        self.old_python()
        self.curl()
        r = self.install_on_tty("n\n")
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, r"(python\.org|apt install python|dnf install python)")
        self.assertIn("nothing was changed", r.stderr)
        self.assertEqual(self.downloads(), [])
        self.assertFalse(self.machine.exists())

    def test_no_terminal_and_no_yes_means_no(self):
        self.old_python()
        self.curl()
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertIn("no --yes", r.stderr)
        self.assertRegex(r.stderr, r"(python\.org|apt install python|dnf install python)")
        self.assertEqual(self.downloads(), [])

    def test_non_interactive_without_yes_means_no_even_at_a_terminal(self):
        self.old_python()
        self.curl()
        r = self.install_on_tty("y\n", "--non-interactive")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.downloads(), [])

    def test_non_interactive_yes_installs(self):
        self.old_python()
        self.curl()
        r = self.install("--non-interactive", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.downloads()), 2)

    def test_no_python3_at_all_is_offered_too(self):
        self.curl()
        r = self.install("--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"managed {self.setup_py()} --yes", self.calls())

    def test_dry_run_prints_the_steps_and_runs_none(self):
        self.old_python()
        self.curl()
        r = self.install("--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"https://astral.sh/uv/{UV_VERSION}/install.sh", r.stderr)
        self.assertIn(f"{self.machine}/python", r.stderr)
        self.assertEqual(self.downloads(), [])
        self.assertFalse(self.machine.exists())


class TestNoOffer(Base):
    def test_python_3_12_on_path_means_no_offer(self):
        self.new_python("python3.12")
        self.curl()
        r = self.install("--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), [f"python3.12 {self.setup_py()} --yes"])
        self.assertNotIn("Install Python", r.stderr)

    def test_the_search_order_after_python3_is_3_13_3_12_3_11(self):
        for name in ("python3.11", "python3.13", "python3.12"):
            self.new_python(name)
        self.install()
        self.assertEqual(self.calls()[0].split()[0], "python3.13")

    def test_the_ready_venv_comes_before_the_managed_python_and_python3(self):
        self.new_python()
        self.managed_python()
        self.stub(self.machine / "venv" / "bin" / "python",
                  f'[ "$1" = -c ] && exit 0\necho "venv $*" >> "{self.log}"')
        (self.machine / "venv" / ".company-ready").write_text("x\n")
        self.install()
        self.assertEqual(self.calls()[0].split()[0], "venv")

    def test_a_managed_python_is_reused_without_a_download(self):
        self.old_python()
        self.curl()
        self.managed_python()
        r = self.install("--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.downloads(), [])
        self.assertIn(f"managed {self.setup_py()} --yes", self.calls())

    def test_a_second_run_reuses_what_the_first_installed(self):
        self.old_python()
        self.curl()
        self.assertEqual(self.install("--yes").returncode, 0)
        self.log.write_text("")
        r = self.install("--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.downloads(), [])
        self.assertEqual(self.calls(), [f"managed {self.setup_py()} --yes"])

    def test_an_installed_uv_is_reused_and_only_python_is_downloaded(self):
        self.old_python()
        self.curl()
        self.stub(self.machine / "bin" / "uv", self.uv_script().split("\n", 1)[1])
        r = self.install("--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.downloads(), [f"uv python install --no-bin 3.12 [dir={self.machine}/python]"])
        self.assertIn("reusing", r.stderr)


class TestFailures(Base):
    def test_a_failed_uv_download_prints_the_fixes_and_exits_non_zero(self):
        self.old_python()
        self.curl(fail=True)
        r = self.install("--yes")
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not download", r.stderr)
        self.assertRegex(r.stderr, r"(python\.org|apt install python|dnf install python)")
        self.assertFalse((self.machine / "bin" / "uv").exists())

    def test_a_failed_python_install_says_what_stays_downloaded_and_where(self):
        self.old_python()
        self.curl()
        # The installer's uv fails on `python install`.
        self.stub(self.bin / "curl", self.curl_with_failing_uv())
        r = self.install("--yes")
        self.assertEqual(r.returncode, 1)
        self.assertIn("uv python install 3.12 failed", r.stderr)
        self.assertRegex(r.stderr, r"(python\.org|apt install python|dnf install python)")
        self.assertIn(f"rm -rf {self.machine}/bin", r.stderr)

    def curl_with_failing_uv(self) -> str:
        return (f'while [ $# -gt 0 ]; do [ "$1" = -o ] && out="$2"; shift; done\n'
                "cat > \"$out\" <<'INSTALLER'\nmkdir -p \"$UV_UNMANAGED_INSTALL\"\n"
                "printf '#!/bin/sh\\n[ \"$1\" = --version ] && exit 0\\nexit 1\\n' > \"$UV_UNMANAGED_INSTALL/uv\"\n"
                "chmod +x \"$UV_UNMANAGED_INSTALL/uv\"\nINSTALLER\n")


class TestScript(unittest.TestCase):
    def test_nothing_runs_sudo_or_brew_install_or_touches_a_shell_profile(self):
        text = (ROOT / "install.sh").read_text(encoding="utf-8")
        code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        for word in ("sudo ", "brew install", ".zshrc", ".bashrc", ".profile"):
            self.assertNotIn(word, "\n".join(
                l for l in code.splitlines() if "echo" not in l and "printf" not in l), word)

    def test_the_uv_release_is_pinned_in_the_installer_url(self):
        text = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn(f"UV_VERSION={UV_VERSION}", text)
        self.assertIn("https://astral.sh/uv/$UV_VERSION/install.sh", text)


if __name__ == "__main__":
    unittest.main()
