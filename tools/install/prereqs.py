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

import deps  # noqa: E402
import engines  # noqa: E402
import nodecheck  # noqa: E402
import pyvenv  # noqa: E402
import sandboxrun  # noqa: E402
import sysdeps  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PYTHON_MIN = tuple(int(p) for p in deps.by_name("python").minimum.split("."))
OS_RELEASE = Path("/etc/os-release")
SANDBOXED = deps.SANDBOXED
_WINDOWS_MOUNT = re.compile(r"^/mnt/[a-z](/|$)")

# Python is managed: install.sh installs one for Company OS alone (uv,
# user-level) when there is no 3.11+, on every platform. Never a package.
_PYTHON_FIX = ("run ./install.sh: it installs Python 3.12 for Company OS alone, with uv, "
               "after one question; or install Python 3.11 or newer yourself "
               "(https://www.python.org/downloads/)")
# `python3 -m venv` needs ensurepip, which Debian and Ubuntu ship separately.
_VENV_FIX = {"debian": "sudo apt install python3-venv"}
_APPARMOR_FIX = ("bubblewrap is installed but cannot create a sandbox. On Ubuntu 24.04 allow "
                 "it with:\n      " + sysdeps.APPARMOR_PROFILE + "\n      "
                 + sysdeps.APPARMOR_RELOAD)
