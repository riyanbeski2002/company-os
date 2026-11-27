"""Run a project's test suite inside an OS sandbox (Seatbelt or bubblewrap).

`baseline.measure` used to run the verify command as the PM user, so a
project's tests could read `.company/secrets/gate.key` and `~/.ssh`, or
rewrite `.git`. A suite is code the project (or a worker) wrote; it is not
trusted with either. `sandbox-exec` confines it: writes only where the suite
legitimately runs, and no reads of the signing key or the user's credentials.

SBPL rule order matters -- the LAST matching rule wins -- so `profile()` allows
first and denies after.

`Policy` + `wrap_argv` generalise that to any argv and add a network mode;
Linux and WSL2 get the same file confinement from bubblewrap (`bwrap`).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
ALLOW_ENV = "COMPANY_ALLOW_UNSANDBOXED_TESTS"

# Always writable: scratch space every test runner needs.
_SCRATCH = ("/dev", "/private/tmp", "/private/var/folders")

NETWORK_MODES = ("inherit", "none", "loopback", "all")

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


@dataclass(frozen=True)
class Policy:
    """What a sandboxed argv may touch. `network`: 'inherit' and 'all' add no
    rule, 'none' blocks it, 'loopback' allows only `loopback_ports` on
    localhost (Seatbelt only; bubblewrap cannot filter by port)."""
    writable: tuple
    deny_write: tuple
    deny_read: tuple
    network: str = "inherit"
    loopback_ports: tuple = ()

    def __post_init__(self):
        if self.network not in NETWORK_MODES:
            raise ValueError(f"network must be one of {NETWORK_MODES}: {self.network!r}")


def _real(path) -> str:
    real = os.path.realpath(path)
    if '"' in real or "\n" in real:
        raise ValueError(f"path cannot be put in a sandbox policy: {real!r}")
    return real


def _seatbelt_argv(argv, policy: Policy) -> list[str]:
    text = profile(policy.writable, policy.deny_write, policy.deny_read)
    if policy.network in ("none", "loopback"):
        text += "(deny network*)\n"
    if policy.network == "loopback":
        for port in policy.loopback_ports:
            text += f'(allow network-outbound (remote ip "localhost:{int(port)}"))\n'
    return [SANDBOX_EXEC, "-p", text, *argv]


def _bwrap_argv(argv, policy: Policy) -> list[str]:
    writable = [_real(p) for p in policy.writable]
    deny_write = [_real(p) for p in policy.deny_write]
    deny_read = [_real(p) for p in policy.deny_read]
    out = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]
    for p in writable:
        os.makedirs(p, exist_ok=True)
        out += ["--bind", p, p]
    for p in deny_write:
        if os.path.exists(p):
            out += ["--ro-bind", p, p]
    # A writable dir nested in a denied one (the integration worktree lives
    # under the company root) is made read-only by the mount above: bind it again.
    out += [a for p in writable if any(_inside(p, d) for d in deny_write)
            for a in ("--bind", p, p)]
    for p in deny_read:
        if os.path.isdir(p):
            out += ["--tmpfs", p]
        elif os.path.exists(p):
            out += ["--ro-bind", "/dev/null", p]
    out += ["--unshare-pid", "--die-with-parent", "--new-session"]
    if policy.network == "none":
        out.append("--unshare-net")
    return out + ["--", *argv]


def wrap_argv(argv: list[str], policy: Policy, backend: str | None = None) -> list[str]:
    """`argv` confined by `policy` under `backend` (default: `mode()`)."""
    backend = backend or mode()
    if backend not in ("seatbelt", "bwrap"):
        raise SandboxUnavailable(f"no OS sandbox backend to wrap with: {backend!r}")
    for p in (*policy.writable, *policy.deny_write, *policy.deny_read):
        _real(p)
    return (_seatbelt_argv if backend == "seatbelt" else _bwrap_argv)(argv, policy)


def describe(policy: Policy, backend: str | None = None) -> dict:
    """What `wrap_argv` really enforces; callers surface `network_confined`."""
    backend = backend or mode()
    if backend == "seatbelt":
        confined = policy.network in ("none", "loopback")
    else:
        confined = backend == "bwrap" and policy.network == "none"
    return {"backend": backend, "network_confined": confined}


_bwrap_ok: bool | None = None


def _reset_mode_cache() -> None:
    global _bwrap_ok
    _bwrap_ok = None


def _bwrap_usable() -> bool:
    """bwrap is installed AND may create the namespaces we use (Ubuntu 24.04's
    AppArmor blocks unprivileged user namespaces, so presence is not enough).
    Cached: the probe forks. The Seatbelt probe is not, as in RF-06."""
    global _bwrap_ok
    if _bwrap_ok is None:
        _bwrap_ok = False
        if shutil.which("bwrap"):
            try:
                probe = subprocess.run(["bwrap", "--ro-bind", "/", "/", "--unshare-pid", "true"],
                                       capture_output=True, timeout=5)
                _bwrap_ok = probe.returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                pass
    return _bwrap_ok


def mode() -> str:
    """'bwrap' (Linux/WSL2, usable), 'seatbelt' (usable), 'outer' (present but
    we are already inside a sandbox, e.g. a worker, so nesting is refused) or
    'none' (nothing installed)."""
    if sys.platform.startswith("linux") and _bwrap_usable():
        return "bwrap"
    if not os.path.exists(SANDBOX_EXEC):
        return "none"
    probe = subprocess.run([SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"],
                           capture_output=True)
    return "seatbelt" if probe.returncode == 0 else "outer"


def _suite_paths(run_dir: Path, repo: Path, company_root: Path) -> tuple[list, list, list]:
    home = Path.home()
    return ([run_dir],
            [Path(repo) / ".git", company_root],
            [Path(company_root) / "secrets", *(home / p for p in _HOME_SECRETS)])


def suite_policy(run_dir: Path, repo: Path, company_root: Path) -> tuple[str, Policy | None]:
    """How to run the suite that lives in `run_dir`: (mode, Policy or None).

    `outer` is already confined, so it runs bare. `none` is refused with
    SandboxUnavailable unless COMPANY_ALLOW_UNSANDBOXED_TESTS=1."""
    found = mode()
    if found in ("seatbelt", "bwrap"):
        writable, deny_write, deny_read = _suite_paths(run_dir, repo, company_root)
        if found == "bwrap":
            # Seatbelt makes scratch writable itself; under bwrap `/` is read-only.
            scratch = {os.path.realpath(tempfile.gettempdir()), "/tmp", "/var/tmp"}
            writable += sorted(p for p in scratch if os.path.isdir(p))
        return found, Policy(writable, deny_write, deny_read)
    if found == "none" and os.environ.get(ALLOW_ENV) != "1":
        raise SandboxUnavailable("test sandbox unavailable")
    return found, None


def suite_sandbox(run_dir: Path, repo: Path, company_root: Path) -> tuple[str, str | None]:
    """RF-06's form of `suite_policy`: (mode, SBPL profile text or None).
    Seatbelt only -- a profile cannot express bwrap -- so use `suite_policy`."""
    found, policy = suite_policy(run_dir, repo, company_root)
    if found == "bwrap":
        raise SandboxUnavailable("suite_sandbox is Seatbelt-only; use suite_policy")
    if policy is None:
        return found, None
    return found, profile(policy.writable, policy.deny_write, policy.deny_read)
