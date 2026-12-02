"""What this machine must have before the installer changes anything, each
missing item with the exact command that fixes it.

`check(engine, info)` is pure over `info`; `gather()` reads the machine. This
module imports only the stdlib: it has to run on a machine that has no PyYAML
yet (setup installs it into the private venv afterwards).
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "company"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import engines  # noqa: E402
import nodecheck  # noqa: E402
import pyvenv  # noqa: E402
import sandboxrun  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PYTHON_MIN = (3, 11)
OS_RELEASE = Path("/etc/os-release")
# The choices whose workers need the OS sandbox on Linux and WSL2.
SANDBOXED = ("free", "byok", "claude")
_WINDOWS_MOUNT = re.compile(r"^/mnt/[a-z](/|$)")

# A fresh Mac's /usr/bin/python3 is 3.9: Homebrew's goes first on PATH once installed.
_PYTHON_FIX = {
    "macos": ("brew install python@3.12, then open a new shell (or install Python 3.12 from "
              "https://www.python.org/downloads/macos/)"),
    "debian": "sudo apt install python3  (3.11 or newer: Ubuntu 24.04 and Debian 12 ship it)",
    "fedora": "sudo dnf install python3",
}
_GIT_FIX = {"macos": "xcode-select --install", "debian": "sudo apt install git",
            "fedora": "sudo dnf install git"}
# `python3 -m venv` needs ensurepip, which Debian and Ubuntu ship separately.
_VENV_FIX = {"debian": "sudo apt install python3-venv"}
# Ubuntu 23.10 and later: AppArmor stops an unprivileged program creating user
# namespaces, so an installed bwrap still cannot sandbox anything.
_APPARMOR_FIX = (
    "bubblewrap is installed but cannot create a sandbox. On Ubuntu 24.04 allow it with:\n"
    "      printf 'abi <abi/4.0>,\\ninclude <tunables/global>\\nprofile bwrap /usr/bin/bwrap "
    "flags=(unconfined) {\\n  userns,\\n}\\n' | sudo tee /etc/apparmor.d/bwrap\n"
    "      sudo systemctl reload apparmor")


def distro() -> str | None:
    """'debian' or 'fedora' family from /etc/os-release, else None."""
    try:
        text = OS_RELEASE.read_text(encoding="utf-8")
    except OSError:
        return None
    ids = set()
    for line in text.splitlines():
        name, _, value = line.partition("=")
        if name in ("ID", "ID_LIKE"):
            ids.update(value.strip().strip("\"'").split())
    if ids & {"debian", "ubuntu"}:
        return "debian"
    if ids & {"fedora", "rhel"}:
        return "fedora"
    return None


def gather(engine: str, run=subprocess.run) -> dict:
    """This machine's facts, in the shape `check` takes."""
    node = nodecheck.check_node(run=run) if engine == "free" else None
    platform = engines.platform_name()
    return {
        "platform": platform,
        "distro": None if platform == "macos" else distro(),
        "python": tuple(sys.version_info[:3]),
        "tomllib": importlib.util.find_spec("tomllib") is not None,
        "venv_module": pyvenv.can_create(),
        "venv": pyvenv.status(run),
        "git": shutil.which("git"),
        "node_problems": node,
        "sandbox": sandboxrun.mode() if platform != "macos" else None,
        "bwrap": shutil.which("bwrap"),
        "socat": shutil.which("socat"),
        "root": str(ROOT),
        "cwd": os.getcwd(),
    }


def _fix(table: dict, info: dict, otherwise: str) -> str:
    key = "macos" if info["platform"] == "macos" else info.get("distro")
    return table.get(key, otherwise)


def _row(name: str, ok: bool, found, fix: str = "") -> dict:
    return {"name": name, "ok": bool(ok), "found": found, "fix": "" if ok else fix}


_VENV_STATES = {"ok": "present", "stale": "present, will be updated",
                "broken": "broken, will be rebuilt", "missing": "will be created"}


def _venv_row(info: dict) -> dict:
    """Company OS's private venv: never a failure unless setup could not make it."""
    venv = info.get("venv") or {"state": "missing", "path": "~/.company/venv"}
    found = f"{_VENV_STATES.get(venv['state'], venv['state'])} at {venv['path']}"
    if venv["state"] == "foreign":
        return _row("private venv", False, venv["path"],
                    f"{venv['path']} exists and is not a venv: move it aside, then re-run")
    needs_module = venv["state"] in ("missing", "broken")
    return _row("private venv", info.get("venv_module", True) or not needs_module, found,
                _fix(_VENV_FIX, info, "install your distribution's python3 venv package"))


def check(engine: str, info: dict | None = None) -> list[dict]:
    """[{name, ok, found, fix}] for the setup choice `engine` (free, byok,
    claude, codex or agy). A row that is ok and still carries a `fix` is a
    warning: it is shown and does not stop setup."""
    info = gather(engine) if info is None else info
    python = ".".join(map(str, info["python"]))
    rows = [
        _row("python3 >= 3.11",
             tuple(info["python"][:2]) >= PYTHON_MIN and info["tomllib"], python,
             _fix(_PYTHON_FIX, info, "install Python 3.11 or newer with your package manager")),
    ]
    rows.append(_venv_row(info))
    rows.append(_row("git", info["git"], info["git"] or "missing",
                     _fix(_GIT_FIX, info, "install git with your package manager")))
    if engine == "free":
        problems = info["node_problems"]
        if problems:
            rows += [_row("node and npm", False, "unusable", p) for p in problems]
        else:
            rows.append(_row("node and npm", True, "node >=20.18 <25, npm >=10"))
    if info["platform"] in ("linux", "wsl2") and engine in SANDBOXED:
        packages = "bubblewrap socat" if engine == "claude" else "bubblewrap"
        manager = "dnf" if info.get("distro") == "fedora" else "apt"
        install = f"sudo {manager} install {packages}"
        works = info["sandbox"] == "bwrap"
        rows.append(_row("bubblewrap sandbox", works,
                         info["sandbox"] if works else info["bwrap"] or "missing",
                         _APPARMOR_FIX if info["bwrap"] else install))
        if engine == "claude":
            rows.append(_row("socat", info["socat"], info["socat"] or "missing", install))
    if info["platform"] == "wsl2":
        for label, path in (("the Company OS checkout", info["root"]),
                            ("the current directory", info["cwd"])):
            if _WINDOWS_MOUNT.match(path):
                rows.append({
                    "name": "WSL2 filesystem", "ok": True, "found": path,
                    "fix": f"{label} is on a Windows drive: it is slow there and file "
                           f"permissions (0600) are not enforced. Move it under your Linux "
                           f"home (~)."})
    return rows