# Version flags that differ from `--version`; binaries with none, or whose
# probe writes into HOME (opencode), are shown as present.
_VERSION_ARGS = {"tmux": ["-V"], "socat": ["-V"], "lsof": ["-v"]}
_NO_PROBE = {"ps", "sandbox-exec", "launchctl", "opencode", "agy"}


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
    """This machine's facts, in the shape `check` takes. `tools` maps every
    binary the manifest names to its path on PATH, or None."""
    node = nodecheck.check_node(run=run) if engine == "free" else None
    platform = engines.platform_name()
    return {
        "platform": platform,
        "distro": None if platform == "macos" else distro(),
        "manager": None if platform == "macos" else sysdeps.detect_manager(),
        "python": tuple(sys.version_info[:3]),
        "tomllib": importlib.util.find_spec("tomllib") is not None,
        "venv_module": pyvenv.can_create(),
        "venv": pyvenv.status(run),
        "tools": {b: shutil.which(b) for b in sorted(deps.binaries())},
        "node_problems": node,
        "sandbox": sandboxrun.mode() if platform != "macos" else None,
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
    warning: it is shown and does not stop setup. Every missing system package
    shares one fix: the one command that installs them all."""
    info = gather(engine) if info is None else info
    tools = info["tools"]
    python = ".".join(map(str, info["python"]))
    lacking = sysdeps.plan(info, engine)["required"]
    system_fix = sysdeps.fix_text(info, engine, lacking) if lacking else ""
    rows = [
        _row("python3 >= 3.11",
             tuple(info["python"][:2]) >= PYTHON_MIN and info["tomllib"], python, _PYTHON_FIX),
    ]
    rows.append(_venv_row(info))
    rows.append(_row("git", tools.get("git"), tools.get("git") or "missing", system_fix))
    rows.append(_row("curl", tools.get("curl"), tools.get("curl") or "missing", system_fix))
    if engine == "free":
        problems = info["node_problems"]
        if problems:
            rows += [_row("node and npm", False, "unusable", p) for p in problems]
        else:
            rows.append(_row("node and npm", True, "node >=20.18 <25, npm >=10"))
    if info["platform"] in ("linux", "wsl2") and engine in SANDBOXED:
        works = info["sandbox"] == "bwrap"
        rows.append(_row("bubblewrap sandbox", works,
                         info["sandbox"] if works else tools.get("bwrap") or "missing",
                         _APPARMOR_FIX if tools.get("bwrap") else system_fix))
        if engine == "claude":
            rows.append(_row("socat", tools.get("socat"), tools.get("socat") or "missing",
                             system_fix))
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


def _probe(binary: str, path: str, run) -> str:
    """`binary`'s version, or 'present' when it has no usable version flag."""
    if binary in _NO_PROBE:
        return "present"
    try:
        out = run([path, *_VERSION_ARGS.get(binary, ["--version"])], capture_output=True,
                  text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "present"
    found = deps.version_tuple((out.stdout or "") + (out.stderr or ""))
    return ".".join(map(str, found)) if found else "present"


def freellmapi_commit(run=subprocess.run, dest: Path | None = None) -> str | None:
    """The commit FreeLLMAPI's checkout (default: in the machine home) is on, if
    it has one."""
    try:
        out = run(["git", "-C", str(dest or pyvenv.home() / "freellmapi"), "rev-parse", "HEAD"],
                  capture_output=True, text=True, check=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


def versions(info: dict, run=subprocess.run) -> dict:
    """{dependency name: {found, own}}: the version in use (None if there is
    none), and Company OS's own copy of a managed dependency (None if there is
    none). Reads the machine: `report` takes it from info['versions'] if given."""
    out = {}
    own_python = pyvenv.managed_python_version()
    out["python"] = {"found": ".".join(map(str, info["python"])), "own": own_python}
    own_uv = pyvenv.uv_version(run)
    out["uv"] = {"found": own_uv, "own": own_uv}
    installed, pins = pyvenv.installed(run), pyvenv.pins()
    for name in ("PyYAML", "textual", "rich"):
        have = installed.get(pyvenv.normalize(name))
        out[name] = {"found": have, "own": have if pyvenv.normalize(name) in pins else None}
    used, own_node = nodecheck.versions(run), nodecheck.managed_version(run)
    out["node"] = {"found": used["node"], "own": own_node}
    out["npm"] = {"found": used["npm"], "own": own_node}
    commit = freellmapi_commit(run)
    out["FreeLLMAPI"] = {"found": commit, "own": commit}
    for dep in deps.MANIFEST:
        if dep.name not in out:
            path = next((info["tools"].get(b) for b in dep.binaries if info["tools"].get(b)), None)
            have = _probe(dep.binaries[0], path, run) if path and dep.binaries else None
            out[dep.name] = {"found": have, "own": None}
    return out


def _own_older(name: str, own: str | None) -> bool:
    """Company OS's own copy is there and is not the pin."""
    if own is None:
        return False
    if name == "FreeLLMAPI":
        return own != deps.FREELLMAPI_COMMIT
    pin = {"python": deps.PY_VERSION, "uv": deps.UV_VERSION, "node": deps.NODE_VERSION,
           "npm": None}.get(name, pyvenv.pins().get(pyvenv.normalize(name)))
    if name in ("PyYAML", "textual", "rich"):
        return pin is not None and own != pin
    return pin is not None and deps.older(own, pin)


def report(engine: str, info: dict | None = None, run=subprocess.run) -> list[dict]:
    """[{name, needed_by, found, status}]: the whole manifest for this platform,
    as `install.sh --check` prints it. `status` is one of deps.STATUSES."""
    info = gather(engine, run) if info is None else info
    platform, tools = info["platform"], info["tools"]
    seen = info["versions"] if "versions" in info else versions(info, run)
    npm_cli = deps.NPM_CLI.get(engine)
    rows = []
    for dep in deps.MANIFEST:
        if not deps.applies(dep, platform):
            continue
        have = seen[dep.name]["found"]
        usable = deps.in_range(dep, have)
        if dep.name == "python":
            usable = usable and info["tomllib"] and info.get("venv_module", True)
        needed = deps.required(dep, engine, platform,
                               npm_cli_missing=bool(npm_cli) and not tools.get(npm_cli))
        # npm ships with Node: it is upgraded with it.
        own = seen[dep.name]["own"]
        rows.append({
            "name": dep.name, "needed_by": ", ".join(dep.needed_by),
            "found": (have[:12] if have and dep.name == "FreeLLMAPI" else have) or "missing",
            "status": deps.status(dep, platform, usable, needed, _own_older(dep.name, own))})
    return rows


def format_table(rows: list[dict]) -> str:
    """The report as aligned columns."""
    columns = ("name", "needed_by", "found", "status")
    heads = ("dependency", "needed by", "found", "status")
    widths = [max(len(h), *(len(r[c]) for r in rows)) for h, c in zip(heads, columns)]
    lines = ["  ".join(h.ljust(w) for h, w in zip(heads, widths)).rstrip()]
    lines += ["  ".join(r[c].ljust(w) for c, w in zip(columns, widths)).rstrip() for r in rows]
    return "\n".join(lines)
