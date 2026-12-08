"""System packages: the dependencies only the OS package manager can provide
(deps.py `provided` = system), collected into ONE command for the detected
package manager. setup shows it, asks once, and runs it only at a terminal
after a yes: never `sudo` without a terminal, and `--yes` alone never
authorises it (`--yes-sudo` does). Nothing here runs anything: `setup.py`
does, with the argv `command` builds.

Stdlib only, like deps.py.
"""

from __future__ import annotations

import shutil

import deps

MANAGERS = deps.PACKAGE_MANAGERS
_INSTALL = {
    "apt": ["apt", "install", "-y"],
    "dnf": ["dnf", "install", "-y"],
    "pacman": ["pacman", "-S", "--needed", "--noconfirm"],
    "zypper": ["zypper", "--non-interactive", "install"],
}
XCODE_SELECT = ["xcode-select", "--install"]
# Ubuntu 23.10 and later: AppArmor stops an unprivileged program creating user
# namespaces, so an installed bwrap still cannot sandbox anything.
APPARMOR_PROFILE = ("printf 'abi <abi/4.0>,\\ninclude <tunables/global>\\nprofile bwrap "
                    "/usr/bin/bwrap flags=(unconfined) {\\n  userns,\\n}\\n' "
                    "| sudo tee /etc/apparmor.d/bwrap")
APPARMOR_RELOAD = "sudo systemctl reload apparmor"


def detect_manager(which=shutil.which) -> str | None:
    """The package manager here: apt, dnf, pacman or zypper; None if none."""
    return next((name for name, binary in MANAGERS.items() if which(binary)), None)


def command(manager: str, packages: list[str], root: bool = False) -> list[str]:
    """The one install command, with `sudo` unless already root."""
    return ([] if root else ["sudo"]) + _INSTALL[manager] + list(packages)


def missing(info: dict, choice: str) -> dict:
    """{'required': [Dep], 'optional': [Dep]}: the system dependencies this
    machine lacks that `choice` needs, and those it only does better with
    (tmux). `info['tools']` maps each binary to its path or None."""
    platform = info["platform"]
    tools = info.get("tools", {})
    out = {"required": [], "optional": []}
    for dep in deps.MANIFEST:
        if not deps.applies(dep, platform) or deps.provided_by(dep, platform) != "system":
            continue
        if any(tools.get(b) for b in dep.binaries):
            continue
        if deps.required(dep, choice, platform):
            out["required"].append(dep)
        elif "gallery" in dep.needed_by:
            out["optional"].append(dep)
    return out


def package_names(wanted: list, manager: str | None) -> list[str]:
    """Package names; with no known manager, the one every manager here uses."""
    return [dep.packages[manager] if manager else next(iter(dep.packages.values()))
            for dep in wanted]


def plan(info: dict, choice: str, root: bool = False) -> dict:
    """What to tell the operator on Linux and WSL2.
      required / optional  the names of the missing dependencies
      manager              apt, dnf, pacman, zypper or None
      packages             their package names, required first
      argv                 the one command (None with no manager or nothing to install)
    macOS has no package manager setup relies on: see `macos_git`."""
    found = missing(info, choice)
    wanted = found["required"] + found["optional"]
    manager = info.get("manager")
    packages = package_names(wanted, manager)
    return {"required": [d.name for d in found["required"]],
            "optional": [d.name for d in found["optional"]], "manager": manager,
            "packages": packages,
            "argv": command(manager, packages, root) if manager and wanted else None}


def fix_text(info: dict, choice: str, names: list[str], root: bool = False) -> str:
    """The fix for a row naming `names` among the required missing: the one
    command, which installs all of them at once, else the package names."""
    if info["platform"] == "macos":
        return " ".join(XCODE_SELECT) if "git" in names else f"install {', '.join(names)}"
    found = plan(info, choice, root)
    if found["argv"]:
        return " ".join(found["argv"])
    return (f"install {' '.join(found['packages'])} with your package manager "
            f"(apt, dnf, pacman or zypper)")


def apparmor_argv() -> list[str]:
    """The AppArmor fix as one command: two steps joined, so the operator
    approves it once."""
    return ["sh", "-c", f"{APPARMOR_PROFILE} && {APPARMOR_RELOAD}"]
