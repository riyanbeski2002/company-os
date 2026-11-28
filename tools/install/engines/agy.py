"""agy: nothing is wired.

Its workers are parked: no OS sandbox confines its shell (config/harness.yaml
has the live finding), and the PM launch has not been verified. The installer
changes nothing for it and says why.
"""

from __future__ import annotations

import engines

BINARY = "agy"
# agy installs to ~/.local/bin (on PATH); 1.4.11 lived in ~/.gemini/bin.
BINARY_PATHS = ("~/.gemini/bin/agy",)
NOTE = ("agy: PM launch unverified; workers parked (no shell sandbox), "
        "see docs/terminal-app/ENGINES.md")


def detect() -> dict:
    return engines.detect_binary(BINARY, BINARY_PATHS)


def install_commands(platform: str) -> list:
    return engines.commands("agy", platform)


def wire(plugin_root, home, machine_home, dry_run: bool = False) -> list[str]:
    return [NOTE]
