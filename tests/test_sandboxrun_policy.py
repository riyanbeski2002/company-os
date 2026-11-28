"""TA-02: one OS sandbox policy for any argv -- Seatbelt network modes and a
bubblewrap backend for Linux/WSL2."""

import os
import socket
import subprocess
import sys
import tempfile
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
    def _argv(self, **kwargs):
        argv = sandboxrun.wrap_argv(["echo", "hi"], Policy(["/tmp/w"], ["/tmp/dw"], ["/tmp/dr"],
                                                           **kwargs), "seatbelt")
        self.assertEqual(argv[:2], ["/usr/bin/sandbox-exec", "-p"])
        self.assertEqual(argv[3:], ["echo", "hi"])
        return argv[2]

    def test_inherit_and_all_add_no_network_rule(self):
        base = sandboxrun.profile(["/tmp/w"], ["/tmp/dw"], ["/tmp/dr"])
        for network in ("inherit", "all"):
            self.assertEqual(self._argv(network=network), base)

    def test_none_denies_the_network_after_the_file_rules(self):
        lines = self._argv(network="none").splitlines()
        self.assertEqual(lines[-1], "(deny network*)")
        self.assertTrue(all(not l.startswith("(allow network") for l in lines))
        self.assertTrue(any(l.startswith("(deny file-read*") for l in lines[:-1]))

    def test_loopback_denies_then_allows_each_port(self):
        lines = self._argv(network="loopback", loopback_ports=(8080, 5432)).splitlines()
        self.assertEqual(lines[-3:], [
            "(deny network*)",
            '(allow network-outbound (remote ip "localhost:8080"))',
            '(allow network-outbound (remote ip "localhost:5432"))'])

    def test_nested_writable_reallow_still_precedes_the_network_rules(self):
        argv = sandboxrun.wrap_argv(
            ["true"], Policy(["/x/c/wt"], ["/x/c"], [], network="none"), "seatbelt")
        lines = argv[2].splitlines()
        self.assertLess(lines.index('(allow file-write* (subpath "/x/c/wt"))',
                                    lines.index('(deny file-write* (subpath "/x/c"))')),
                        lines.index("(deny network*)"))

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

    def test_only_network_none_unshares_the_network(self):
        for network in ("inherit", "all", "loopback", "none"):
            argv = sandboxrun.wrap_argv(["true"], self._policy(network=network), "bwrap")
            self.assertEqual("--unshare-net" in argv, network == "none", network)
            if network == "none":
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

    def test_network_confined_only_for_none(self):
        for network, confined in (("inherit", False), ("all", False),
                                  ("loopback", False), ("none", True)):
            self.assertEqual(sandboxrun.describe(Policy([], [], [], network=network), "bwrap"),
                             {"backend": "bwrap", "network_confined": confined})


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
class TestBwrapConfinement(_Confinement, unittest.TestCase):
    backend = "bwrap"

    def test_network_none_has_no_route_out(self):
        argv = sandboxrun.wrap_argv(["/bin/sh", "-c", "cat /proc/net/dev | wc -l"],
                                    Policy([], [], [], network="none"), "bwrap")
        out = subprocess.run(argv, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0)
        self.assertLessEqual(int(out.stdout), 3)  # two header lines, loopback at most


@_real_backend_tests("seatbelt")
class TestSeatbeltConfinement(_Confinement, unittest.TestCase):
    backend = "seatbelt"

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


if __name__ == "__main__":
    unittest.main()
