"""TC2-05: setup installs Node 22 for Company OS alone when the engine needs
Node and none in range is found. No network: nodeinstall.download is a fake that
serves a tarball built here and a SHASUMS256.txt, and `run` answers the
`--version` probes. Nothing is downloaded, built or started."""

import hashlib
import io
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools" / "install"))

import freellmapi  # noqa: E402
import nodecheck  # noqa: E402
import nodeinstall  # noqa: E402
import setup  # noqa: E402
import test_install_setup as base  # noqa: E402

VERSION = nodeinstall.NODE_VERSION
BASE_URL = f"https://nodejs.org/dist/v{VERSION}"
MISSING = ["node not found; FreeLLMAPI needs >=20.18.0 and <25: fix-node"]


def release_tarball(top: str, files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path, data in files.items():
            member = tarfile.TarInfo(f"{top}/{path}")
            member.size, member.mode = len(data), 0o755
            tar.addfile(member, io.BytesIO(data))
    return buf.getvalue()


class NodeBase(base.Base):
    def setUp(self):
        super().setUp()
        self.managed = self.chome / "node"
        self.name = nodeinstall.archive_name()
        self.served = {}  # url -> bytes
        self.fetched = []
        self.serve(self.release())
        self.patch(mock.patch.object(nodeinstall, "download", side_effect=self.fake_download))
        self.paths = []  # PATH as FreeLLMAPI's install saw it
        self.install.side_effect = lambda *a, **k: self.paths.append(os.environ["PATH"])

    def release(self, **over) -> bytes:
        return release_tarball(self.name.removesuffix(".tar.gz"),
                               {"bin/node": b"#!/bin/sh\n", "bin/npm": b"#!/bin/sh\n", **over})

    def serve(self, tarball: bytes, digest: str | None = None):
        digest = digest or hashlib.sha256(tarball).hexdigest()
        self.served[f"{BASE_URL}/{self.name}"] = tarball
        self.served[f"{BASE_URL}/SHASUMS256.txt"] = (
            f"{'0' * 64}  node-v{VERSION}-other.tar.gz\n{digest}  {self.name}\n").encode()

    def fake_download(self, url, dest):
        self.fetched.append(url)
        Path(dest).write_bytes(self.served[url])

    def fake_run(self, argv, **kwargs):
        """The managed Node answers --version once unpacked; a bare node or npm
        is not on this machine's PATH."""
        if argv[-1] == "--version" and Path(argv[0]).name in ("node", "npm"):
            if not Path(argv[0]).is_absolute():
                raise FileNotFoundError(argv[0])
            version = f"v{VERSION}\n" if Path(argv[0]).name == "node" else "10.9.0\n"
            return setup.subprocess.CompletedProcess(argv, 0, version, "")
        return super().fake_run(argv, **kwargs)

    def put_managed(self):
        (self.managed / "bin").mkdir(parents=True)
        for name in ("node", "npm"):
            (self.managed / "bin" / name).write_text("#!/bin/sh\n")

    def run_free(self, *args, problems=MISSING, **kwargs):
        os.environ["MY_KEY"] = base.KEY
        return self.setup_run("--engine", "free", "--key-env", "MY_KEY", "--skip-self-test",
                              *args, info=self.info(node_problems=problems), **kwargs)

    def downloads(self):
        root = self.chome / "downloads"
        return [p for p in root.rglob("*") if p.is_file()] if root.exists() else []


class TestInstall(NodeBase):
    def test_missing_node_is_offered_downloaded_verified_unpacked_and_used(self):
        self.assertEqual(self.run_free("--yes", "--non-interactive", "--accept-terms"), 0,
                         self.err)
        self.assertIn(f"Node {VERSION}", self.out)
        self.assertIn("no admin rights", self.out)
        self.assertEqual(self.fetched, [f"{BASE_URL}/SHASUMS256.txt", f"{BASE_URL}/{self.name}"])
        self.assertTrue((self.managed / "bin" / "node").is_file())
        self.assertEqual(self.downloads(), [])
        # FreeLLMAPI's npm ci / npm run build see the managed Node first.
        self.assertEqual(self.paths[0].split(os.pathsep)[0], str(self.managed / "bin"))
        # ...and the gateway service runs it by absolute path, not whatever `node` is later.
        unit = freellmapi.service(self.chome / "freellmapi", platform="darwin")
        self.assertIn(str(self.managed / "bin" / "node"), next(iter(unit["files"].values())).decode())

    def test_interactive_yes_installs(self):
        code = self.run_free(interactive=True, answers=["y", "yes", "n"], keys=[base.KEY])
        self.assertEqual(code, 0, self.err)
        self.assertIn("Install it? [y/N]", self.prompts[0])
        self.assertTrue((self.managed / "bin" / "node").is_file())

    def test_checksum_mismatch_is_refused_and_deleted(self):
        self.serve(self.release(), digest="f" * 64)
        self.assertEqual(self.run_free("--yes", "--non-interactive", "--accept-terms"), 1)
        self.assertIn("does not match SHASUMS256.txt", self.err)
        self.assertIn("nodejs.org/en/download", self.err)
        self.assertIn("nvm", self.err)
        self.assertIn(str(self.chome / "downloads"), self.err)
        self.assertFalse(self.managed.exists())
        self.assertEqual(self.downloads(), [])
        self.install.assert_not_called()

    def test_an_archive_the_sums_do_not_list_is_refused(self):
        self.served[f"{BASE_URL}/SHASUMS256.txt"] = f"{'0' * 64}  other.tar.gz\n".encode()
        self.assertEqual(self.run_free("--yes", "--non-interactive", "--accept-terms"), 1)
        self.assertIn("does not list", self.err)
        self.assertFalse(self.managed.exists())
        self.assertEqual(self.downloads(), [])

    def test_a_failed_download_stops_setup_and_says_where(self):
        self.patch(mock.patch.object(
            nodeinstall, "download", side_effect=nodeinstall.NodeInstallError("offline")))
        self.assertEqual(self.run_free("--yes", "--non-interactive", "--accept-terms"), 1)
        self.assertIn("offline", self.err)
        self.assertIn(str(self.chome / "downloads"), self.err)
        self.assertFalse(self.managed.exists())

    def test_an_archive_that_escapes_its_folder_is_refused(self):
        self.serve(self.release(**{"../../escape": b"x"}))
        self.assertEqual(self.run_free("--yes", "--non-interactive", "--accept-terms"), 1)
        self.assertFalse((self.chome.parent / "escape").exists())
        self.assertFalse(self.managed.exists())

    def test_no_terminal_without_yes_means_no(self):
        before = base.snapshot(self.base)
        self.assertEqual(self.run_free("--non-interactive", "--accept-terms"), 1)
        self.assertEqual(self.fetched, [])
        self.assertIn("free models need Node", self.err)
        self.assertIn("nodejs.org/en/download", self.err)
        self.assertEqual(base.snapshot(self.base), before)

    def test_answering_no_stops_with_nothing_changed(self):
        before = base.snapshot(self.base)
        self.assertEqual(self.run_free(interactive=True, answers=["n"]), 1)
        self.assertEqual(self.fetched, [])
        self.assertEqual(base.snapshot(self.base), before)

    def test_without_accept_terms_nothing_is_downloaded(self):
        self.assertEqual(self.run_free("--yes", "--non-interactive"), 1)
        self.assertIn("--accept-terms", self.err)
        self.assertEqual(self.fetched, [])

    def test_dry_run_prints_the_steps_and_writes_nothing(self):
        before = base.snapshot(self.base)
        self.assertEqual(self.run_free("--dry-run", "--yes"), 0, self.err)
        self.assertIn(f"download {BASE_URL}/{self.name}", self.out)
        self.assertIn("SHASUMS256.txt", self.out)
        self.assertIn(str(self.managed), self.out)
        self.assertEqual(self.fetched, [])
        self.assertEqual(base.snapshot(self.base), before)

    def test_homebrew_is_offered_only_when_it_exists(self):
        with mock.patch.object(nodecheck.shutil, "which", return_value=None):
            self.assertEqual(self.run_free("--non-interactive", "--accept-terms"), 1)
        self.assertNotIn("brew", self.err)
        (self.bin / "brew").write_text("#!/bin/sh\n")
        (self.bin / "brew").chmod(0o755)
        self.assertEqual(self.run_free("--non-interactive", "--accept-terms"), 1)
        self.assertIn("brew install node@22", self.err)


class TestNoOffer(NodeBase):
    def test_node_in_range_is_not_offered(self):
        self.assertEqual(self.run_free("--yes", "--non-interactive", "--accept-terms",
                                       problems=[]), 0, self.err)
        self.assertNotIn("Node.js", self.out)
        self.assertEqual(self.fetched, [])
        self.assertFalse(self.managed.exists())

    def test_the_managed_node_is_reused(self):
        self.put_managed()
        self.assertEqual(self.run_free("--yes", "--non-interactive", "--accept-terms",
                                       problems=[]), 0, self.err)
        self.assertEqual(self.fetched, [])
        self.assertEqual(self.paths[0].split(os.pathsep)[0], str(self.managed / "bin"))
        self.assertIn("using Company OS's own", self.out)

    def test_a_second_run_installs_nothing_again(self):
        self.assertEqual(self.run_free("--yes", "--non-interactive", "--accept-terms"), 0)
        self.fetched.clear()
        # What prereqs sees now: the managed Node answers.
        self.assertEqual(self.run_free("--yes", "--non-interactive", "--accept-terms",
                                       problems=[]), 0, self.err)
        self.assertEqual(self.fetched, [])


class TestEnginesThatNeedNpm(NodeBase):
    def byok(self, *args, **kwargs):
        os.environ["MY_KEY"] = base.KEY
        return self.setup_run("--engine", "byok", "--provider", "openai", "--key-env", "MY_KEY",
                              "--skip-self-test", *args,
                              info=self.info(node_problems=MISSING), **kwargs)

    def test_byok_with_opencode_installed_needs_no_node(self):
        self.assertEqual(self.byok("--non-interactive", "--accept-terms"), 0, self.err)
        self.assertNotIn("Node.js", self.out)

    def test_byok_without_opencode_offers_node_and_carries_on_without_it(self):
        (self.bin / "opencode").unlink()
        self.assertEqual(self.byok("--non-interactive", "--accept-terms"), 0, self.err)
        self.assertIn("Node.js: none in range", self.out)
        self.assertEqual(self.fetched, [])
        self.assertIn("nodejs.org/en/download", self.out)

    def test_codex_installs_through_npm_with_the_managed_node(self):
        (self.bin / "codex").unlink()
        code = self.setup_run("--engine", "codex", "--non-interactive", "--accept-terms",
                              "--yes", "--skip-self-test",
                              info=self.info(node_problems=MISSING))
        self.assertEqual(code, 0, self.err)
        self.assertTrue((self.managed / "bin" / "node").is_file())
        self.assertIn(["npm", "install", "-g", "@openai/codex"], self.calls)
        self.assertEqual(os.environ["PATH"].split(os.pathsep)[0], str(self.managed / "bin"))


class TestNodeInstallUnits(unittest.TestCase):
    def test_archive_names(self):
        for system, machine, want in (("darwin", "arm64", "darwin-arm64"),
                                      ("darwin", "x86_64", "darwin-x64"),
                                      ("linux", "x86_64", "linux-x64"),
                                      ("linux", "aarch64", "linux-arm64")):
            self.assertEqual(nodeinstall.archive_name(system, machine),
                             f"node-v{VERSION}-{want}.tar.gz")

    def test_unsupported_machines_are_refused(self):
        for system, machine in (("win32", "AMD64"), ("linux", "armv7l"), ("freebsd14", "amd64")):
            with self.assertRaises(nodeinstall.NodeInstallError):
                nodeinstall.archive_name(system, machine)

    def test_the_release_is_pinned_to_node_22_on_nodejs_org(self):
        self.assertRegex(nodeinstall.NODE_VERSION, r"^22\.\d+\.\d+$")
        self.assertEqual(nodeinstall.release_url(), f"https://nodejs.org/dist/v{VERSION}")
        self.assertGreaterEqual(tuple(map(int, VERSION.split("."))), nodecheck.NODE_MIN)

    def test_expected_sha256(self):
        sums = f"{'a' * 64}  one.tar.gz\n{'B' * 64} *two.tar.gz\n"
        self.assertEqual(nodeinstall.expected_sha256(sums, "one.tar.gz"), "a" * 64)
        self.assertEqual(nodeinstall.expected_sha256(sums, "two.tar.gz"), "b" * 64)

    def test_download_refuses_plain_http(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(nodeinstall.NodeInstallError):
            nodeinstall.download("http://nodejs.org/dist/x", Path(tmp) / "x")


if __name__ == "__main__":
    unittest.main()
