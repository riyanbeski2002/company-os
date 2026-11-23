"""Run a project's test suite inside a macOS Seatbelt sandbox.

`baseline.measure` used to run the verify command as the PM user, so a
project's tests could read `.company/secrets/gate.key` and `~/.ssh`, or
rewrite `.git`. A suite is code the project (or a worker) wrote; it is not
trusted with either. `sandbox-exec` confines it: writes only where the suite
legitimately runs, and no reads of the signing key or the user's credentials.

SBPL rule order matters -- the LAST matching rule wins -- so `profile()` allows
first and denies after.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
ALLOW_ENV = "COMPANY_ALLOW_UNSANDBOXED_TESTS"

# Always writable: scratch space every test runner needs.
_SCRATCH = ("/dev", "/private/tmp", "/private/var/folders")

# Credential stores a test suite has no business reading.
_HOME_SECRETS = (".ssh", ".aws", ".gnupg", ".config/gh")


class SandboxUnavailable(RuntimeError):
    """No Seatbelt here, and the caller did not opt in to unsandboxed tests."""


def _quote(path) -> str:
    real = os.path.realpath(path)
    # SBPL string literals: a quote ends the string early and would let a
    # crafted path inject rules; backslash and newlines are escapes/terminators.
    if any(c in real for c in '"\\\n\r'):
        raise ValueError(f"path cannot be put in a sandbox profile: {real!r}")
    return f'"{real}"'


def _inside(path: str, parent: str) -> bool:
    return path != parent and path.startswith(parent.rstrip("/") + "/")


def profile(writable, deny_write=(), deny_read=()) -> str:
    """SBPL text: deny all writes, allow `writable` (+scratch), then deny
    `deny_write` and `deny_read` on top."""
    allowed = [os.path.realpath(p) for p in writable]
    allowed += [*_SCRATCH, os.path.realpath(tempfile.gettempdir())]
    lines = ["(version 1)", "(allow default)", "(deny file-write*)"]
    lines += [f"(allow file-write* (subpath {_quote(p)}))" for p in allowed]
    lines += [f"(deny file-write* (subpath {_quote(p)}))" for p in deny_write]
    lines += [f"(deny file-read* (subpath {_quote(p)}))" for p in deny_read]
    # A writable dir nested in a denied one (the integration worktree lives
    # under the company root) would otherwise be unwritable: last match wins.
    denied = [os.path.realpath(p) for p in deny_write]
    lines += [f"(allow file-write* (subpath {_quote(p)}))"
              for p in allowed if any(_inside(p, d) for d in denied)]
    return "\n".join(lines) + "\n"


def wrap(cmd: str, profile_text: str) -> list[str]:
    return [SANDBOX_EXEC, "-p", profile_text, "/bin/sh", "-c", cmd]


def mode() -> str:
    """'seatbelt' (usable), 'outer' (present but we are already inside a
    sandbox, e.g. a worker, so nesting is refused) or 'none' (not installed)."""
    if not os.path.exists(SANDBOX_EXEC):
        return "none"
    probe = subprocess.run([SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"],
                           capture_output=True)
    return "seatbelt" if probe.returncode == 0 else "outer"


def suite_sandbox(run_dir: Path, repo: Path, company_root: Path) -> tuple[str, str | None]:
    """How to run the suite that lives in `run_dir`: (mode, profile or None).

    `outer` is already confined, so it runs bare. `none` is refused with
    SandboxUnavailable unless COMPANY_ALLOW_UNSANDBOXED_TESTS=1."""
    found = mode()
    if found == "seatbelt":
        home = Path.home()
        return found, profile(
            writable=[run_dir],
            deny_write=[Path(repo) / ".git", company_root],
            deny_read=[Path(company_root) / "secrets", *(home / p for p in _HOME_SECRETS)])
    if found == "none" and os.environ.get(ALLOW_ENV) != "1":
        raise SandboxUnavailable("test sandbox unavailable")
    return found, None
