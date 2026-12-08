"""Company OS's one private Python environment: the `venv` folder in the machine home.

It holds the packages the CLI imports (PyYAML) and the terminal app's
(Textual), pinned in tools/company/requirements.txt, so nothing is installed
into the system Python and nobody pip-installs anything by hand. `bin/company`
runs cli.py with this venv's python once the venv is ready; the guard hooks
stay on the system python3 and import only the stdlib.

Only the stdlib is imported here: setup runs this before PyYAML exists (so it
cannot use machine.home(), whose module imports PyYAML). The name is not
`venv`: that would hide the stdlib module setup is checking for.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS = ROOT / "tools" / "company" / "requirements.txt"
# The files whose bytes decide whether the venv is current: REQUIREMENTS and
# what it includes with -r.
_PINNED = (REQUIREMENTS, ROOT / "tools" / "company" / "tui" / "requirements.txt")
# Written last, by `install`: bin/company and install.sh use the venv only
# once it exists, so a build that stopped half way is never picked up.
STAMP = ".company-ready"
SOURCE = "PyPI, through pip"
_RUNS = "import sys; sys.exit(sys.version_info < (3, 11))"
_LISTS = ("import importlib.metadata as m, json; "
          "print(json.dumps({d.metadata['Name']: d.version for d in m.distributions()}))")


class VenvError(RuntimeError):
    pass


def home() -> Path:
    """machine.home(), which this module cannot import."""
    return Path(os.environ.get("COMPANY_HOME") or Path.home() / ".company")


def venv_dir() -> Path:
    return home() / "venv"


def python_path(venv: Path | None = None) -> Path:
    # Unresolved: the symlink is what makes it the venv's python.
    return (venv or venv_dir()) / "bin" / "python"


def running_in(venv: Path | None = None) -> bool:
    return Path(sys.prefix).resolve() == (venv or venv_dir()).resolve()


def normalize(name: str) -> str:
    """A distribution's name as pip compares it."""
    return re.sub(r"[-_.]+", "-", name).lower()


def pins(path: Path = REQUIREMENTS) -> dict[str, str]:
    """{normalized name: version} for every `name==version` line, following -r."""
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith("-r"):
            out.update(pins(path.parent / line[2:].strip()))
        elif "==" in line:
            name, _, version = line.partition("==")
            out[normalize(name)] = version.strip()
    return out


def installed(run=subprocess.run, venv: Path | None = None) -> dict[str, str]:
    """{normalized name: version} of what the venv has; {} if it cannot be read."""
    try:
        out = run([str(python_path(venv)), "-I", "-c", _LISTS], check=True,
                  capture_output=True, text=True, timeout=30).stdout
        return {normalize(n): v for n, v in json.loads(out).items()}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def managed_python_version() -> str | None:
    """The newest Python uv installed for Company OS (install.sh puts each in a
    cpython-VERSION-OS-ARCH-LIBC folder of the machine home's python/), if any."""
    found = []
    for folder in (home() / "python").glob("cpython-*"):
        m = re.match(r"cpython-(\d+(?:\.\d+)+)", folder.name)
        if m and (folder / "bin" / "python3").exists():
            found.append(tuple(int(p) for p in m.group(1).split(".")))
    return ".".join(map(str, max(found))) if found else None


def uv_version(run=subprocess.run) -> str | None:
    """The version of the uv in the machine home (not a uv on PATH), if it runs."""
    try:
        out = run([str(home() / "bin" / "uv"), "--version"], capture_output=True, text=True,
                  check=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"\d+(?:\.\d+)+", out)
    return m.group() if m else None


def can_create() -> bool:
    """Debian and Ubuntu split `venv` (ensurepip) into python3-venv."""
    return all(importlib.util.find_spec(m) for m in ("venv", "ensurepip"))


def digest() -> str:
    return hashlib.sha256(b"\0".join(p.read_bytes() for p in _PINNED)).hexdigest()


def status(run=subprocess.run, venv: Path | None = None) -> dict:
    """{state, path}. `state`: ok (ready, current), missing (no directory),
    broken (its python does not run: it will be rebuilt), outdated (built from
    an older Python than the one running setup: it will be rebuilt), stale
    (runs, but the pins changed or the install never finished: pip runs
    again), foreign (the directory is not a venv: left alone)."""
    venv = venv or venv_dir()
    if not venv.exists():
        state = "missing"
    elif not (venv / "pyvenv.cfg").is_file():
        state = "foreign"
    else:
        try:
            # -I: the current directory is a repo, and must not shadow anything.
            run([str(python_path(venv)), "-I", "-c", _RUNS], check=True,
                capture_output=True, timeout=30)
            stamp = venv / STAMP
            state = "ok" if stamp.is_file() and stamp.read_text().strip() == digest() else "stale"
            if _older_than_running(venv):
                state = "outdated"
        except (OSError, subprocess.SubprocessError):
            state = "broken"
    return {"state": state, "path": str(venv)}


def _older_than_running(venv: Path) -> bool:
    """The venv's pyvenv.cfg names a Python (major, minor) older than the one
    running: it was made from an interpreter Company OS has since moved past."""
    text = (venv / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^version\s*=\s*(\d+)\.(\d+)", text, re.M)
    return bool(m) and (int(m.group(1)), int(m.group(2))) < tuple(sys.version_info[:2])


def commands(state: str, venv: Path | None = None) -> list[list[str]]:
    """What `install` runs for a venv in `state`."""
    venv = venv or venv_dir()
    make = [] if state in ("ok", "stale") else [
        [sys.executable, "-m", "venv", *(["--clear"] if state in ("broken", "outdated") else []),
         str(venv)]]
    return [*make, [str(python_path(venv)), "-m", "pip", "install", "--disable-pip-version-check",
                    "-r", str(REQUIREMENTS)]]


def changes(before: dict, after: dict | None = None) -> list[str]:
    """One line per pinned package, from the versions `before` an install and
    those `after` it (None: nothing was installed): 'PyYAML ok (6.0.3)',
    'upgraded PyYAML 6.0.2 -> 6.0.3' or 'installed PyYAML 6.0.3'."""
    lines = []
    for name, want in pins().items():
        have = before.get(name)
        now = (after or before).get(name) or want
        if have == now:
            lines.append(f"{name} ok ({now})")
        elif have:
            lines.append(f"upgraded {name} {have} -> {now}")
        else:
            lines.append(f"installed {name} {now}")
    return lines


def install(run=subprocess.run, venv: Path | None = None) -> list[str]:
    """Create or repair the venv and install the pins. Idempotent: a current
    venv is left alone. Returns `changes`, one line per pinned package."""
    venv = venv or venv_dir()
    state = status(run, venv)["state"]
    if state == "foreign":
        raise VenvError(f"{venv} exists and is not a venv: move it aside, then re-run")
    before = installed(run, venv) if state in ("ok", "stale") else {}
    if state == "ok":
        return changes(before)
    for argv in commands(state, venv):
        try:
            run(argv, check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            raise VenvError(f"`{' '.join(argv)}` failed: {exc}") from None
    (venv / STAMP).write_text(digest() + "\n")
    return changes(before, installed(run, venv))
