"""ESC-018: a worker's events go through a launcher-ingested outbox.

`events` used to be in worker.SANDBOX_WRITABLE, so a sandboxed worker could
truncate a later FAILED off events.jsonl and revive an earlier signed pass.
Now EventLog.append spools to $COMPANY_OUTBOX, and only the launcher's
outbox.ingest appends the lines it accepts.
"""

import fcntl
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent / "tools" / "company"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(HERE.parent / "hooks"))
sys.path.insert(0, str(HERE))

from eventlog import EventLog, compact, make_event  # noqa: E402
import outbox  # noqa: E402
import policy  # noqa: E402
import test_launch_regressions as launch_cases  # noqa: E402
import worker  # noqa: E402

SHA = "a" * 40


def ready(task="T-1", actor="be-1"):
    return make_event(event="IMPLEMENTATION_READY", actor=actor, project="p", task=task,
                      evidence={"commit": SHA})


class OutboxCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self.tmp.name)) / ".company"
        (self.root / "events").mkdir(parents=True)
        self.log = EventLog(self.root)
        self.box = self.root / "outbox" / "be-1-abc" / "events.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def spool(self, *events):
        self.box.parent.mkdir(parents=True, exist_ok=True)
        with open(self.box, "a", encoding="utf-8") as fh:
            for ev in events:
                fh.write((ev if isinstance(ev, str) else compact(ev)) + "\n")

    def ingest(self, **kw):
        kw.setdefault("actor", "be-1")
        kw.setdefault("task_ids", ["T-1"])
        with mock.patch.dict(os.environ):
            os.environ.pop("COMPANY_OUTBOX", None)
            return outbox.ingest(self.root, self.box, project="p", **kw)

    def names(self):
        return [e["event"] for e in self.log.read()]

    def rejections(self):
        return [e["data"] for e in self.log.read() if e["event"] == "OUTBOX_REJECTED"]


