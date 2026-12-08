"""FreeLLMAPI's Node toolchain gate, and where Company OS's own Node lives.
Stdlib only: the prerequisite check runs it before the private venv, and
PyYAML, exist.

A Node on PATH that is in range is used as it is. Otherwise setup may have put
one in the machine home (`managed_dir`, see nodeinstall.py): that one counts,
and setup puts its `bin` first on PATH for the processes it runs.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

NODE_MIN, NODE_BELOW = (20, 18, 0), (25,)  # >=20.18.0, <25
NPM_MIN = 10
NODEJS_DOWNLOADS = "https://nodejs.org/en/download"


def managed_dir() -> Path:
    """The Node Company OS installed for itself. Not machine.home(), which this
    module cannot import: it needs PyYAML."""
    return Path(os.environ.get("COMPANY_HOME") or Path.home() / ".company") / "node"


def managed_bin() -> Path:
    return managed_dir() / "bin"


def path_with(bin_dir: Path) -> dict:
    """The environment with `bin_dir` first on PATH."""
    return {**os.environ, "PATH": os.pathsep.join([str(bin_dir), os.environ.get("PATH", "")])}


def manual_options() -> list[str]:
    """The ways to get Node 22 without Company OS. Homebrew only when it is here."""
    options = [f"the installer from {NODEJS_DOWNLOADS}",
               "nvm (https://github.com/nvm-sh/nvm), then `nvm install 22`"]
    if shutil.which("brew"):
        options.append("`brew install node@22 && brew link --overwrite node@22` (Homebrew)")
    return options


def _version(text: str) -> tuple[int, ...] | None:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(g) for g in m.groups()) if m else None


def _tool_version(name: str, run, bin_dir: Path | None = None) -> tuple[int, ...] | None:
    argv, kwargs = [name, "--version"], {}
    if bin_dir:  # npm's shebang is `env node`: that node must be the managed one
        argv[0], kwargs["env"] = str(bin_dir / name), path_with(bin_dir)
    try:
        out = run(argv, capture_output=True, text=True, check=True, **kwargs).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return _version(out)


def _problems(run, bin_dir: Path | None = None) -> list[str]:
    fix = (f"setup installs Node 22 for Company OS alone if you answer y; or install Node 22 "
           f"LTS yourself: {'; or '.join(manual_options())}")
    node, npm = _tool_version("node", run, bin_dir), _tool_version("npm", run, bin_dir)
    problems = []
    if node is None:
        problems.append(f"node not found; FreeLLMAPI needs >=20.18.0 and <25: {fix}")
    elif not NODE_MIN <= node < NODE_BELOW:
        problems.append(f"node {'.'.join(map(str, node))} is outside >=20.18.0 <25: {fix}")
    if npm is None:
        problems.append(f"npm not found; FreeLLMAPI needs npm >=10 (ships with Node 22): {fix}")
    elif npm[0] < NPM_MIN:
        problems.append(f"npm {'.'.join(map(str, npm))} is older than 10: {fix}")
    return problems


def managed_usable(run=subprocess.run) -> bool:
    """Company OS's own Node is there and in range."""
    return (managed_bin() / "node").exists() and not _problems(run, managed_bin())


def managed_in_use(run=subprocess.run) -> bool:
    """True when the Node on PATH is not usable and Company OS's own is."""
    return managed_usable(run) and bool(_problems(run))


def check_node(run=subprocess.run) -> list[str]:
    """Problems with this machine's Node toolchain, each with the fix on the
    same line. Empty means node >=20.18.0 <25 and npm >=10, on PATH or in the
    managed directory."""
    problems = _problems(run)
    return [] if problems and managed_usable(run) else problems


def managed_version(run=subprocess.run) -> str | None:
    """The version of Company OS's own Node, if there is one that runs."""
    if not (managed_bin() / "node").exists():
        return None
    found = _tool_version("node", run, managed_bin())
    return ".".join(map(str, found)) if found else None


def versions(run=subprocess.run) -> dict:
    """{'node', 'npm'}: the versions setup would use, as text, None when absent
    or out of range. The Node on PATH when it is in range, else the managed one."""
    problems = _problems(run)
    bin_dir = None if not problems else managed_bin() if managed_usable(run) else None
    out = {}
    for name in ("node", "npm"):
        found = _tool_version(name, run, bin_dir)
        out[name] = ".".join(map(str, found)) if found else None
    return out
