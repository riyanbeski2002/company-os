"""TC2-06: tools/install/deps.py is the one list of runtime dependencies. This
scans the code for what it invokes and imports and fails when something is not
listed, and holds the README's requirements table, the pins repeated in
install.sh and the stop messages in the scripts to the manifest. No network,
no sudo: nothing here runs an installer."""

import ast
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "install"))
sys.path.insert(0, str(ROOT / "tools" / "company"))

import deps  # noqa: E402
import engines  # noqa: E402
import freellmapi  # noqa: E402
import nodecheck  # noqa: E402
import prereqs  # noqa: E402
import pyvenv  # noqa: E402

# A call that runs a binary named by its first argument's first element.
_RUNNERS = re.compile(r"^(run|Popen|check_output|check_call|call|captured|must_run|wrap_argv|"
                      r"_run|_git|exec\w*|spawn\w*)$")
_SHELL_KEYWORDS = {"if", "then", "else", "elif", "fi", "for", "do", "done", "case", "esac",
                   "while", "until", "in", "function", "select", "{", "}", "!"}
SHELL_FILES = ("install.sh", "get.sh", "bin/company", "tools/test.sh",
               "tools/check_rea_updates.sh", "tools/mkfixture.sh", "tools/git-hooks/pre-commit")


def python_sources() -> list[Path]:
    return sorted(p for d in ("tools", "hooks") for p in (ROOT / d).rglob("*.py")
                  if "__pycache__" not in p.parts)


def call_name(node: ast.Call) -> str:
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def python_binaries(tree: ast.AST) -> set[str]:
    """Binaries a module looks up or runs by a literal name: shutil.which("x"),
    run(["x", ...]), os.exec*("x", ...)."""
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        name, first = call_name(node), node.args[0]
        if name == "which" and isinstance(first, ast.Constant) and isinstance(first.value, str):
            found.add(first.value)
        elif name.startswith("exec") and isinstance(first, ast.Constant) \
                and isinstance(first.value, str):
            found.add(first.value)
        elif (_RUNNERS.match(name) and isinstance(first, (ast.List, ast.Tuple)) and first.elts
              and isinstance(first.elts[0], ast.Constant) and isinstance(first.elts[0].value, str)):
            found.add(first.elts[0].value)
    return found


def local_modules() -> set[str]:
    return {p.stem for d in ("tools", "hooks") for p in (ROOT / d).rglob("*.py")} \
        | {p.parent.name for d in ("tools", "hooks") for p in (ROOT / d).rglob("__init__.py")}


def third_party_imports(tree: ast.AST) -> set[str]:
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            mods.add(node.module.split(".")[0])
    return {m for m in mods if m not in sys.stdlib_module_names and m not in local_modules()}


def shell_binaries(text: str) -> set[str]:
    """Commands a shell script runs: `command -v x`, and the first word of each
    statement (quoted strings, arithmetic, tests and here-documents set aside)."""
    text = re.sub(r"\\\n\s*", " ", text)  # a continued line is one statement
    functions = set(re.findall(r"^\s*([A-Za-z_][\w-]*)\s*\(\)", text, re.M))
    out, heredoc = set(), None
    for line in text.splitlines():
        if heredoc:
            heredoc = None if line.strip() == heredoc else heredoc
            continue
        line = line.strip()
        marker = re.search(r"<<-?\s*['\"]?(\w+)['\"]?", line)
        if marker:
            heredoc = marker.group(1)
        if not line or line.startswith("#"):
            continue
        out |= set(re.findall(r"command -v ([\w.+-]+)", line))
        line = re.sub(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'', "Q", line)
        line = re.sub(r"\(\(.*?\)\)|\[\[.*?\]\]|\$\{[^}]*\}", "Q", line)
        line = re.sub(r"\s#.*$", "", line)
        for word in re.findall(r"(?:^|[|;&(]|\$\()\s*([A-Za-z0-9_./+-]+)(?=\s|$|;)", line):
            if (word not in _SHELL_KEYWORDS and word not in functions and word != "Q"
                    and not word.lstrip("-").isdigit() and not word.startswith("-")):
                out.add(word)
    return out


ALLOWED = deps.binaries() | deps.BUILTIN_BINARIES | deps.PROBED_ONLY


