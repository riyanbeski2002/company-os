"""`company run --detach` result file must stay valid JSON (2026-11-10: the
supervisor's stderr — e.g. an escalations.fold() warning — was interleaved
into detached.json, so nothing could json.load it)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "company"))

import cli  # noqa: E402


class TestSpawnDetached(unittest.TestCase):
    def test_stderr_never_lands_in_the_json_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state" / "workers" / "be-1"
            child = ("import json, sys; print('warning: noise', file=sys.stderr); "
                     "print(json.dumps({'ok': True}))")
            proc = cli._spawn_detached([sys.executable, "-c", child], state, "p")
            proc.wait(timeout=30)
            self.assertEqual(json.loads((state / "detached.json").read_text()), {"ok": True})
            self.assertIn("warning: noise", (state / "detached.err").read_text())


class TestDetachReportsTheLaunchOutcome(unittest.TestCase):
    """eden, EDEN-500: --detach said ok:true for gates that refused a second later."""

    def _await(self, child, wait_s=10):
        tmp = Path(tempfile.mkdtemp())
        state = tmp / "state" / "workers" / "qa-500"
        proc = cli._spawn_detached([sys.executable, "-c", child], state, "p")
        try:
            return cli._await_detached(proc, tmp, state, "EDEN-500", "qa-500", wait_s=wait_s)
        finally:
            proc.kill()
            proc.wait()

    def test_refusal_is_reported(self):
        child = ("import sys; print('error: code-reviewer-500 is already working in "
                 "EDEN-500', file=sys.stderr); sys.exit(1)")
        got = self._await(child)
        self.assertEqual(got["state"], "refused")
        self.assertEqual(got["error"], "code-reviewer-500 is already working in EDEN-500")

    def test_claim_counts_as_started(self):
        child = ("import os, pathlib, time; "
                 "c = pathlib.Path(os.environ['CLAIMS']); c.mkdir(parents=True); "
                 "(c / 'EDEN-500.claim').write_text('qa-500'); time.sleep(30)")
        tmp = Path(tempfile.mkdtemp())
        state = tmp / "state" / "workers" / "qa-500"
        import os
        os.environ["CLAIMS"] = str(tmp / "state" / "claims")
        proc = cli._spawn_detached([sys.executable, "-c", child], state, "p")
        try:
            got = cli._await_detached(proc, tmp, state, "EDEN-500", "qa-500", wait_s=10)
        finally:
            proc.kill()
            proc.wait()
        self.assertEqual(got["state"], "started")

    def test_another_actors_claim_is_not_ours(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "state" / "claims").mkdir(parents=True)
        (tmp / "state" / "claims" / "EDEN-500.claim").write_text("code-reviewer-500")
        state = tmp / "state" / "workers" / "qa-500"
        proc = cli._spawn_detached([sys.executable, "-c", "import time; time.sleep(30)"], state, "p")
        try:
            got = cli._await_detached(proc, tmp, state, "EDEN-500", "qa-500", wait_s=1)
        finally:
            proc.kill()
            proc.wait()
        self.assertEqual(got["state"], "pending")


if __name__ == "__main__":
    unittest.main()
