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

A unix socket is a way out of any file sandbox: tmux, Docker, D-Bus and WSL
interop run what they are sent, outside it. Seatbelt denies connecting to any.
bubblewrap, in every network mode but 'inherit', unshares the network, hides
the directories those sockets live in, and reaches the one provider through
`Relay` (launcher side) and `--forward` (this file, run inside the sandbox, so
it imports the stdlib only).
"""

from __future__ import annotations

import ipaddress
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
ALLOW_ENV = "COMPANY_ALLOW_UNSANDBOXED_TESTS"

# Always writable: scratch space every test runner needs.
_SCRATCH = ("/dev", "/private/tmp", "/private/var/folders")

NETWORK_MODES = ("inherit", "none", "loopback", "all")
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")

# The one unix socket a networked process needs: macOS resolves names through it.
_SEATBELT_DNS = "/private/var/run/mDNSResponder"
# securityd answers `security` and git's osxkeychain helper for the whole
# keychain, whatever files the caller may read.
_KEYCHAIN_SERVICES = ("com.apple.SecurityServer", "com.apple.securityd",
                      "com.apple.securityd.xpc", "com.apple.secd")
# Where control sockets live: /tmp has tmux's; /run has the user's D-Bus and
# systemd (/run/user/$UID), Docker, Podman and WSL interop (/run/WSL).
_BWRAP_HIDDEN = ("/tmp", "/var/tmp", "/run", "/mnt/wsl", "/mnt/wslg")
# Under /run on most distros; masked by itself where /var/run is its own directory.
_BWRAP_SOCKETS = ("/var/run/docker.sock",)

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
    """What a sandboxed argv may touch. `network`: 'inherit' and 'all' leave IP
    alone, 'none' blocks it, 'loopback' allows only `loopback_ports` on
    localhost. bubblewrap cannot filter by port: in every mode but 'inherit' it
    gives a private network whose only way out is `relay`, and `readable` names
    what must stay visible inside the directories it then hides."""
    writable: tuple
    deny_write: tuple
    deny_read: tuple
    network: str = "inherit"
    loopback_ports: tuple = ()
    readable: tuple = ()
    relay: "Relay | None" = None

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
    text += "(deny network-outbound (remote unix-socket))\n"
    if policy.network in ("inherit", "all"):
        text += ("(allow network-outbound (remote unix-socket "
                 f'(path-literal "{_SEATBELT_DNS}")))\n')
    names = " ".join(f'(global-name "{n}")' for n in _KEYCHAIN_SERVICES)
    text += f"(deny mach-lookup {names})\n"
    text += f"(deny file-read* (subpath {_quote(Path.home() / 'Library' / 'Keychains')}))\n"
    return [SANDBOX_EXEC, "-p", text, *argv]


def _hidden_dirs() -> list[str]:
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    found = [os.path.realpath(p) for p in (*_BWRAP_HIDDEN, runtime)
             if os.path.isabs(p) and os.path.isdir(p)]
    return [p for p in dict.fromkeys(found) if p != "/"]


def _bwrap_argv(argv, policy: Policy) -> list[str]:
    writable = [_real(p) for p in policy.writable]
    deny_write = [_real(p) for p in policy.deny_write]
    deny_read = [_real(p) for p in policy.deny_read]
    isolated, relay = policy.network != "inherit", policy.relay
    out = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]
    if isolated:
        hidden = _hidden_dirs()
        out += [a for p in hidden for a in ("--tmpfs", p)]
        # Binding a hidden directory (or a parent of one) would put it back.
        writable = [p for p in writable
                    if not any(p == h or _inside(h, p) for h in hidden)]
        # Mounted before the writable binds, which may sit inside one of these.
        kept = list(policy.readable)
        if relay:
            # Under a venv sys.executable is a symlink to the real interpreter:
            # run that one, and keep both it and the venv readable.
            python = os.path.realpath(sys.executable)
            kept += [relay.dir, __file__, python, sys.base_prefix, sys.prefix]
        out += [a for p in dict.fromkeys(map(_real, kept))
                if os.path.exists(p) and any(_inside(p, h) for h in hidden)
                for a in ("--ro-bind", p, p)]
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
    if isolated:
        for sock in map(os.path.realpath, _BWRAP_SOCKETS):
            if os.path.exists(sock) and not any(_inside(sock, h) for h in hidden):
                out += ["--ro-bind", "/dev/null", sock]
    out += ["--unshare-pid", "--die-with-parent", "--new-session"]
    if isolated:
        out.append("--unshare-net")
        if relay:
            if relay.hosts_file:
                out += ["--ro-bind", relay.hosts_file, os.path.realpath("/etc/hosts")]
            if relay.port < 1024:
                # The listener needs the capability in the user namespace that
                # owns the network: uid 0 stops bwrap nesting a second one.
                out += ["--unshare-user", "--uid", "0", "--gid", "0",
                        "--cap-add", "CAP_NET_BIND_SERVICE"]
            argv = [python, "-I", os.path.realpath(__file__), "--forward",
                    relay.path, str(relay.port), "--", *argv]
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
        confined = backend == "bwrap" and policy.network != "inherit"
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


def _pipe(source: socket.socket, sink: socket.socket) -> None:
    try:
        while data := source.recv(65536):
            sink.sendall(data)
        sink.shutdown(socket.SHUT_WR)  # half-close: the reply may still be coming
    except OSError:
        for end in (source, sink):  # one side broke: wake the other direction too
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _splice(a: socket.socket, b: socket.socket) -> None:
    """Copy both ways between two connected sockets until both directions end."""
    back = threading.Thread(target=_pipe, args=(b, a), daemon=True)
    back.start()
    _pipe(a, b)
    back.join()
    a.close()
    b.close()


def _serve(server: socket.socket, dial) -> None:
    """In background threads, splice every connection to `server` onto `dial()`."""
    def handle(client):
        try:
            upstream = dial()
        except OSError:
            client.close()
            return
        _splice(client, upstream)

    def accept():
        while True:
            try:
                client, _ = server.accept()
            except OSError:
                return  # closed
            threading.Thread(target=handle, args=(client,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()


class Relay:
    """The one way out of a bubblewrap sandbox's private network, launcher
    side: a unix socket whose every connection goes to one fixed host:port. The
    sandbox gets its directory read-only, and `_forward` listens inside on that
    same port, so the CLI keeps its base URL and TLS stays end to end."""

    def __init__(self, host: str, port: int):
        self.host, self.port = host, int(port)
        remote = host not in LOOPBACK_HOSTS
        if remote:
            try:
                ipaddress.ip_address(host)
            except ValueError:
                pass
            else:
                raise ValueError(f"{host}: a private network can only forward to this "
                                 f"machine or to a host name, not to an IP address")
        # Short on purpose: a unix socket's path is limited to about 100 bytes.
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="co-relay-"))
        self.path = os.path.join(self.dir, "s")
        self.hosts_file = None
        self._server = socket.socket(socket.AF_UNIX)
        try:
            if remote:
                # Inside the sandbox the provider's name is the forwarder.
                self.hosts_file = os.path.join(self.dir, "hosts")
                real = Path("/etc/hosts")
                Path(self.hosts_file).write_text(
                    f"127.0.0.1 {host}\n" + (real.read_text() if real.exists() else ""))
            self._server.bind(self.path)
            self._server.listen()
        except OSError:
            self.close()
            raise
        _serve(self._server, self._dial)

    def _dial(self) -> socket.socket:
        upstream = socket.create_connection((self.host, self.port), timeout=30)
        upstream.settimeout(None)  # a streamed reply may be quiet for a long time
        return upstream

    def close(self) -> None:
        try:
            self._server.shutdown(socket.SHUT_RDWR)  # wakes accept() on Linux
        except OSError:
            pass
        self._server.close()
        shutil.rmtree(self.dir, ignore_errors=True)


def _forward(path: str, port: int, argv: list[str]) -> int:
    """Sandbox side of `Relay`: listen on localhost:`port`, splice each
    connection onto the unix socket at `path`, and run `argv` until it exits."""
    def dial():
        upstream = socket.socket(socket.AF_UNIX)
        upstream.connect(path)
        return upstream

    _serve(socket.create_server(("127.0.0.1", port)), dial)
    try:
        _serve(socket.create_server(("::1", port), family=socket.AF_INET6), dial)
    except OSError:
        pass  # no IPv6 loopback here; 'localhost' still reaches 127.0.0.1
    code = subprocess.call(argv)
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    # --forward <socket> <port> -- <argv...>
    if len(sys.argv) < 6 or sys.argv[1] != "--forward" or sys.argv[4] != "--":
        sys.exit("usage: sandboxrun.py --forward <socket> <port> -- <command...>")
    sys.exit(_forward(sys.argv[2], int(sys.argv[3]), sys.argv[5:]))
