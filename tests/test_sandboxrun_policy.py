"""TA-02: one OS sandbox policy for any argv -- Seatbelt network modes and a
bubblewrap backend for Linux/WSL2."""

import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import baseline  # noqa: E402
import sandboxrun  # noqa: E402
from sandboxrun import Policy  # noqa: E402


class TestPolicy(unittest.TestCase):
    def test_is_frozen_and_defaults_to_inherit(self):
        policy = Policy([], [], [])
        self.assertEqual((policy.network, policy.loopback_ports), ("inherit", ()))
        with self.assertRaises(Exception):
            policy.network = "none"

    def test_unknown_network_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            Policy([], [], [], network="wifi")

    def test_quote_and_newline_are_rejected_by_both_backends(self):
        for backend in ("seatbelt", "bwrap"):
            for bad in ('/tmp/a"b', "/tmp/a\nb"):
                for kwargs in ({"writable": [bad], "deny_write": [], "deny_read": []},
                               {"writable": [], "deny_write": [bad], "deny_read": []},
                               {"writable": [], "deny_write": [], "deny_read": [bad]}):
                    with self.assertRaises(ValueError):
                        sandboxrun.wrap_argv(["true"], Policy(**kwargs), backend)

    def test_a_backend_that_is_not_usable_is_refused(self):
        for backend in ("outer", "none"):
            with self.assertRaises(sandboxrun.SandboxUnavailable):
                sandboxrun.wrap_argv(["true"], Policy([], [], []), backend)


class TestSeatbeltArgv(unittest.TestCase):
    SOCKETS = "(deny network-outbound (remote unix-socket))"
    DNS = ('(allow network-outbound (remote unix-socket '
           '(path-literal "/private/var/run/mDNSResponder")))')

    def _argv(self, **kwargs):
        argv = sandboxrun.wrap_argv(["echo", "hi"], Policy(["/tmp/w"], ["/tmp/dw"], ["/tmp/dr"],
                                                           **kwargs), "seatbelt")
        self.assertEqual(argv[:2], ["/usr/bin/sandbox-exec", "-p"])
        self.assertEqual(argv[3:], ["echo", "hi"])
        return argv[2]

    def _network_rules(self, **kwargs):
        base = sandboxrun.profile(["/tmp/w"], ["/tmp/dw"], ["/tmp/dr"])
        text = self._argv(**kwargs)
        self.assertTrue(text.startswith(base))
        return [l for l in text[len(base):].splitlines() if "network" in l]

    def test_inherit_and_all_leave_ip_alone_and_deny_unix_sockets_but_dns(self):
        for network in ("inherit", "all"):
            self.assertEqual(self._network_rules(network=network), [self.SOCKETS, self.DNS])

    def test_every_mode_denies_the_keychain_daemons_and_files(self):
        keychains = os.path.realpath(Path.home() / "Library" / "Keychains")
        for network in sandboxrun.NETWORK_MODES:
            lines = self._argv(network=network).splitlines()
            lookup = next(l for l in lines if l.startswith("(deny mach-lookup"))
            for name in ("com.apple.SecurityServer", "com.apple.securityd",
                         "com.apple.securityd.xpc", "com.apple.secd"):
                self.assertIn(f'(global-name "{name}")', lookup)
            self.assertIn(f'(deny file-read* (subpath "{keychains}"))', lines)

    def test_none_denies_the_network_after_the_file_rules(self):
        self.assertEqual(self._network_rules(network="none"),
                         ["(deny network*)", self.SOCKETS])
        lines = self._argv(network="none").splitlines()
        self.assertTrue(any(l.startswith("(deny file-read*")
                            for l in lines[:lines.index("(deny network*)")]))

    def test_loopback_denies_then_allows_each_port(self):
        self.assertEqual(self._network_rules(network="loopback", loopback_ports=(8080, 5432)), [
            "(deny network*)",
            '(allow network-outbound (remote ip "localhost:8080"))',
            '(allow network-outbound (remote ip "localhost:5432"))',
            self.SOCKETS])

    def test_nested_writable_reallow_still_precedes_the_network_rules(self):
        argv = sandboxrun.wrap_argv(
            ["true"], Policy(["/x/c/wt"], ["/x/c"], [], network="none"), "seatbelt")
        lines = argv[2].splitlines()
        self.assertLess(lines.index('(allow file-write* (subpath "/x/c/wt"))',
                                    lines.index('(deny file-write* (subpath "/x/c"))')),
                        lines.index("(deny network*)"))

    @unittest.skipUnless(os.path.exists(sandboxrun.SANDBOX_EXEC), "needs sandbox-exec")
    def test_every_modes_profile_compiles(self):
        # Works inside a sandbox too: a bad rule exits 65 before applying is refused.
        for network in sandboxrun.NETWORK_MODES:
            argv = sandboxrun.wrap_argv(
                ["/usr/bin/true"], Policy([], [], [], network=network, loopback_ports=(1,)),
                "seatbelt")
            result = subprocess.run(argv, capture_output=True, text=True)
            self.assertIn(result.returncode, (0, 71), result.stderr)

    def test_network_confined(self):
        for network, confined in (("inherit", False), ("all", False),
                                  ("none", True), ("loopback", True)):
            self.assertEqual(sandboxrun.describe(Policy([], [], [], network=network), "seatbelt"),
                             {"backend": "seatbelt", "network_confined": confined})