class TestDrift(unittest.TestCase):
    def test_every_binary_the_code_invokes_is_in_the_manifest(self):
        unlisted = {}
        for path in python_sources():
            for binary in python_binaries(ast.parse(path.read_text(encoding="utf-8"))) - ALLOWED:
                unlisted.setdefault(binary, []).append(str(path.relative_to(ROOT)))
        for name in SHELL_FILES:
            for binary in shell_binaries((ROOT / name).read_text(encoding="utf-8")) - ALLOWED:
                unlisted.setdefault(binary, []).append(name)
        self.assertEqual(unlisted, {}, "add these to tools/install/deps.py (who needs it, "
                                       "minimum, platforms, how setup provides it)")

    def test_every_third_party_import_is_in_the_manifest(self):
        unlisted = {}
        for path in python_sources():
            for mod in third_party_imports(ast.parse(path.read_text(encoding="utf-8"))):
                if mod not in deps.imports():
                    unlisted.setdefault(mod, []).append(str(path.relative_to(ROOT)))
        self.assertEqual(unlisted, {})

    def test_the_scanner_finds_what_it_should(self):
        # The scan is not vacuous: an unlisted binary and package are caught.
        tree = ast.parse("import numpy, os\nimport shutil, subprocess\n"
                         "shutil.which('frobnicate')\nsubprocess.run(['zork', '-v'])\n"
                         "os.execvp('plugh', ['plugh'])\nx.join(['not-a-binary'])\n")
        self.assertEqual(python_binaries(tree), {"frobnicate", "zork", "plugh"})
        self.assertEqual(third_party_imports(tree), {"numpy"})
        self.assertEqual(shell_binaries("set -e\nif command -v wibble >/dev/null; then\n"
                                        "  cat <<'EOF'\nignored words\nEOF\n"
                                        "  echo \"a b\" | frobnicate -x\nfi\n"),
                         {"set", "wibble", "cat", "echo", "frobnicate"})
        self.assertIn("python", deps.binaries() | {"python"})

    def test_what_the_scan_expects_to_find_is_found(self):
        seen = set()
        for path in python_sources():
            seen |= python_binaries(ast.parse(path.read_text(encoding="utf-8")))
        for binary in ("git", "tmux", "lsof", "ps", "tar", "bwrap", "node", "npm", "sandbox-exec"):
            self.assertIn(binary, seen)


class TestShape(unittest.TestCase):
    def test_entries(self):
        names = [d.name for d in deps.MANIFEST]
        self.assertEqual(len(names), len(set(names)))
        for d in deps.MANIFEST:
            self.assertTrue(d.needed_by and d.how, d.name)
            self.assertTrue(set(d.platforms) <= set(deps.PLATFORMS), d.name)
            kinds = [d.provided] if isinstance(d.provided, str) else \
                [d.provided[p] for p in d.platforms]
            for kind in kinds:
                self.assertIn(kind, deps.PROVIDED, d.name)
                if kind == "system":
                    self.assertTrue(d.packages, f"{d.name} is a system dependency with no "
                                                f"package name")
            for tag in d.needed_by:
                self.assertTrue(tag in ("core", "tui", "sandbox", "gallery", "optional",
                                        "free", *deps.CHOICE_ENGINE.values()), (d.name, tag))

    def test_the_listed_dependencies(self):
        names = {d.name for d in deps.MANIFEST}
        self.assertEqual(names, {
            "python", "uv", "PyYAML", "textual", "rich", "git", "node", "npm", "FreeLLMAPI",
            "curl", "claude", "codex", "opencode", "agy", "bwrap", "socat", "tmux",
            "sandbox-exec", "launchd", "systemd --user", "lsof", "ps", "tar"})
        self.assertEqual(deps.by_name("python").minimum, "3.11")
        self.assertEqual((deps.by_name("node").minimum, deps.by_name("node").below), ("20.18", "25"))
        self.assertEqual(deps.by_name("npm").minimum, "10")
        for name in ("claude", "codex", "opencode", "agy"):
            self.assertEqual(deps.by_name(name).provided, "vendor")
        for name in ("bwrap", "socat", "tmux"):
            self.assertEqual(deps.by_name(name).provided, "system")
        for name in ("lsof", "ps", "tar", "sandbox-exec"):
            self.assertEqual(deps.by_name(name).provided, "os")

    def test_the_code_that_checks_agrees_with_the_manifest(self):
        self.assertEqual(nodecheck.NODE_MIN[:2], (20, 18))
        self.assertEqual(nodecheck.NODE_BELOW, (25,))
        self.assertEqual(nodecheck.NPM_MIN, 10)
        self.assertEqual(prereqs.PYTHON_MIN, (3, 11))
        self.assertEqual(freellmapi.PINNED_COMMIT, deps.FREELLMAPI_COMMIT)
        for name in pyvenv.pins():
            self.assertIn(name, {d.name.lower() for d in deps.MANIFEST})

    def test_required_and_status(self):
        sock = deps.by_name("socat")
        self.assertTrue(deps.required(sock, "claude", "linux"))
        self.assertFalse(deps.required(sock, "free", "linux"))
        self.assertTrue(deps.required(deps.by_name("bwrap"), "free", "linux"))
        self.assertFalse(deps.required(deps.by_name("bwrap"), "codex", "linux"))
        self.assertTrue(deps.required(deps.by_name("node"), "free", "macos"))
        self.assertFalse(deps.required(deps.by_name("node"), "codex", "macos"))
        self.assertTrue(deps.required(deps.by_name("node"), "codex", "macos", npm_cli_missing=True))
        self.assertFalse(deps.required(deps.by_name("tmux"), "claude", "linux"))
        git, tmux, node = deps.by_name("git"), deps.by_name("tmux"), deps.by_name("node")
        self.assertEqual(deps.status(git, "linux", True, True), "ok")
        self.assertEqual(deps.status(git, "linux", False, True), "needs system package")
        self.assertEqual(deps.status(tmux, "linux", False, False), "optional missing")
        self.assertEqual(deps.status(node, "linux", False, True), "will install")
        self.assertEqual(deps.status(node, "linux", True, True, own_older=True), "will upgrade")

    def test_versions_compare_as_numbers(self):
        self.assertTrue(deps.older("0.9.0", "0.10.8"))
        self.assertFalse(deps.older("3.12.4", "3.12"))
        self.assertTrue(deps.older("3.11.9", "3.12"))
        self.assertFalse(deps.older(None, "3.12"))
        node = deps.by_name("node")
        for text, ok in (("20.17.0", False), ("20.18.0", True), ("24.9.0", True),
                         ("25.0.0", False), (None, False)):
            self.assertEqual(deps.in_range(node, text), ok, text)


