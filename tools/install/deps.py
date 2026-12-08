"""The one list of everything Company OS needs to run, and how setup provides
each. prereqs.py builds its rows from it, sysdeps.py its package command, the
README's requirements table is generated from it, and tests/test_deps_manifest.py
fails when code starts using a binary or a third-party package that is not here.

`provided` says who supplies the dependency:
  managed  setup installs it for Company OS alone, user-level (uv, Python, Node,
           the venv's packages, FreeLLMAPI); a copy already on the machine that
           meets the minimum is used instead
  system   needs the OS package manager (setup shows one command)
  vendor   the engine's own installer
  os       ships with the OS

Stdlib only: the prerequisite check runs before the private venv, and PyYAML,
exist. The pins below are the single source for what "older" means on a re-run;
install.sh (bash, no Python yet) repeats UV_VERSION and PY_VERSION, and the
test holds both copies equal.
"""

from __future__ import annotations

import re
from typing import NamedTuple

import nodeinstall

PLATFORMS = ("macos", "linux", "wsl2")
LINUX = ("linux", "wsl2")
# The choices whose workers run in the OS sandbox.
SANDBOXED = ("free", "byok", "claude")
# setup choice -> the engine it runs in (setup.CHOICES holds the labels).
CHOICE_ENGINE = {"free": "opencode", "byok": "opencode", "claude": "claude",
                 "codex": "codex", "agy": "agy"}
# The choices that run npm for their CLI, and the binary that makes npm unneeded.
# free always needs Node: it builds FreeLLMAPI.
NPM_CLI = {"byok": "opencode", "codex": "codex"}

UV_VERSION = "0.10.8"
PY_VERSION = "3.12"
NODE_VERSION = nodeinstall.NODE_VERSION
# config/capability-registry.yaml's pinned_commit for tashfeenahmed-freellmapi:
# freellmapi.PINNED_COMMIT repeats it, and the test holds the two equal.
FREELLMAPI_COMMIT = "53f01e871a817e29531e7cc2d06e7763c69260b8"

OK, WILL_INSTALL, WILL_UPGRADE = "ok", "will install", "will upgrade"
NEEDS_SYSTEM, OPTIONAL_MISSING = "needs system package", "optional missing"
STATUSES = (OK, WILL_INSTALL, WILL_UPGRADE, NEEDS_SYSTEM, OPTIONAL_MISSING)
PROVIDED = ("managed", "system", "vendor", "os")


class Dep(NamedTuple):
    name: str
    needed_by: tuple          # core, an engine or setup choice, tui, sandbox, gallery, optional
    minimum: str | None       # the first acceptable version; None: any, or pinned
    platforms: tuple
    provided: object          # one of PROVIDED, or {platform: one of PROVIDED}
    how: str                  # what setup does about it, for the README
    binaries: tuple = ()      # what code invokes
    imports: tuple = ()       # third-party Python modules it provides
    below: str | None = None  # the first version that is too new
    packages: dict = {}       # package manager -> package name (system deps)


_ALL = PLATFORMS


def _same(package: str) -> dict:
    return dict.fromkeys(("apt", "dnf", "pacman", "zypper"), package)