class TestBwrapArgv(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.w = self.tmp / "w"
        self.dw = self.tmp / "dw"
        self.dr_dir = self.tmp / "dr"
        self.dr_file = self.tmp / "key"
        for d in (self.dw, self.dr_dir):
            d.mkdir()
        self.dr_file.write_text("secret\n")

    def _policy(self, **kwargs):
        return Policy([self.w], [self.dw, self.tmp / "gone-w"],
                      [self.dr_dir, self.dr_file, self.tmp / "gone-r"], **kwargs)

    def test_argv_order(self):
        w, dw, drd, drf = map(str, (self.w, self.dw, self.dr_dir, self.dr_file))
        self.assertEqual(
            sandboxrun.wrap_argv(["echo", "hi"], self._policy(), "bwrap"),
            ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
             "--bind", w, w,
             "--ro-bind", dw, dw,
             "--tmpfs", drd,
             "--ro-bind", "/dev/null", drf,
             "--unshare-pid", "--die-with-parent", "--new-session",
             "--", "echo", "hi"])

    def test_missing_writable_is_created_and_missing_denies_are_skipped(self):
        argv = sandboxrun.wrap_argv(["true"], self._policy(), "bwrap")
        self.assertTrue(self.w.is_dir())
        self.assertFalse(any("gone" in a for a in argv))

    def test_every_network_mode_but_inherit_unshares_the_network(self):
        for network in sandboxrun.NETWORK_MODES:
            argv = sandboxrun.wrap_argv(["true"], self._policy(network=network), "bwrap")
            self.assertEqual("--unshare-net" in argv, network != "inherit", network)
            if network != "inherit":
                self.assertLess(argv.index("--unshare-net"), argv.index("--"))

    def test_a_writable_dir_inside_a_denied_one_is_bound_again(self):
        wt = self.dw / "wt"
        argv = sandboxrun.wrap_argv(["true"], Policy([wt], [self.dw], []), "bwrap")
        binds = [i for i, a in enumerate(argv) if a == "--bind"]
        self.assertEqual(len(binds), 2)
        self.assertLess(argv.index("--ro-bind", 4), binds[1])
        self.assertEqual(argv[binds[1] + 1], str(wt))

    def test_paths_are_realpathed(self):
        link = self.tmp / "link"
        link.symlink_to(self.dw)
        argv = sandboxrun.wrap_argv(["true"], Policy([], [link], []), "bwrap")
        self.assertIn(str(self.dw), argv)
        self.assertNotIn(str(link), argv)

    def test_network_confined_unless_inherited(self):
        for network, confined in (("inherit", False), ("all", True),
                                  ("loopback", True), ("none", True)):
            self.assertEqual(sandboxrun.describe(Policy([], [], [], network=network), "bwrap"),
                             {"backend": "bwrap", "network_confined": confined})