class TestPinsAndMessages(unittest.TestCase):
    def test_install_sh_repeats_the_pins(self):
        text = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertEqual(re.search(r"^UV_VERSION=(\S+)", text, re.M).group(1), deps.UV_VERSION)
        self.assertEqual(re.search(r"^PY_VERSION=(\S+)", text, re.M).group(1), deps.PY_VERSION)

    def test_the_scripts_say_what_the_manifest_says_when_they_stop(self):
        self.assertIn(deps.STOP_MESSAGES["curl"], (ROOT / "install.sh").read_text())
        get = (ROOT / "get.sh").read_text()
        self.assertIn(deps.STOP_MESSAGES["curl"], get)
        self.assertIn(deps.STOP_MESSAGES["git"], get)

    def test_the_readme_table_is_the_manifest(self):
        self.assertIn(deps.markdown_table(), (ROOT / "README.md").read_text(encoding="utf-8"))
        for d in deps.MANIFEST:
            self.assertIn(f"| `{d.name}` |", deps.markdown_table())


class TestNoHomebrewRequirement(unittest.TestCase):
    """No fix text says `brew install` unless brew is on PATH, and then only as
    an alternative to a way that needs none."""

    def fix_strings(self) -> list[str]:
        out = []
        base = {"distro": "debian", "manager": "apt", "python": (3, 9, 6), "tomllib": False,
                "venv_module": False, "venv": {"state": "missing", "path": "~/.company/venv"},
                "tools": {}, "node_problems": nodecheck._problems(self.no_node),
                "sandbox": "none", "root": "/r", "cwd": "/c"}
        for platform in ("macos", "linux", "wsl2"):
            for manager in ("apt", "dnf", "pacman", "zypper", None):
                for engine in ("free", "byok", "claude", "codex", "agy"):
                    rows = prereqs.check(engine, {**base, "platform": platform,
                                                  "manager": manager})
                    out += [r["fix"] for r in rows]
        out += nodecheck.manual_options() + nodecheck._problems(self.no_node)
        for engine in engines.ENGINES:
            for platform in engines.PLATFORMS:
                out += [f"{d} {' '.join(a)}" for d, a, _ in engines.commands(engine, platform)]
        return out

    @staticmethod
    def no_node(argv, **kwargs):
        raise FileNotFoundError(argv[0])

    def test_without_brew_no_fix_mentions_it(self):
        with mock.patch("shutil.which", return_value=None):
            fixes = self.fix_strings()
        self.assertTrue(fixes)
        for fix in fixes:
            self.assertNotIn("brew", fix)
        for d in deps.MANIFEST:  # the README text: conditional, never the way
            if "brew install" in d.how:
                self.assertIn("only if Homebrew is already there", d.how)

    def test_with_brew_it_is_only_an_alternative(self):
        with mock.patch("shutil.which", side_effect=lambda n: "/opt/homebrew/bin/brew"
                        if n == "brew" else None):
            options = nodecheck.manual_options()
            codex = engines.commands("codex", "macos")
        self.assertIn("(Homebrew)", options[-1])
        self.assertNotIn("brew", " ".join(options[:-1]))
        self.assertEqual([a[0] for _, a, _ in codex], ["npm", "brew"])  # npm first

    def test_install_sh_offers_brew_only_when_it_is_there(self):
        for with_brew in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                tmp = Path(os.path.realpath(tmp))
                (tmp / "bin").mkdir()
                for tool in ("python3", "brew"):
                    if tool == "brew" and not with_brew:
                        continue
                    script = tmp / "bin" / tool
                    script.write_text("#!/bin/sh\nexit 1\n")
                    script.chmod(0o755)
                r = subprocess.run(
                    ["bash", str(ROOT / "install.sh")], capture_output=True, text=True,
                    stdin=subprocess.DEVNULL,
                    env={"PATH": f"{tmp / 'bin'}:/usr/bin:/bin", "HOME": str(tmp),
                         "COMPANY_HOME": str(tmp / "home")})
                self.assertEqual(r.returncode, 1, r.stderr)
                if not with_brew:
                    self.assertNotIn("brew", r.stderr)
                elif os.uname().sysname == "Darwin":
                    self.assertIn("as you have Homebrew: brew install", r.stderr)


if __name__ == "__main__":
    unittest.main()
