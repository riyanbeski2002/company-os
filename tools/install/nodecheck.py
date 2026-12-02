"""FreeLLMAPI's Node toolchain gate. Stdlib only: the prerequisite check runs
it before the private venv, and PyYAML, exist."""

from __future__ import annotations

import re
import subprocess
import sys

NODE_MIN, NODE_BELOW = (20, 18, 0), (25,)  # >=20.18.0, <25
NPM_MIN = 10
_FIX = {
    "darwin": "brew install node@22 && brew link --overwrite node@22",
    "linux": "install Node 22 LTS with nvm (`nvm install 22`) or your distro's NodeSource package",
}


def _version(text: str) -> tuple[int, ...] | None:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(g) for g in m.groups()) if m else None


def _tool_version(name: str, run) -> tuple[int, ...] | None:
    try:
        out = run([name, "--version"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return _version(out)


def check_node(run=subprocess.run) -> list[str]:
    """Problems with this machine's Node toolchain, each with the fix for this
    OS on the same line. Empty means node >=20.18.0 <25 and npm >=10."""
    fix = _FIX.get(sys.platform, _FIX["linux"])
    node, npm = _tool_version("node", run), _tool_version("npm", run)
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