class TestBwrapHidesControlSockets(unittest.TestCase):
    """The directories are stand-ins for /tmp, /run, /mnt/wslg and docker.sock."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.hidden = [self.tmp / n for n in ("tmp", "run", "wslg", "runtime")]
        for d in self.hidden:
            d.mkdir()
        self.sock = self.tmp / "docker.sock"
        self.sock.touch()
        for patch in (
                mock.patch.object(sandboxrun, "_BWRAP_HIDDEN",
                                  (*map(str, self.hidden[:3]), str(self.tmp / "absent"))),
                mock.patch.object(sandboxrun, "_BWRAP_SOCKETS", (str(self.sock),)),
                mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.hidden[3])})):
            patch.start()
            self.addCleanup(patch.stop)

    def _argv(self, writable=(), relay=None, network="all", **kwargs):
        return sandboxrun.wrap_argv(["cli", "run"], Policy(
            list(writable), [], [], network=network, relay=relay, **kwargs), "bwrap")

    @staticmethod
    def _mounts(argv, flag):
        return [argv[i + 1] for i, a in enumerate(argv) if a == flag]

    def _relay(self, port=3001, hosts_file=None):
        directory = self.hidden[0] / "relay"
        directory.mkdir(exist_ok=True)
        return mock.Mock(dir=str(directory), path=str(directory / "s"), port=port,
                         hosts_file=hosts_file)

    def test_socket_directories_and_the_docker_socket_are_hidden(self):
        argv = self._argv()
        self.assertEqual(self._mounts(argv, "--tmpfs"), list(map(str, self.hidden)))
        i = argv.index(str(self.sock))
        self.assertEqual(argv[i - 2:i + 1], ["--ro-bind", "/dev/null", str(self.sock)])

    def test_the_real_list_names_every_socket_directory(self):
        # Read from the source: setUp has patched the constants.
        source = Path(sandboxrun.__file__).read_text()
        self.assertIn('_BWRAP_HIDDEN = ("/tmp", "/var/tmp", "/run", "/mnt/wsl", "/mnt/wslg")',
                      source)
        self.assertIn('_BWRAP_SOCKETS = ("/var/run/docker.sock",)', source)

    def test_inherit_hides_nothing(self):
        argv = self._argv(network="inherit")
        self.assertNotIn("--tmpfs", argv)
        self.assertNotIn(str(self.sock), argv)

    def test_a_hidden_directory_is_never_bound_back_but_what_is_inside_it_is(self):
        work, repo = self.hidden[0] / "work", self.hidden[0] / "repo"
        repo.mkdir()
        argv = self._argv([self.hidden[0], self.tmp, work], readable=(repo, self.tmp / "x"))
        self.assertEqual(self._mounts(argv, "--bind"), [str(work)])
        self.assertEqual(self._mounts(argv, "--ro-bind")[1:2], [str(repo)])
        last_tmpfs = max(i for i, a in enumerate(argv) if a == "--tmpfs")
        self.assertGreater(argv.index(str(repo)), last_tmpfs)
        self.assertGreater(argv.index(str(work)), argv.index(str(repo)))

    def test_without_a_relay_the_command_runs_as_given(self):
        argv = self._argv()
        self.assertEqual(argv[argv.index("--"):], ["--", "cli", "run"])

    def test_a_relay_is_bound_in_and_the_command_runs_behind_the_forwarder(self):
        relay = self._relay()
        argv = self._argv(relay=relay)
        self.assertIn(relay.dir, self._mounts(argv, "--ro-bind"))
        self.assertEqual(argv[argv.index("--") + 1:], [
            os.path.realpath(sys.executable), "-I", os.path.realpath(sandboxrun.__file__),
            "--forward", relay.path, "3001", "--", "cli", "run"])
        self.assertNotIn("--cap-add", argv)
        self.assertNotIn("/etc/hosts", " ".join(argv))

    def test_a_remote_provider_resolves_inward_and_may_listen_on_a_low_port(self):
        hosts = str(self.hidden[0] / "relay" / "hosts")
        argv = self._argv(relay=self._relay(443, hosts))
        i = argv.index(hosts)
        self.assertEqual(argv[i - 1:i + 2], ["--ro-bind", hosts, os.path.realpath("/etc/hosts")])
        self.assertEqual(argv[argv.index("--unshare-user"):argv.index("--")], [
            "--unshare-user", "--uid", "0", "--gid", "0",
            "--cap-add", "CAP_NET_BIND_SERVICE"])


class TestSplice(unittest.TestCase):
    def test_bytes_cross_both_ways_and_a_half_close_keeps_the_reply_open(self):
        client, a = socket.socketpair()
        b, upstream = socket.socketpair()
        for s in (client, upstream):
            self.addCleanup(s.close)
            s.settimeout(10)
        thread = threading.Thread(target=sandboxrun._splice, args=(a, b), daemon=True)
        thread.start()
        client.sendall(b"request")
        client.shutdown(socket.SHUT_WR)
        self.assertEqual(upstream.makefile("rb").read(), b"request")
        upstream.sendall(b"reply")
        upstream.close()
        self.assertEqual(client.makefile("rb").read(), b"reply")
        thread.join(10)
        self.assertFalse(thread.is_alive())

    def test_an_ip_address_elsewhere_cannot_be_forwarded_to(self):
        for host in ("10.0.0.5", "2001:db8::1"):
            with self.assertRaises(ValueError):
                sandboxrun.Relay(host, 443)


def _sockets_usable() -> bool:
    """Whether this process may serve and dial unix and TCP sockets: a suite
    already inside a sandbox may not."""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            for family, address in ((socket.AF_UNIX, os.path.join(tmp, "s")),
                                    (socket.AF_INET, ("127.0.0.1", 0))):
                with socket.socket(family) as server, socket.socket(family) as client:
                    server.bind(address)
                    server.listen(1)
                    client.settimeout(3)
                    client.connect(server.getsockname())
    except OSError:
        return False
    return True


def _echo_server(case) -> int:
    """A stand-in provider: answers each request with it upper-cased."""
    server = socket.create_server(("127.0.0.1", 0))
    case.addCleanup(server.close)

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                conn.sendall(conn.makefile("rb").read().upper())

    threading.Thread(target=serve, daemon=True).start()
    return server.getsockname()[1]


def _ask(port: int) -> str:
    return ("import socket;"
            f"s=socket.create_connection(('127.0.0.1',{port}),timeout=10);"
            "s.sendall(b'ping');s.shutdown(socket.SHUT_WR);"
            "print(s.makefile('rb').read().decode())")


@unittest.skipUnless(_sockets_usable(), "needs to bind and dial local sockets")
class TestForwarder(unittest.TestCase):
    """Both halves of the bubblewrap forwarder, without the namespace: the
    inner listener takes a free port, since the provider holds its own."""

    def _relay(self, host="127.0.0.1"):
        relay = sandboxrun.Relay(host, _echo_server(self))
        self.addCleanup(relay.close)
        return relay

    def _forward(self, relay, code):
        with socket.create_server(("127.0.0.1", 0)) as probe:
            port = probe.getsockname()[1]
        return subprocess.run(
            [sys.executable, "-I", sandboxrun.__file__, "--forward", relay.path, str(port),
             "--", sys.executable, "-c", code(port)], capture_output=True, text=True, timeout=60)

    def test_the_command_reaches_the_provider_through_both_halves(self):
        result = self._forward(self._relay(), _ask)
        self.assertEqual((result.returncode, result.stdout), (0, "PING\n"), result.stderr)

    def test_the_commands_exit_code_is_the_forwarders(self):
        relay = self._relay()
        self.assertEqual(self._forward(relay, lambda p: "raise SystemExit(7)").returncode, 7)
        killed = "import os,signal;os.kill(os.getpid(),signal.SIGTERM)"
        self.assertEqual(self._forward(relay, lambda p: killed).returncode, 143)

    def test_close_removes_the_socket(self):
        relay = self._relay()
        relay.close()
        self.assertFalse(os.path.exists(relay.dir))

    def test_a_remote_name_gets_a_hosts_file_pointing_inward(self):
        relay = sandboxrun.Relay("models.example.test", 443)
        self.addCleanup(relay.close)
        self.assertEqual(Path(relay.hosts_file).read_text().splitlines()[0],
                         "127.0.0.1 models.example.test")
        self.assertIsNone(self._relay("localhost").hosts_file)


def _connect_unix(path) -> str:
    return f"import socket;socket.socket(socket.AF_UNIX).connect({str(path)!r})"


class _OutsideSocket:
    """A unix socket served outside the sandbox: the stand-in for tmux's."""

    def _outside_socket(self) -> Path:
        # /tmp, where tmux puts its own, and short enough for a socket path.
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        path = Path(os.path.realpath(tmp.name)) / "tmux"
        server = socket.socket(socket.AF_UNIX)
        self.addCleanup(server.close)
        server.bind(str(path))
        server.listen(8)
        return path

    def _run(self, code, policy):
        argv = sandboxrun.wrap_argv([sys.executable, "-c", code], policy, self.backend)
        return subprocess.run(argv, capture_output=True, text=True, timeout=60)


