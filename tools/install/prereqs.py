"""What this machine must have before the installer changes anything, each
missing item with the exact command that fixes it.

`check(engine, info)` is pure over `info`; `gather()` reads the machine. This
module imports only the stdlib at the top: it has to run, and say how to
install PyYAML, on a machine that doesn't have PyYAML yet.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "company"))

import engines  # noqa: E402
import sandboxrun  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PYTHON_MIN = (3, 11)
OS_RELEASE = Path("/etc/os-release")
# The choices whose workers need the OS sandbox on Linux and WSL2.
SANDBOXED = ("free", "byok", "claude")
_WINDOWS_MOUNT = re.compile(r"^/mnt/[a-z](/|$)")

_PYTHON_FIX = {
    "macos": "brew install python@3.12",
    "debian": "sudo apt install python3  (3.11 or newer: Ubuntu 24.04 and Debian 12 ship it)",
    "fedora": "sudo dnf install python3",
}
_GIT_FIX = {"macos": "xcode-select --install", "debian": "sudo apt install git",
            "fedora": "sudo dnf install git"}
_YAML_FIX = {"macos": "python3 -m pip install --user PyYAML",
             "debian": "sudo apt install python3-yaml",
             "fedora": "sudo dnf install python3-pyyaml"}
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
    yaml_found = importlib.util.find_spec("yaml") is not None
    node = None
    if engine == "free" and yaml_found:
        import freellmapi  # needs PyYAML
        node = freellmapi.check_node(run=run)
    platform = engines.platform_name()
    return {
        "platform": platform,
        "distro": None if platform == "macos" else distro(),
        "python": tuple(sys.version_info[:3]),
        "tomllib": importlib.util.find_spec("tomllib") is not None,
        "yaml": yaml_found,
        # PEP 668: the marker pip itself looks for; a venv is never managed.
        "externally_managed": (sys.prefix == sys.base_prefix and
                               (Path(sysconfig.get_path("stdlib")) / "EXTERNALLY-MANAGED").exists()),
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
    yaml_fix = _fix(_YAML_FIX, info,
                    "install PyYAML with your distribution's package manager (python3-yaml)")
    if info["platform"] == "macos" and info["externally_managed"]:
        yaml_fix = ("this Python is externally managed, so pip refuses; with Homebrew: "
                    "brew install pyyaml")
    rows.append(_row("PyYAML", info["yaml"], "importable" if info["yaml"] else "missing",
                     yaml_fix))
    rows.append(_row("git", info["git"], info["git"] or "missing",
                     _fix(_GIT_FIX, info, "install git with your package manager")))
    if engine == "free":
        problems = info["node_problems"]
        if problems is None:
            rows.append(_row("node and npm", False, "not checked",
                             "install PyYAML first, then re-run; FreeLLMAPI also needs "
                             "node >=20.18 <25 and npm >=10"))
        elif problems:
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