class TestSpool(OutboxCase):
    def test_append_with_an_outbox_leaves_events_jsonl_untouched(self):
        with mock.patch.dict(os.environ, {"COMPANY_OUTBOX": str(self.box)}):
            ev = EventLog(self.root).append(ready())
        self.assertIsNone(ev["seq"])
        self.assertTrue(ev["spooled"])
        self.assertFalse(self.log.path.exists())
        lines = self.box.read_text().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["event"], "IMPLEMENTATION_READY")

    def test_the_outbox_directory_is_made_and_lines_accumulate(self):
        with mock.patch.dict(os.environ, {"COMPANY_OUTBOX": str(self.box)}):
            EventLog(self.root).append(ready())
            EventLog(self.root).append(ready())
        self.assertEqual(len(self.box.read_text().splitlines()), 2)

    def test_a_spooled_event_is_still_validated(self):
        bad = make_event(event="IMPLEMENTATION_READY", actor="be-1", project="p", task="T-1")
        with mock.patch.dict(os.environ, {"COMPANY_OUTBOX": str(self.box)}):
            with self.assertRaises(ValueError):
                EventLog(self.root).append(bad)
        self.assertFalse(self.box.exists())

    def test_unset_appends_to_events_jsonl_as_before(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("COMPANY_OUTBOX", None)
            ev = EventLog(self.root).append(ready())
        self.assertEqual(ev["seq"], 1)
        self.assertNotIn("spooled", ev)
        self.assertEqual(self.names(), ["IMPLEMENTATION_READY"])


class TestIngest(OutboxCase):
    def test_accepts_the_launched_tasks_implementation_ready(self):
        self.spool(ready())
        self.assertEqual(self.ingest(), {"accepted": 1, "rejected": 0})
        self.assertEqual(self.names(), ["IMPLEMENTATION_READY"])
        self.assertEqual(self.log.read()[0]["seq"], 1)

    def test_the_file_is_renamed_after_ingest(self):
        self.spool(ready())
        self.ingest()
        self.assertFalse(self.box.exists())
        done = list(self.box.parent.glob("events.jsonl.ingested-*"))
        self.assertEqual(len(done), 1)

    def test_a_missing_outbox_is_nothing_to_ingest(self):
        self.assertEqual(self.ingest(), {"accepted": 0, "rejected": 0})

    def test_gate_verdicts_and_launcher_events_are_rejected(self):
        passed = make_event(event="REVIEW_PASSED", actor="be-1", project="p", task="T-1",
                            evidence={"commit": SHA})
        started = make_event(event="WORKER_STARTED", actor="be-1", project="p", task="T-1")
        self.spool(passed, started)
        self.assertEqual(self.ingest(), {"accepted": 0, "rejected": 2})
        self.assertEqual(self.names(), ["OUTBOX_REJECTED", "OUTBOX_REJECTED"])
        first, second = self.rejections()
        self.assertEqual((first["line_no"], second["line_no"]), (1, 2))
        self.assertIn("REVIEW_PASSED", first["reason"])
        self.assertIn("not an event a worker may write", first["reason"])
        self.assertNotIn("event", first)  # never the line itself

    def test_another_tasks_event_is_rejected(self):
        self.spool(ready(task="T-2"))
        self.assertEqual(self.ingest(), {"accepted": 0, "rejected": 1})
        self.assertIn("T-2", self.rejections()[0]["reason"])

    def test_a_forged_actor_is_rejected(self):
        self.spool(ready(actor="pm"))
        self.assertEqual(self.ingest(), {"accepted": 0, "rejected": 1})
        self.assertIn("actor", self.rejections()[0]["reason"])

    def test_a_taskless_event_is_only_allowed_for_project_level_events(self):
        blocked = make_event(event="TASK_BLOCKED", actor="be-1", project="p")
        lesson = make_event(event="LESSON_RECORDED", actor="be-1", project="p",
                            data={"lesson": "x"}, evidence={"note": "seen"})
        self.spool(blocked, lesson)
        self.assertEqual(self.ingest(), {"accepted": 1, "rejected": 1})
        self.assertEqual(self.names(), ["OUTBOX_REJECTED", "LESSON_RECORDED"])

    def test_a_line_that_fails_validation_is_rejected_not_raised(self):
        bad = make_event(event="TEST_RUN", actor="be-1", project="p", task="T-1",
                         evidence={"log": "x"})  # no data.exit_code
        self.spool(bad, ready())
        self.assertEqual(self.ingest(), {"accepted": 1, "rejected": 1})
        self.assertIn("exit_code", self.rejections()[0]["reason"])

    def test_garbage_lines_are_rejected_and_blank_lines_skipped(self):
        self.spool("not json", "", "[1, 2]", ready())
        self.assertEqual(self.ingest(), {"accepted": 1, "rejected": 2})
        self.assertEqual([r["line_no"] for r in self.rejections()], [1, 3])

    def test_a_forged_seq_is_not_kept(self):
        self.spool({**ready(), "seq": 99})
        self.ingest()
        self.assertEqual(self.log.read()[0]["seq"], 1)

    def test_a_worker_cannot_ingest_for_itself(self):
        self.spool(ready())
        with mock.patch.dict(os.environ, {"COMPANY_OUTBOX": str(self.box)}):
            with self.assertRaises(RuntimeError):
                outbox.ingest(self.root, self.box, actor="be-1", task_ids=["T-1"],
                              project="p")


class TestHostileOutbox(OutboxCase):
    """RF-09: the outbox is worker-controlled. A symlink planted at it must
    never get the target's bytes into events.jsonl (signing-key exfiltration
    and PM-signed event forgery), and a noisy one can't flood the log."""

    KEY = "k3y-" + "0123456789abcdef" * 4

    def setUp(self):
        super().setUp()
        self.secrets = self.root / "secrets"
        self.secrets.mkdir()
        self.key = self.secrets / "gate.key"
        self.key.write_text(self.KEY + "\n")
        self.box.parent.mkdir(parents=True)

    def log_text(self):
        return self.log.path.read_text() if self.log.path.exists() else ""

    def assertRefused(self, fragment):
        self.assertEqual(self.ingest(), {"accepted": 0, "rejected": 1})
        (data,) = self.rejections()
        self.assertIn(fragment, data["reason"])
        self.assertEqual(self.names(), ["OUTBOX_REJECTED"])
        self.assertNotIn(self.KEY, self.log_text())
        return data

    def test_a_symlink_outbox_never_puts_the_targets_bytes_in_the_log(self):
        self.box.symlink_to(self.key)
        self.assertRefused("symlink")
        self.assertNotIn("k3y-", self.log_text())

    def test_a_symlink_to_a_valid_event_file_is_not_ingested(self):
        target = self.secrets / "forged.jsonl"
        target.write_text(compact(ready()) + "\n")
        self.box.symlink_to(target)
        self.assertRefused("symlink")

    def test_a_dangling_symlink_is_refused(self):
        self.box.symlink_to(self.root / "nowhere")
        self.assertRefused("symlink")

    def test_a_symlinked_outbox_directory_is_refused(self):
        real = self.root / "elsewhere"
        real.mkdir()
        (real / "events.jsonl").write_text(compact(ready()) + "\n")
        self.box.parent.rmdir()
        self.box.parent.symlink_to(real)
        self.assertRefused("symlink")

    def test_a_symlinked_ancestor_is_refused(self):
        real = self.root / "real-outbox"
        (self.root / "outbox" / "be-1-abc").rmdir()
        (self.root / "outbox").rmdir()
        real.mkdir()
        (real / "be-1-abc").mkdir()
        (real / "be-1-abc" / "events.jsonl").write_text(compact(ready()) + "\n")
        (self.root / "outbox").symlink_to(real)
        self.assertRefused("symlink")

    def test_a_fifo_is_refused_without_blocking(self):
        os.mkfifo(self.box)
        self.assertRefused("not a regular file")

    def test_a_directory_is_refused(self):
        self.box.mkdir()
        self.assertRefused("not a regular file")

    def test_a_hard_link_to_another_file_is_refused(self):
        os.link(self.key, self.box)
        self.assertRefused("hard link")

    def test_a_file_owned_by_someone_else_is_refused(self):
        self.spool(ready())
        with mock.patch.object(outbox.os, "geteuid", return_value=os.geteuid() + 1):
            self.assertRefused("not owned")

    def test_an_oversize_outbox_is_refused(self):
        self.spool(ready())
        with mock.patch.object(outbox, "MAX_OUTBOX_BYTES", 10):
            self.assertRefused("larger than")

    def test_an_outbox_that_grew_past_the_cap_while_read_is_refused(self):
        self.spool(ready())
        size = self.box.stat().st_size
        real_fstat = os.fstat

        def small(fd):  # fstat reported a size under the cap, then it grew
            return os.stat_result(
                tuple(real_fstat(fd))[:6] + (1,) + tuple(real_fstat(fd))[7:])

        with mock.patch.object(outbox, "MAX_OUTBOX_BYTES", size - 1), \
                mock.patch.object(outbox.os, "fstat", side_effect=small):
            self.assertRefused("larger than")

    def test_a_dir_swapped_for_a_symlink_while_waiting_for_the_lock_is_not_followed(self):
        """The reviewer's PoC: a worker child holds LOCK_SH, so ingest waits for
        LOCK_EX; meanwhile it swaps the outbox dir for a symlink to events/. The
        final rename must not resolve that path and move events.jsonl away."""
        self.spool(ready())
        moved = self.box.parent.with_name("be-1-abc.moved")
        real_lock = outbox._flock_with_timeout

        def swap_then_lock(fh, timeout):
            self.box.parent.rename(moved)
            self.box.parent.symlink_to(self.log.path.parent, target_is_directory=True)
            real_lock(fh, timeout)

        with mock.patch.object(outbox, "_flock_with_timeout", swap_then_lock):
            self.assertEqual(self.ingest(), {"accepted": 1, "rejected": 0})
        self.assertEqual(self.names(), ["IMPLEMENTATION_READY"])
        self.assertEqual(sorted(p.name for p in self.log.path.parent.iterdir()),
                         [".lock", "events.jsonl"])  # no events.jsonl.ingested-*
        self.assertEqual(len(list(moved.glob("events.jsonl.ingested-*"))), 1)
        self.assertFalse((moved / "events.jsonl").exists())

    def test_a_writer_still_holding_the_lock_is_refused_not_waited_on_forever(self):
        self.spool(ready())
        with open(self.box, "a") as holder:
            fcntl.flock(holder, fcntl.LOCK_SH)
            with mock.patch.object(outbox, "LOCK_TIMEOUT", 0.2):
                self.assertEqual(self.ingest(), {"accepted": 0, "rejected": 1})
        (data,) = self.rejections()
        self.assertEqual(data["reason"], "outbox still locked")
        self.assertEqual(self.names(), ["OUTBOX_REJECTED"])
        self.assertTrue(self.box.exists())  # kept, not renamed, never read

    def test_a_refused_outbox_outside_the_company_root_is_refused(self):
        other = Path(os.path.realpath(self.tmp.name)) / "elsewhere.jsonl"
        other.write_text(compact(ready()) + "\n")
        self.box = other
        self.assertRefused("outside")

    def test_a_rejected_line_is_never_quoted(self):
        secret = "s3cret-" + "f" * 40
        self.spool(secret, json.dumps({"event": "REVIEW_PASSED", "note": secret}))
        self.assertEqual(self.ingest(), {"accepted": 0, "rejected": 2})
        for data, raw in zip(self.rejections(), [secret, json.dumps(
                {"event": "REVIEW_PASSED", "note": secret})]):
            self.assertEqual(set(data), {"reason", "line_no", "bytes", "sha256"})
            self.assertEqual(data["bytes"], len(raw))
            self.assertEqual(data["sha256"], hashlib.sha256(raw.encode()).hexdigest())
        self.assertNotIn(secret, self.log_text())

    def test_past_the_cap_bad_lines_yield_one_summary(self):
        bad = 7
        self.spool(*["not json %d" % i for i in range(bad)], ready())
        with mock.patch.object(outbox, "MAX_REJECTIONS", 3):
            self.assertEqual(self.ingest(), {"accepted": 1, "rejected": bad})
        rej = self.rejections()
        self.assertEqual(len(rej), 4)
        self.assertEqual([r["line_no"] for r in rej[:3]], [1, 2, 3])
        self.assertEqual(rej[3]["suppressed"], bad - 3)
        self.assertEqual(self.names().count("IMPLEMENTATION_READY"), 1)

    def test_at_the_cap_there_is_no_summary(self):
        self.spool("a", "b", "c")
        with mock.patch.object(outbox, "MAX_REJECTIONS", 3):
            self.ingest()
        self.assertEqual(len(self.rejections()), 3)
        self.assertTrue(all("line_no" in r for r in self.rejections()))


class TestEscalationRenumber(OutboxCase):
    def esc(self, esc_id):
        return make_event(event="ESCALATION_RAISED", actor="be-1", project="p",
                          data={"id": esc_id, "kind": "information", "need": "n"})

    def test_a_taken_id_gets_the_next_free_one(self):
        self.log.append(self.esc("ESC-001"))
        self.log.append(self.esc("ESC-002"))
        self.spool(self.esc("ESC-002"))
        self.assertEqual(self.ingest(), {"accepted": 1, "rejected": 0})
        data = self.log.read()[-1]["data"]
        self.assertEqual(data["id"], "ESC-003")
        self.assertEqual(data["spooled_id"], "ESC-002")

    def test_a_free_id_is_kept(self):
        self.log.append(self.esc("ESC-001"))
        self.spool(self.esc("ESC-002"))
        self.ingest()
        data = self.log.read()[-1]["data"]
        self.assertEqual(data["id"], "ESC-002")
        self.assertNotIn("spooled_id", data)

    def test_two_spooled_escalations_with_one_id_do_not_collide(self):
        self.spool(self.esc("ESC-001"), self.esc("ESC-001"))
        self.ingest()
        ids = [e["data"]["id"] for e in self.log.read()]
        self.assertEqual(ids, ["ESC-001", "ESC-002"])


class TestSandboxPolicy(OutboxCase):
    def test_allow_write_has_the_outbox_and_not_the_event_log(self):
        wt = self.root.parent / "wt"
        wt.mkdir()
        box = self.root / "outbox" / "be-1-abc"
        allow = worker.sandbox_settings(self.root, wt, "backend-engineer", box)[
            "sandbox"]["filesystem"]["allowWrite"]
        self.assertIn(str(box), allow)
        self.assertFalse([p for p in allow if p.rstrip("/").endswith("/events")], allow)
        self.assertNotIn("events", worker.SANDBOX_WRITABLE)

    def test_the_ownership_guard_denies_a_write_to_the_event_log(self):
        wt = self.root.parent / "wt"
        wt.mkdir()
        (self.root / "tasks").mkdir()
        (self.root / "tasks" / "T-1.json").write_text(json.dumps({
            "id": "T-1", "project": "p", "owner": "be-1", "owned_globs": ["**"]}))
        env = {"COMPANY_TASK": "T-1", "COMPANY_ROOT": str(self.root),
               "COMPANY_REPO": str(wt), "COMPANY_ACTOR": "be-1"}
        with mock.patch.dict(os.environ, env):
            denial = policy.check_write(str(self.root / "events" / "events.jsonl"))
        self.assertIn("outside the repository", denial)


class TestLaunchIngests(launch_cases.FakeHarnessCase):
    """Through a real worker.launch(): the stand-in worker's own child
    appends with the launch's env, exactly as `company event` would."""

    def _spooling_harness(self, *, hang=False):
        child = (
            "import os, sys\n"
            f"sys.path.insert(0, {str(TOOLS)!r})\n"
            "from eventlog import EventLog, make_event\n"
            f"log = EventLog({str(self.root)!r})\n"
            "actor = os.environ['COMPANY_ACTOR']\n"
            f"log.append(make_event(event='IMPLEMENTATION_READY', actor=actor, project='p',\n"
            f"    task='T-1', evidence={{'commit': {self.sha!r}}}))\n"
            "log.append(make_event(event='REVIEW_PASSED', actor=actor, project='p',\n"
            f"    task='T-1', evidence={{'commit': {self.sha!r}}}))\n"
            + ("import time; time.sleep(4)\n" if hang else ""))
        self._harness(child=child)

    def _launch(self, **kw):
        return worker.launch(self.repo, self.root, self._task(), "packet",
                             "backend-engineer", "be-1", **kw)

    def test_worker_events_land_before_worker_exited(self):
        self._spooling_harness()
        self._launch(timeout=30)
        names = [e["event"] for e in self.log.read()]
        self.assertIn("IMPLEMENTATION_READY", names)
        self.assertLess(names.index("IMPLEMENTATION_READY"), names.index("WORKER_EXITED"))

    def test_a_forged_verdict_is_rejected_through_launch(self):
        self._spooling_harness()
        self._launch(timeout=30)
        self.assertEqual(self._events("REVIEW_PASSED"), [])
        rejected = self._events("OUTBOX_REJECTED")
        self.assertEqual(len(rejected), 1)
        self.assertIn("REVIEW_PASSED", rejected[0]["data"]["reason"])

    def test_the_outbox_is_ingested_even_when_the_worker_is_killed(self):
        self._spooling_harness(hang=True)
        result = self._launch(timeout=2)
        self.assertEqual(len(self._events("IMPLEMENTATION_READY")), 1)
        self.assertEqual(len(self._events("WORKER_EXITED")), 1)
        self.assertTrue(result["timed_out"] or result["exit_code"] is not None)

    def test_a_child_left_holding_the_outbox_lock_is_killed_before_ingest(self):
        pidfile = Path(self.tmp.name) / "sleeper.pid"
        hold = (
            "import fcntl, os, time\n"
            "f = open(os.environ['COMPANY_OUTBOX'], 'a')\n"
            "fcntl.flock(f, fcntl.LOCK_SH)\n"
            f"open({str(pidfile)!r}, 'w').write(str(os.getpid()))\n"
            "time.sleep(60)\n")
        self._harness(child=(
            "import os, subprocess, sys, time\n"
            f"sys.path.insert(0, {str(TOOLS)!r})\n"
            "from eventlog import EventLog, make_event\n"
            f"EventLog({str(self.root)!r}).append(make_event(event='IMPLEMENTATION_READY',\n"
            f"    actor=os.environ['COMPANY_ACTOR'], project='p', task='T-1',\n"
            f"    evidence={{'commit': {self.sha!r}}}))\n"
            f"subprocess.Popen([sys.executable, '-c', {hold!r}])\n"
            f"while not os.path.exists({str(pidfile)!r}) or not open({str(pidfile)!r}).read():\n"
            "    time.sleep(0.05)\n"))
        with mock.patch.object(outbox, "LOCK_TIMEOUT", 3):
            self._launch(timeout=30)
        self.assertEqual(len(self._events("IMPLEMENTATION_READY")), 1)
        self.assertEqual(self._events("OUTBOX_REJECTED"), [])
        self.assertEqual(len(self._events("WORKER_EXITED")), 1)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pidfile.read_text()), 0)

    def test_each_launch_gets_a_fresh_outbox_dir(self):
        self._spooling_harness()
        self._launch(timeout=30)
        self._launch(timeout=30)
        boxes = list((self.root / "outbox").iterdir())
        self.assertEqual(len(boxes), 2)
        for box in boxes:
            self.assertTrue(box.name.startswith("be-1-"))
            self.assertEqual(len(list(box.glob("events.jsonl.ingested-*"))), 1)


if __name__ == "__main__":
    unittest.main()