class TestMode(unittest.TestCase):
    def setUp(self):
        sandboxrun._reset_mode_cache()
        self.addCleanup(sandboxrun._reset_mode_cache)

    def _mode(self, platform, which, run, exists=True):
        with mock.patch.object(sandboxrun.sys, "platform", platform), \
             mock.patch.object(sandboxrun.shutil, "which", return_value=which), \
             mock.patch.object(sandboxrun.os.path, "exists", return_value=exists), \
             mock.patch.object(sandboxrun.subprocess, "run", **run) as runner:
            return sandboxrun.mode(), runner

    def test_seatbelt_on_darwin(self):
        found, _ = self._mode("darwin", None, {"return_value": mock.Mock(returncode=0)})
        self.assertEqual(found, "seatbelt")

    def test_bwrap_on_linux_when_the_probe_passes(self):
        found, runner = self._mode("linux", "/usr/bin/bwrap",
                                   {"return_value": mock.Mock(returncode=0)}, exists=False)
        self.assertEqual(found, "bwrap")
        self.assertEqual(runner.call_args.args[0],
                         ["bwrap", "--ro-bind", "/", "/", "--unshare-pid", "true"])
        self.assertEqual(runner.call_args.kwargs["timeout"], 5)

    def test_linux_without_bwrap_is_none(self):
        found, runner = self._mode("linux", None, {}, exists=False)
        self.assertEqual(found, "none")
        runner.assert_not_called()

    def test_blocked_user_namespaces_are_not_bwrap(self):
        found, _ = self._mode("linux", "/usr/bin/bwrap",
                              {"return_value": mock.Mock(returncode=1)}, exists=False)
        self.assertEqual(found, "none")

    def test_a_hung_or_missing_probe_is_not_bwrap(self):
        for exc in (subprocess.TimeoutExpired("bwrap", 5), OSError()):
            sandboxrun._reset_mode_cache()
            found, _ = self._mode("linux", "/usr/bin/bwrap", {"side_effect": exc}, exists=False)
            self.assertEqual(found, "none")

    def test_the_bwrap_probe_is_cached_until_reset(self):
        with mock.patch.object(sandboxrun.sys, "platform", "linux"), \
             mock.patch.object(sandboxrun.shutil, "which", return_value="/usr/bin/bwrap"), \
             mock.patch.object(sandboxrun.subprocess, "run",
                               return_value=mock.Mock(returncode=0)) as runner:
            self.assertEqual((sandboxrun.mode(), sandboxrun.mode()), ("bwrap", "bwrap"))
            self.assertEqual(runner.call_count, 1)
            sandboxrun._reset_mode_cache()
            sandboxrun.mode()
            self.assertEqual(runner.call_count, 2)