MANIFEST: tuple[Dep, ...] = (
    Dep("python", ("core",), "3.11", _ALL, "managed",
        f"Python {PY_VERSION} with tomllib and venv, installed with uv into "
        f"~/.company/python, unless a Python 3.11+ is already on the machine",
        binaries=("python", "python3", "python3.11", "python3.12", "python3.13")),
    Dep("uv", ("optional",), None, _ALL, "managed",
        f"uv {UV_VERSION} in ~/.company/bin, only to install Python; upgraded in place "
        f"when older", binaries=("uv",)),
    Dep("PyYAML", ("core",), None, _ALL, "managed",
        "pinned in tools/company/requirements.txt, in the private venv", imports=("yaml",)),
    Dep("textual", ("tui",), None, _ALL, "managed",
        "pinned in tools/company/tui/requirements.txt, in the private venv",
        imports=("textual",)),
    Dep("rich", ("tui",), None, _ALL, "managed", "comes with Textual, in the private venv",
        imports=("rich",)),
    Dep("git", ("core",), None, _ALL, "system",
        "macOS: setup offers `xcode-select --install`; Linux: one package command",
        binaries=("git", "xcode-select"), packages=_same("git")),
    Dep("node", ("free",), "20.18", _ALL, "managed",
        f"Node {NODE_VERSION} from nodejs.org into ~/.company/node, unless one in range "
        f"is on PATH; also used for npm engine installs", binaries=("node",), below="25"),
    Dep("npm", ("free",), "10", _ALL, "managed", "ships with Node", binaries=("npm",)),
    Dep("FreeLLMAPI", ("free",), None, _ALL, "managed",
        f"cloned and built in ~/.company/freellmapi at the pinned commit "
        f"{FREELLMAPI_COMMIT[:12]}; moved to the pin when older"),
    Dep("curl", ("core",), None, _ALL, {"macos": "os", "linux": "system", "wsl2": "system"},
        "ships with macOS; Linux: one package command (install.sh needs it to fetch "
        "Python and Node)", binaries=("curl",), packages=_same("curl")),
    Dep("claude", ("claude",), None, _ALL, "vendor", "Claude Code's own installer",
        binaries=("claude",)),
    Dep("codex", ("codex",), None, _ALL, "vendor",
        "npm with the managed Node; `brew install --cask codex` only if Homebrew is "
        "already there", binaries=("codex",)),
    Dep("opencode", ("opencode",), None, _ALL, "vendor",
        "opencode's own installer, or npm", binaries=("opencode",)),
    Dep("agy", ("agy",), None, _ALL, "vendor", "no scriptable install: the vendor page",
        binaries=("agy",)),
    Dep("bwrap", ("sandbox",), None, LINUX, "system", "bubblewrap: one package command",
        binaries=("bwrap",), packages=_same("bubblewrap")),
    Dep("socat", ("claude",), None, LINUX, "system", "one package command",
        binaries=("socat",), packages=_same("socat")),
    Dep("tmux", ("gallery",), None, _ALL, "system",
        "optional: without it the gallery is unavailable; Linux: in the one package "
        "command; macOS: `brew install tmux` only if Homebrew is already there",
        binaries=("tmux",), packages=_same("tmux")),
    Dep("sandbox-exec", ("sandbox",), None, ("macos",), "os", "ships with macOS",
        binaries=("sandbox-exec",)),
    Dep("launchd", ("free",), None, ("macos",), "os", "ships with macOS",
        binaries=("launchctl",)),
    Dep("systemd --user", ("optional",), None, LINUX, "os",
        "keeps the FreeLLMAPI service running; WSL2 without systemd runs it in the "
        "foreground", binaries=("systemctl",)),
    Dep("lsof", ("core",), None, _ALL, "os", "ships with the OS", binaries=("lsof",)),
    Dep("ps", ("core",), None, _ALL, "os", "ships with the OS", binaries=("ps",)),
    Dep("tar", ("core",), None, _ALL, "os", "ships with the OS", binaries=("tar",)),
)

# The sentence install.sh and get.sh print when they stop for want of one of
# these (tests/test_deps_manifest.py finds it in the script that says it).
STOP_MESSAGES = {"curl": "curl is needed to fetch Python and Node",
                 "git": "git is needed to fetch Company OS"}

# package manager -> the binary that proves it is here (sysdeps.py's order).
PACKAGE_MANAGERS = {"apt": "apt-get", "dnf": "dnf", "pacman": "pacman", "zypper": "zypper"}
# Looked for to choose what to say, never required, so not a row.
PROBED_ONLY = frozenset({"brew", *PACKAGE_MANAGERS.values()})

