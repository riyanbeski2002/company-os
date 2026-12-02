"""TA-08: tools/install/prereqs.py. `check` runs on injected facts; `gather`
runs against stub binaries on a temp PATH."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "install"))
sys.path.insert(0, str(ROOT / "tools" / "company"))

import prereqs  # noqa: E402

ENGINES = ("free", "byok", "claude", "codex", "agy")


def info(**over) -> dict:
    return {"platform": "linux", "distro": "debian", "python": (3, 12, 3), "tomllib": True,
            "venv_module": True, "venv": {"state": "ok", "path": "/home/u/.company/venv"},
            "git": "/usr/bin/git",
            "node_problems": [], "sandbox": "bwrap", "bwrap": "/usr/bin/bwrap",
            "socat": "/usr/bin/socat", "root": "/home/u/.company-os", "cwd": "/home/u",
            **over}


def failed(rows) -> dict:
    return {r["name"]: r["fix"] for r in rows if not r["ok"]}


class TestCheck(unittest.TestCase):
    def test_a_good_machine_passes_for_every_engine_with_the_row_shape(self):
        for platform in ("macos", "linux", "wsl2"):
            for engine in ENGINES:
                rows = prereqs.check(engine, info(platform=platform))
                for row in rows:
                    self.assertEqual(set(row), {"name", "ok", "found", "fix"})
                self.assertEqual(failed(rows), {}, (platform, engine))
                self.assertEqual([r["fix"] for r in rows if r["fix"]], [], (platform, engine))

    def test_old_python(self):
        fixes = failed(prereqs.check("codex", info(python=(3, 10, 12), tomllib=False,
                                                   platform="macos")))
        self.assertIn("brew install python@3.12", fixes["python3 >= 3.11"])

    def test_no_one_is_told_to_install_pyyaml(self):
        # Setup puts it in the private venv (tests/test_install_venv.py).
        for platform in ("macos", "linux"):
            rows = prereqs.check("codex", info(platform=platform, venv={"state": "missing",
                                                                        "path": "~/.company/venv"}))
            self.assertEqual(failed(rows), {}, platform)
            self.assertNotIn("PyYAML", " ".join(r["name"] + r["fix"] for r in rows))

    def test_venv_module_missing_on_debian_prints_the_apt_fix(self):
        fixes = failed(prereqs.check("codex", info(venv_module=False,
                                                   venv={"state": "missing", "path": "~/v"})))
        self.assertEqual(fixes["private venv"], "sudo apt install python3-venv")

    def test_missing_git(self):
        self.assertEqual(failed(prereqs.check("agy", info(git=None)))["git"],
                         "sudo apt install git")

    def test_node_is_required_for_free_only(self):
        bad = info(node_problems=["node not found: fix-node", "npm not found: fix-npm"])
        rows = prereqs.check("free", bad)
        self.assertEqual([r["fix"] for r in rows if not r["ok"]],
                         ["node not found: fix-node", "npm not found: fix-npm"])
        for engine in ENGINES[1:]:
            self.assertEqual(failed(prereqs.check(engine, bad)), {}, engine)

    def test_sandbox_on_linux_and_wsl2_for_free_byok_claude(self):
        none = info(sandbox="none", bwrap=None, socat=None)
        for platform in ("linux", "wsl2"):
            for engine in ("free", "byok"):
                fixes = failed(prereqs.check(engine, {**none, "platform": platform}))
                self.assertEqual(fixes, {"bubblewrap sandbox": "sudo apt install bubblewrap"})
            fixes = failed(prereqs.check("claude", {**none, "platform": platform}))
            self.assertEqual(set(fixes), {"bubblewrap sandbox", "socat"})
            self.assertEqual(set(fixes.values()), {"sudo apt install bubblewrap socat"})
        for engine in ("codex", "agy"):
            self.assertEqual(failed(prereqs.check(engine, none)), {})
        self.assertEqual(failed(prereqs.check("claude", {**none, "platform": "macos"})), {})

    def test_installed_but_unusable_bwrap_gets_the_apparmor_fix(self):
        fixes = failed(prereqs.check("byok", info(sandbox="none")))
        self.assertIn("apparmor", fixes["bubblewrap sandbox"])

    def test_wsl2_windows_drive_is_a_warning_not_a_failure(self):
        for key in ("root", "cwd"):
            rows = prereqs.check("codex", info(platform="wsl2", **{key: "/mnt/c/code"}))
            warnings = [r for r in rows if r["fix"]]
            self.assertEqual([(r["name"], r["ok"]) for r in warnings],
                             [("WSL2 filesystem", True)])
        for over in ({"platform": "linux", "cwd": "/mnt/c/code"},
                     {"platform": "wsl2", "cwd": "/mnt/data/code"}):
            self.assertEqual([r for r in prereqs.check("codex", info(**over)) if r["fix"]], [])


class TestGather(unittest.TestCase):
    def test_gather_reads_stub_binaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, version in (("git", "2.0.0"), ("node", "v22.1.0"), ("npm", "10.2.0")):
                path = Path(tmp) / name
                path.write_text(f"#!/bin/sh\necho {version}\n")
                path.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": tmp}), \
                    mock.patch.object(prereqs.engines, "platform_name", return_value="macos"):
                facts = prereqs.gather("free", run=subprocess.run)
        self.assertEqual(facts["git"], str(Path(tmp) / "git"))
        self.assertEqual(facts["node_problems"], [])
        self.assertIsNone(facts["socat"])
        self.assertEqual(failed(prereqs.check("free", facts)), {})

    def test_distro_from_os_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "os-release"
            for text, expected in (('ID=ubuntu\nID_LIKE=debian\n', "debian"),
                                   ('ID=fedora\n', "fedora"),
                                   ('ID="rocky"\nID_LIKE="rhel centos fedora"\n', "fedora"),
                                   ('ID=arch\n', None)):
                path.write_text(text)
                with mock.patch.object(prereqs, "OS_RELEASE", path):
                    self.assertEqual(prereqs.distro(), expected, text)

    def test_prereqs_imports_without_pyyaml(self):
        code = ("import sys; sys.modules['yaml'] = None; "
                f"sys.path.insert(0, {str(ROOT / 'tools' / 'install')!r}); import setup")
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