class TestSuitePolicy(unittest.TestCase):
    ARGS = (Path("/r/wt"), Path("/r"), Path("/r/.company"))

    def test_bwrap_gets_a_policy_with_scratch_space(self):
        with mock.patch.object(sandboxrun, "mode", return_value="bwrap"):
            found, policy = sandboxrun.suite_policy(*self.ARGS)
        self.assertEqual(found, "bwrap")
        self.assertEqual(policy.writable[0], Path("/r/wt"))
        self.assertIn(os.path.realpath(tempfile.gettempdir()), policy.writable)
        self.assertEqual(list(policy.deny_write), [Path("/r/.git"), Path("/r/.company")])
        self.assertIn(Path("/r/.company/secrets"), policy.deny_read)
        self.assertEqual(policy.network, "inherit")

    def test_none_is_refused_unless_opted_in_and_outer_runs_bare(self):
        with mock.patch.object(sandboxrun, "mode", return_value="none"):
            with mock.patch.dict(os.environ, {}):
                os.environ.pop(sandboxrun.ALLOW_ENV, None)
                with self.assertRaises(sandboxrun.SandboxUnavailable):
                    sandboxrun.suite_policy(*self.ARGS)
            with mock.patch.dict(os.environ, {sandboxrun.ALLOW_ENV: "1"}):
                self.assertEqual(sandboxrun.suite_policy(*self.ARGS), ("none", None))
        with mock.patch.object(sandboxrun, "mode", return_value="outer"):
            self.assertEqual(sandboxrun.suite_policy(*self.ARGS), ("outer", None))

    def test_the_profile_form_refuses_bwrap(self):
        with mock.patch.object(sandboxrun, "mode", return_value="bwrap"):
            with self.assertRaises(sandboxrun.SandboxUnavailable):
                sandboxrun.suite_sandbox(*self.ARGS)


