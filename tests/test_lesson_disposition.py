"""RF-16: every lesson carries a disposition — `enforced:<sha>` or `prose-debt`.

A lesson that only ever lives in prose is a repeat waiting to happen, so
recording one names where its fix lives, a repeat of an unenforced one points
at a code task, and a lesson whose fix landed in code retires.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import lessons  # noqa: E402
import staffing  # noqa: E402
from eventlog import EventLog, make_event  # noqa: E402

CLI = HERE.parent / "tools" / "company" / "cli.py"
PATTERN = "deploy script swallowed the exit code"
FIX = "propagate the deploy exit code"


class _Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@t.co"],
                    ["git", "config", "user.name", "t"]):
            subprocess.run(cmd, cwd=self.repo, check=True, capture_output=True)
        (self.repo / "a.txt").write_text("x")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=self.repo,
                       check=True, capture_output=True)
        self.sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, check=True,
                                  capture_output=True, text=True).stdout.strip()
        self.root = self.repo / ".company"
        (self.root / "events").mkdir(parents=True)

    def record(self, disposition, pattern=PATTERN, fix=FIX, project="p"):
        return lessons.record(self.root, project=project, pattern=pattern,
                              evidence="e", fix=fix, disposition=disposition)

    def events(self):
        return EventLog(self.root).read()


class TestDisposition(_Repo):
    def test_prose_debt_is_stored(self):
        self.record("prose-debt")
        self.assertEqual(self.events()[0]["data"]["disposition"], "prose-debt")
        self.assertEqual(lessons.fold(self.events())[0]["disposition"], "prose-debt")

    def test_enforced_is_stored_as_the_full_sha(self):
        self.record(f"enforced:{self.sha[:8]}")
        self.assertEqual(self.events()[0]["data"]["disposition"], f"enforced:{self.sha}")

    def test_a_bad_sha_is_refused(self):
        for bad in ("enforced:deadbeef", "enforced:nothex!", "enforced:abc", "enforced:",
                    "enforced", "fixed", ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.record(bad)
        self.assertEqual(self.events(), [])

    def test_historical_lessons_fold_as_unknown(self):
        EventLog(self.root).append(make_event(
            event="LESSON_RECORDED", actor="company-pm", project="p",
            data={"pattern": PATTERN, "fix": FIX}, evidence={"log": "e"}))
        self.assertEqual(lessons.fold(self.events())[0]["disposition"], "unknown")


class TestRepeat(_Repo):
    def test_first_prose_debt_is_not_a_repeat(self):
        self.assertNotIn("repeat_of", self.record("prose-debt"))

    def test_overlapping_prose_debt_points_at_a_code_task(self):
        self.record("prose-debt")
        out = self.record("prose-debt", pattern="the deploy script swallowed exit codes again")
        self.assertEqual(out["repeat_of"], ["LESSON-1"])
        self.assertEqual(out["next_step"], lessons.REPEAT_NEXT_STEP)
        self.assertNotIn("repeat_of", self.events()[-1]["data"])

    def test_it_never_raises_an_escalation(self):
        self.record("prose-debt")
        self.record("prose-debt")
        self.assertEqual({e["event"] for e in self.events()}, {"LESSON_RECORDED"})

    def test_unrelated_prose_debt_is_not_a_repeat(self):
        self.record("prose-debt")
        self.assertNotIn("repeat_of", self.record(
            "prose-debt", pattern="reviewer approved without reading", fix="read the diff"))

    def test_other_projects_and_enforced_lessons_are_not_repeats(self):
        self.record("prose-debt", project="other")
        self.record(f"enforced:{self.sha}")
        self.assertNotIn("repeat_of", self.record("prose-debt"))

    def test_a_retired_prose_debt_lesson_is_not_a_repeat(self):
        self.record("prose-debt")
        lessons.retire(self.root, "LESSON-1", enforced=self.sha, reason="gate added")
        self.assertNotIn("repeat_of", self.record("prose-debt"))


class TestRetire(_Repo):
    def setUp(self):
        super().setUp()
        self.record("prose-debt")

    def retire(self, **kw):
        return lessons.retire(self.root, "LESSON-1", **{
            "enforced": self.sha, "reason": "enforced in code", **kw})

    def test_retire_appends_an_event_under_the_lessons_project(self):
        self.retire()
        ev = self.events()[-1]
        self.assertEqual(ev["event"], "LESSON_RETIRED")
        self.assertEqual(ev["project"], "p")
        self.assertEqual(ev["data"], {"lesson": "LESSON-1", "enforced": self.sha,
                                      "reason": "enforced in code"})

    def test_retired_leaves_fold_unless_included(self):
        self.retire()
        self.assertEqual(lessons.fold(self.events()), [])
        shown = lessons.fold(self.events(), include_retired=True)
        self.assertEqual([l["id"] for l in shown], ["LESSON-1"])
        self.assertEqual(shown[0]["retired"]["enforced"], self.sha)

    def test_retired_leaves_plan_matching(self):
        task = [{"id": "T-1", "title": "fix deploy script exit code handling"}]
        self.assertTrue(staffing.find_matching_lessons(task, lessons.fold(self.events())))
        self.retire()
        self.assertEqual(staffing.find_matching_lessons(task, lessons.fold(self.events())), [])

    def test_bad_inputs_are_refused(self):
        for kw in ({"enforced": "deadbeef"}, {"enforced": "zzz"}, {"reason": " "}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.retire(**kw)
        with self.assertRaises(ValueError):
            lessons.retire(self.root, "LESSON-99", enforced=self.sha, reason="r")
        self.assertEqual(len(self.events()), 1)

    def test_cannot_retire_twice(self):
        self.retire()
        with self.assertRaises(ValueError):
            self.retire()


class TestCLI(_Repo):
    def run_cli(self, *args):
        env = {k: v for k, v in os.environ.items() if k != "COMPANY_ACTOR"}
        return subprocess.run([sys.executable, str(CLI), "--root", str(self.root), *args],
                              cwd=self.repo, capture_output=True, text=True, env=env)

    def lesson(self, *extra, pattern=PATTERN):
        return self.run_cli("lesson", "--pattern", pattern, "--evidence", "e",
                            "--fix", FIX, "--project", "p", *extra)

    def test_disposition_is_required(self):
        r = self.lesson()
        self.assertEqual(r.returncode, 1)
        self.assertIn("--disposition", r.stderr)

    def test_bad_sha_is_refused_and_good_forms_recorded(self):
        self.assertEqual(self.lesson("--disposition", "enforced:deadbeef").returncode, 2)
        self.assertEqual(self.lesson("--disposition", f"enforced:{self.sha[:7]}").returncode, 0)
        self.assertEqual(self.lesson("--disposition", "prose-debt").returncode, 0)

    def test_repeat_then_retire_then_list(self):
        self.assertEqual(self.lesson("--disposition", "prose-debt").returncode, 0)
        repeat = json.loads(self.lesson("--disposition", "prose-debt").stdout)
        self.assertEqual(repeat["repeat_of"], ["LESSON-1"])
        self.assertEqual(repeat["next_step"], lessons.REPEAT_NEXT_STEP)

        r = self.run_cli("lesson", "--retire", "LESSON-1", "--enforced", self.sha,
                         "--reason", "exit code gate")
        self.assertEqual(r.returncode, 0, r.stderr)
        listed = json.loads(self.run_cli("lesson", "--project", "p").stdout)
        self.assertEqual([l["id"] for l in listed["lessons"]], ["LESSON-2"])
        self.assertEqual(listed["by_disposition"], {"prose-debt": 1})
        everything = json.loads(self.run_cli("lesson", "--project", "p",
                                             "--include-retired").stdout)
        self.assertEqual(len(everything["lessons"]), 2)
        self.assertEqual(everything["by_disposition"], {"prose-debt": 2})

    def test_retire_needs_enforced_and_reason(self):
        self.lesson("--disposition", "prose-debt")
        self.assertEqual(self.run_cli("lesson", "--retire", "LESSON-1").returncode, 1)
        r = self.run_cli("lesson", "--retire", "LESSON-1", "--enforced", "deadbeef",
                         "--reason", "x")
        self.assertEqual(r.returncode, 2)

    def test_readonly_roles_cannot_retire(self):
        self.lesson("--disposition", "prose-debt")
        r = self.run_cli("lesson", "--retire", "LESSON-1", "--enforced", self.sha,
                         "--reason", "x", "--actor", "cto-advisor")
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
