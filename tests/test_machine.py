"""The machine layer (machine.py): $COMPANY_HOME's machine.yaml and a 0600
credentials.env whose content is never echoed."""

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import machine  # noqa: E402

SECRET = "hunter2-PLANTED-value"


class MachineCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(os.path.realpath(self.tmp.name)) / "chome"
        patch = mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.home),
                                             "HOME": self.tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def mode(self, path):
        return stat.S_IMODE(path.stat().st_mode)


class TestHomeAndYaml(MachineCase):
    def test_home_is_company_home_else_dot_company_in_home(self):
        self.assertEqual(machine.home(), self.home)
        with mock.patch.dict(os.environ):
            del os.environ["COMPANY_HOME"]
            self.assertEqual(machine.home(), Path(self.tmp.name) / ".company")

    def test_load_is_empty_when_absent(self):
        self.assertEqual(machine.load(), {})

    def test_update_merges_and_leaves_mode_0600(self):
        machine.update(engine="opencode")
        merged = machine.update(freellmapi={"url": "http://127.0.0.1:3001/v1"})
        self.assertEqual(merged, {"engine": "opencode",
                                  "freellmapi": {"url": "http://127.0.0.1:3001/v1"}})
        self.assertEqual(machine.load(), merged)
        self.assertEqual(self.mode(self.home / "machine.yaml"), 0o600)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ["machine.yaml"])

    def test_update_tightens_a_loose_existing_file(self):
        self.home.mkdir()
        (self.home / "machine.yaml").write_text("engine: x\n")
        os.chmod(self.home / "machine.yaml", 0o644)
        machine.update(engine="y")
        self.assertEqual(self.mode(self.home / "machine.yaml"), 0o600)

    def test_a_non_mapping_file_is_an_error(self):
        self.home.mkdir()
        (self.home / "machine.yaml").write_text("- a\n")
        with self.assertRaises(machine.MachineError):
            machine.load()


class TestCredentials(MachineCase):
    def test_parses_lines_comments_and_blanks(self):
        self.home.mkdir()
        path = self.home / "credentials.env"
        path.write_text(f"# note\n\nA_KEY={SECRET}\nB_KEY = two\n")
        os.chmod(path, 0o600)
        self.assertEqual(machine.credentials(), {"A_KEY": SECRET, "B_KEY": "two"})

    def test_absent_is_empty(self):
        self.assertEqual(machine.credentials(), {})

    def test_group_or_other_bits_are_refused_without_echoing_content(self):
        self.home.mkdir()
        path = self.home / "credentials.env"
        path.write_text(f"A_KEY={SECRET}\n")
        for mode in (0o640, 0o604, 0o660, 0o666):
            os.chmod(path, mode)
            with self.subTest(mode=oct(mode)), self.assertRaises(machine.MachineError) as ctx:
                machine.credentials()
            self.assertIn(str(path), str(ctx.exception))
            self.assertNotIn(SECRET, str(ctx.exception))

    def test_set_credential_creates_the_file_0600(self):
        machine.set_credential("OPENROUTER_API_KEY", SECRET)
        path = self.home / "credentials.env"
        self.assertEqual(self.mode(path), 0o600)
        self.assertEqual(machine.credentials(), {"OPENROUTER_API_KEY": SECRET})

    def test_set_credential_replaces_only_its_own_line(self):
        self.home.mkdir()
        path = self.home / "credentials.env"
        path.write_text("# mine\nA_KEY=old\nB_KEY=keep\n")
        os.chmod(path, 0o600)
        machine.set_credential("A_KEY", "new")
        self.assertEqual(path.read_text(), "# mine\nA_KEY=new\nB_KEY=keep\n")
        machine.set_credential("C_KEY", "added")
        self.assertEqual(path.read_text(), "# mine\nA_KEY=new\nB_KEY=keep\nC_KEY=added\n")
        self.assertEqual(self.mode(path), 0o600)

    def test_set_credential_refuses_a_loose_file_and_a_bad_name(self):
        self.home.mkdir()
        path = self.home / "credentials.env"
        path.write_text("A_KEY=old\n")
        os.chmod(path, 0o644)
        with self.assertRaises(machine.MachineError):
            machine.set_credential("A_KEY", "new")
        self.assertEqual(path.read_text(), "A_KEY=old\n")
        os.chmod(path, 0o600)
        for name in ("lower", "1ABC", "A B", "", "A" * 129, "A=B"):
            with self.subTest(name=name), self.assertRaises(machine.MachineError):
                machine.set_credential(name, "v")

    def test_an_undecodable_file_is_an_error_that_echoes_nothing(self):
        self.home.mkdir()
        path = self.home / "credentials.env"
        path.write_bytes(b"A_KEY=SECRETVALUE\xff\n")
        os.chmod(path, 0o600)
        for call in (machine.credentials, lambda: machine.set_credential("A_KEY", "new")):
            with self.assertRaises(machine.MachineError) as ctx:
                call()
            self.assertIn(str(path), str(ctx.exception))
            self.assertNotIn("SECRETVALUE", str(ctx.exception))
        self.assertEqual(path.read_bytes(), b"A_KEY=SECRETVALUE\xff\n")

    def test_a_multiline_value_is_refused(self):
        with self.assertRaises(machine.MachineError):
            machine.set_credential("A_KEY", "x\nB_KEY=injected")


if __name__ == "__main__":
    unittest.main()