class TestMeasurePolicy(unittest.TestCase):
    def test_a_policy_runs_the_wrapped_shell_command(self):
        policy = Policy([], [], [])
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(baseline.sandboxrun, "wrap_argv",
                               return_value=["/bin/sh", "-c", "echo wrapped"]) as wrap:
            result = baseline.measure(Path(tmp), "true", policy=policy)
        wrap.assert_called_once_with(["/bin/sh", "-c", "true"], policy)
        self.assertIn("wrapped", result["output_tail"])


def _real_backend_tests(backend):
    return unittest.skipUnless(sandboxrun.mode() == backend, f"needs a usable {backend}")


class _Confinement:
    backend = None

    def test_reads_and_writes_are_confined(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(os.path.realpath(tmp))
            writable, no_write, no_read = tmp / "w", tmp / "dw", tmp / "dr"
            for d in (writable, no_write, no_read):
                d.mkdir()
            (no_read / "gate.key").write_text("secret\n")
            (tmp / "file.key").write_text("secret\n")
            policy = Policy([writable], [no_write], [no_read, tmp / "file.key"])

            def run(cmd):
                argv = sandboxrun.wrap_argv(["/bin/sh", "-c", cmd], policy, self.backend)
                return subprocess.run(argv, capture_output=True, text=True)

            for secret in (no_read / "gate.key", tmp / "file.key"):
                read = run(f"cat '{secret}'")
                self.assertNotEqual(read.returncode, 0)
                self.assertNotIn("secret", read.stdout)
            self.assertEqual(run(f"echo ok > '{writable / 'f'}'").returncode, 0)
            self.assertEqual((writable / "f").read_text(), "ok\n")
            self.assertNotEqual(run(f"echo no > '{no_write / 'f'}'").returncode, 0)
            self.assertFalse((no_write / "f").exists())


@_real_backend_tests("bwrap")
class TestBwrapConfinement(_Confinement, _OutsideSocket, unittest.TestCase):
    backend = "bwrap"

    def test_a_unix_socket_outside_cannot_be_connected_to(self):
        path = self._outside_socket()
        self.assertEqual(subprocess.run([sys.executable, "-c", _connect_unix(path)]).returncode, 0)
        for network in ("all", "loopback", "none"):
            result = self._run(_connect_unix(path), Policy([], [], [], network=network))
            self.assertNotEqual(result.returncode, 0, network)

    def test_only_the_relayed_provider_is_reachable(self):
        provider, other = _echo_server(self), _echo_server(self)
        relay = sandboxrun.Relay("localhost", provider)
        self.addCleanup(relay.close)
        policy = Policy([], [], [], network="all", relay=relay)
        result = self._run(_ask(provider), policy)
        self.assertEqual((result.returncode, result.stdout), (0, "PING\n"), result.stderr)
        self.assertNotEqual(self._run(_ask(other), policy).returncode, 0)

    def test_a_low_port_can_be_listened_on_for_a_remote_provider(self):
        relay = sandboxrun.Relay("models.example.invalid", 443)
        self.addCleanup(relay.close)
        code = ("import socket;"
                "socket.create_connection(('models.example.invalid',443),timeout=10)")
        result = self._run(code, Policy([], [], [], network="all", relay=relay))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_network_none_has_no_route_out(self):
        argv = sandboxrun.wrap_argv(["/bin/sh", "-c", "cat /proc/net/dev | wc -l"],
                                    Policy([], [], [], network="none"), "bwrap")
        out = subprocess.run(argv, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0)
        self.assertLessEqual(int(out.stdout), 3)  # two header lines, loopback at most


@_real_backend_tests("seatbelt")
class TestSeatbeltConfinement(_Confinement, _OutsideSocket, unittest.TestCase):
    backend = "seatbelt"

    def test_a_unix_socket_outside_cannot_be_connected_to_in_any_mode(self):
        path = self._outside_socket()
        self.assertEqual(subprocess.run([sys.executable, "-c", _connect_unix(path)]).returncode, 0)
        for network in sandboxrun.NETWORK_MODES:
            # Writable too: the file rules are not what stops the connection.
            policy = Policy([path.parent], [], [], network=network)
            self.assertNotEqual(self._run(_connect_unix(path), policy).returncode, 0, network)

    def test_the_resolvers_socket_stays_open_to_a_networked_process(self):
        dns = _connect_unix(sandboxrun._SEATBELT_DNS)
        self.assertEqual(self._run(dns, Policy([], [], [], network="all")).returncode, 0)
        self.assertNotEqual(self._run(dns, Policy([], [], [], network="none")).returncode, 0)

    def test_files_under_library_keychains_cannot_be_read(self):
        with tempfile.TemporaryDirectory() as home:
            item = Path(home) / "Library" / "Keychains" / "login.keychain-db"
            item.parent.mkdir(parents=True)
            item.write_text("sentinel")
            with mock.patch.dict(os.environ, {"HOME": home}):
                result = self._run(f"print(open({str(item)!r}).read())",
                                   Policy([home], [], [], network="all"))
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("sentinel", result.stdout)

    def _connect(self, network, ports):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            port = server.getsockname()[1]
            code = ("import socket,sys;"
                    f"socket.create_connection(('127.0.0.1', {port}), timeout=3)")
            policy = Policy([], [], [], network=network,
                            loopback_ports=ports(port))
            argv = sandboxrun.wrap_argv([sys.executable, "-c", code], policy, "seatbelt")
            return subprocess.run(argv, capture_output=True).returncode

    def test_loopback_allows_only_the_listed_port(self):
        self.assertEqual(self._connect("loopback", lambda port: (port,)), 0)
        self.assertNotEqual(self._connect("loopback", lambda port: (port + 1,)), 0)

    def test_none_blocks_the_connection(self):
        self.assertNotEqual(self._connect("none", lambda port: ()), 0)

    def test_inherit_allows_the_connection(self):
        self.assertEqual(self._connect("inherit", lambda port: ()), 0)


@_real_backend_tests("seatbelt")
class TestSeatbeltKeychain(unittest.TestCase):
    """A throwaway keychain under a throwaway HOME, outside Library/Keychains,
    so only the daemon lookup stands between the sandbox and its items. Each
    command must first work bare, or its failure inside would prove nothing."""
    SENTINEL = "co-keychain-sentinel"
    HOST = "git.example.invalid"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name))
        (self.home / "Library" / "Preferences").mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items() if k not in ("GIT_ASKPASS", "SSH_ASKPASS")}
        self.env.update(HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0")
        # Rewriting the search list is only safe if it is this HOME's own.
        listed = self._security("list-keychains", "-d", "user").stdout
        if str(Path.home() / "Library" / "Keychains") in listed:
            self.skipTest("security ignores HOME here: not touching the user's search list")
        self.keychain = str(self.home / "throwaway.keychain-db")
        self._security("create-keychain", "-p", "pw", self.keychain)
        self.addCleanup(self._security, "delete-keychain", self.keychain)
        self._security("unlock-keychain", "-p", "pw", self.keychain)
        self._security("list-keychains", "-d", "user", "-s", self.keychain)
        self._security("add-generic-password", "-s", "co-test", "-a", "co", "-A",
                       "-w", self.SENTINEL, self.keychain)
        self._security("add-internet-password", "-s", self.HOST, "-a", "co", "-r", "htps",
                       "-A", "-w", self.SENTINEL, self.keychain)

    def _run(self, argv, stdin="", sandboxed=False):
        if sandboxed:
            argv = sandboxrun.wrap_argv(argv, Policy([self.home], [], [], network="all"),
                                        "seatbelt")
        return subprocess.run(argv, input=stdin, env=self.env, cwd=self.home,
                              capture_output=True, text=True, timeout=30)

    def _security(self, *args):
        result = self._run(["/usr/bin/security", *args])
        if result.returncode != 0:
            self.skipTest(f"security {args[0]} failed here: {result.stderr.strip()}")
        return result

    def _assert_only_bare(self, argv, stdin=""):
        bare = self._run(argv, stdin)
        if self.SENTINEL not in bare.stdout:
            self.skipTest(f"does not work bare here: {bare.stderr.strip()}")
        inside = self._run(argv, stdin, sandboxed=True)
        self.assertNotEqual(inside.returncode, 0)
        self.assertNotIn(self.SENTINEL, inside.stdout)

    def test_security_find_generic_password_fails(self):
        self._assert_only_bare(["/usr/bin/security", "find-generic-password",
                                "-s", "co-test", "-w", self.keychain])

    def test_gits_osxkeychain_helper_fails(self):
        self._assert_only_bare(["git", "-c", "credential.helper=",
                                "-c", "credential.helper=osxkeychain", "credential", "fill"],
                               f"protocol=https\nhost={self.HOST}\n\n")


if __name__ == "__main__":
    unittest.main()