# Invoked by name and not worth a row: the shell and coreutils every system has.
# Anything else a script runs must be in MANIFEST (tests/test_deps_manifest.py).
BUILTIN_BINARIES = frozenset({
    "sh", "bash", "/bin/sh", "/bin/bash", "env", "cat", "ls", "cp", "mv", "rm", "mkdir",
    "chmod", "ln", "touch", "head", "tail", "sort", "grep", "sed", "awk", "wc", "tee",
    "uname", "dirname", "basename", "id", "whoami", "date", "sleep", "kill", "true",
    "false", "test", "printf", "echo", "cd", "exec", "read", "command", "set", "local",
    "return", "exit", "continue", "pwd", "export", "unset", "shift", "source", "trap", "eval", "wait",
})


def by_name(name: str) -> Dep:
    return next(d for d in MANIFEST if d.name == name)


def binaries() -> set[str]:
    return {b for d in MANIFEST for b in d.binaries}


def imports() -> set[str]:
    return {m for d in MANIFEST for m in d.imports}


def provided_by(dep: Dep, platform: str) -> str:
    return dep.provided if isinstance(dep.provided, str) else dep.provided[platform]


def applies(dep: Dep, platform: str) -> bool:
    return platform in dep.platforms


def required(dep: Dep, choice: str, platform: str, npm_cli_missing: bool = False) -> bool:
    """Whether setup choice `choice` cannot go on without `dep` here. A False is
    shown as 'optional missing', never an error. `npm_cli_missing`: the choice's
    CLI is not installed and its install option is npm."""
    wanted = {"core", "tui", choice, CHOICE_ENGINE[choice]}
    if choice in SANDBOXED:
        wanted.add("sandbox")
    if dep.name in ("node", "npm") and npm_cli_missing:
        return True
    return bool(wanted & set(dep.needed_by))


def version_tuple(text: str | None) -> tuple[int, ...] | None:
    m = re.search(r"\d+(?:\.\d+)*", text or "")
    return tuple(int(p) for p in m.group().split(".")) if m else None


def _padded(version: tuple, like: tuple) -> tuple:
    return version + (0,) * (len(like) - len(version))


def older(found: str | None, pin: str) -> bool:
    """`found` is a lower version than `pin`. Nothing found is not older: it is
    missing."""
    a, b = version_tuple(found), version_tuple(pin)
    if a is None or b is None:
        return False
    return _padded(a, b) < _padded(b, a)


def in_range(dep: Dep, found: str | None) -> bool:
    """`found` meets dep's minimum and is below its ceiling. A dependency with no
    minimum accepts whatever is found."""
    v = version_tuple(found)
    if v is None:
        return found is not None and dep.minimum is None
    if dep.minimum and older(found, dep.minimum):
        return False
    return not (dep.below and not older(found, dep.below))


def status(dep: Dep, platform: str, usable: bool, needed: bool, own_older: bool = False) -> str:
    """The `--check` status. `usable`: found and in range. `own_older`: Company
    OS's own copy of a managed dependency is in use and older than its pin."""
    if usable:
        return WILL_UPGRADE if own_older else OK
    if not needed:
        return OPTIONAL_MISSING
    return WILL_INSTALL if provided_by(dep, platform) in ("managed", "vendor") else NEEDS_SYSTEM


def _needed_by_text(dep: Dep) -> str:
    return ", ".join(dep.needed_by)


def _minimum_text(dep: Dep) -> str:
    if dep.minimum and dep.below:
        return f">={dep.minimum}, <{dep.below}"
    return f">={dep.minimum}" if dep.minimum else "pinned" if dep.provided == "managed" else "any"


def _provided_text(dep: Dep) -> str:
    kinds = ({dep.provided} if isinstance(dep.provided, str) else set(dep.provided.values()))
    return f"{'/'.join(sorted(kinds))}: {dep.how}"


def markdown_table() -> str:
    """The README's requirements table, generated: tests/test_deps_manifest.py
    holds README.md to this text."""
    rows = ["| Dependency | Needed by | Minimum | Platforms | How setup provides it |",
            "|---|---|---|---|---|"]
    for d in MANIFEST:
        rows.append(f"| `{d.name}` | {_needed_by_text(d)} | {_minimum_text(d)} | "
                    f"{', '.join(d.platforms) if d.platforms != _ALL else 'all'} | "
                    f"{_provided_text(d)} |")
    return "\n".join(rows)
