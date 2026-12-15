"""RF-20: `company tick` — discovery depth and skips, one backup per repo,
failure isolation, TICK_RAN, routines reported and never fired, never-started
launches, the D-11 cfo-advisor trigger, and the launchd plist. Temp dirs only:
HOME is patched, backups go to a temp dest, launchctl is never run."""

import contextlib
import datetime as dt
import io
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "company"))

import cli  # noqa: E402
import routines  # noqa: E402
import tick  # noqa: E402
from eventlog import EventLog, make_event  # noqa: E402

# Today at midnight, not a fixed date: routines.define stamps the real time,
# so a fixed NOW stopped "two days later" covering it once the calendar
# passed NOW + 2 days (failed from 25 Nov 2026 on).
NOW = dt.datetime.now(dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
SPEC = {"project": "p", "request": "audit",
        "tasks": [{"id": "T-1", "title": "audit", "tier": 1, "owned_globs": ["docs/**"]}]}


def day(n):
    """ISO timestamp n days before NOW."""
    return (NOW - dt.timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_repo(parent: Path, *rel, git=True) -> Path:
    repo = parent.joinpath(*rel)
    (repo / ".company" / "events").mkdir(parents=True)
    (repo / ".company" / "events" / "events.jsonl").write_text("")
    if git:
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                        "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    return repo


def events_of(repo: Path, name: str):
    return [e for e in EventLog(repo / ".company").read() if e.get("event") == name]


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dev = self.tmp / "dev"
        self.dev.mkdir()
        self.dest = self.tmp / "backups"


class DiscoverTests(Base):
    def test_depth_limit_is_three_levels_below_the_root(self):
        shallow = make_repo(self.dev, "a", "b", "c", git=False)
        make_repo(self.dev, "a", "b", "c", "d", git=False)
        direct = make_repo(self.dev, "top", git=False)
        self.assertEqual(sorted(tick.discover([self.dev])), sorted([shallow, direct]))

    def test_worktree_copies_and_vendored_dirs_are_skipped(self):
        real = make_repo(self.dev, "app", git=False)
        make_repo(real / ".company" / "worktrees", "RF-1", git=False)
        make_repo(self.dev, "node_modules", "pkg", git=False)
        self.assertEqual(tick.discover([self.dev]), [real])

    def test_a_scan_root_inside_a_worktree_finds_nothing(self):
        wt = self.dev / "app" / ".company" / "worktrees" / "RF-1"
        make_repo(wt, "inner", git=False)
        self.assertEqual(tick.discover([wt]), [])

    def test_repos_txt_adds_paths_outside_the_scan(self):
        elsewhere = make_repo(self.tmp, "elsewhere", git=False)
        scanned = make_repo(self.dev, "app", git=False)
        (self.home / ".company").mkdir()
        (self.home / ".company" / "repos.txt").write_text(
            f"# mine\n\n{elsewhere}\n{scanned}\n{self.tmp / 'gone'}\n")
        self.assertEqual(sorted(tick.discover([self.dev])), sorted([scanned, elsewhere]))

    def test_default_root_is_home_dev(self):
        (self.home / "dev").mkdir()
        repo = make_repo(self.home / "dev", "app", git=False)
        self.assertEqual(tick.discover(), [repo.resolve()])


class RunTests(Base):
    def setUp(self):
        super().setUp()
        self.a = make_repo(self.dev, "a")
        self.b = make_repo(self.dev, "b")

    def test_one_backup_and_one_tick_ran_per_repo(self):
        out = tick.run([self.a, self.b], now=NOW, backup_dest=self.dest)
        self.assertEqual(out["failed"], 0)
        self.assertEqual(len(list(self.dest.glob("*/events-*.jsonl"))), 2)
        for repo in (self.a, self.b):
            (ev,) = events_of(repo, "TICK_RAN")
            self.assertEqual(ev["actor"], "company-tick")
            self.assertEqual(ev["data"]["repo"], str(repo))
            self.assertEqual(ev["data"]["backup_written"], 1)

    def test_a_failing_repo_is_reported_and_the_rest_still_run(self):
        broken = make_repo(self.dev, "broken")
        (broken / ".company" / "events" / "events.jsonl").write_text("not json\n")
        out = tick.run([broken, self.b], now=NOW, backup_dest=self.dest)
        self.assertEqual(out["failed"], 1)
        bad, good = out["repos"]
        self.assertFalse(bad["ok"])
        self.assertIn("corrupt", bad["error"])
        self.assertTrue(good["ok"])
        self.assertEqual(len(events_of(self.b, "TICK_RAN")), 1)

    def test_an_event_without_ts_is_skipped_and_the_rest_still_run(self):
        """W-66 (growfin: KeyError 'ts'): one malformed event must not fail the repo."""
        started = {"ts": day(1), "event": "WORKER_STARTED", "actor": "w", "project": "p"}
        bad = [{"event": "WORKER_STARTED", "actor": "w", "project": "p"},
               {"ts": "yesterday", "event": "MERGED", "actor": "pm", "project": "p"},
               {"ts": day(1), "actor": "pm", "project": "p"},
               {"ts": None, "event": "MERGED", "actor": "pm", "project": "p"}]
        with open(self.a / ".company" / "events" / "events.jsonl", "w") as fh:
            for e in (bad[0], started, *bad[1:]):
                fh.write(json.dumps(e) + "\n")
        out = tick.run([self.a, self.b], now=NOW, backup_dest=self.dest)
        self.assertEqual(out["failed"], 0)
        a, b = out["repos"]
        self.assertTrue(a["ok"])
        self.assertEqual(a["skipped_events"], 4)
        self.assertEqual(b["skipped_events"], 0)
        self.assertEqual(len(events_of(self.a, "TICK_RAN")), 1)
        self.assertEqual(len(events_of(self.b, "TICK_RAN")), 1)

    def test_skipped_events_reach_the_verb_output(self):
        with open(self.a / ".company" / "events" / "events.jsonl", "w") as fh:
            fh.write(json.dumps({"event": "MERGED", "actor": "pm", "project": "p"}) + "\n")
        code, out, _ = VerbTests.run_verb(self, "--scan", str(self.dev), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("1 malformed event(s) skipped", out)

    def test_dry_run_writes_nothing(self):
        out = tick.run([self.a], now=NOW, dry_run=True, backup_dest=self.dest)
        self.assertTrue(out["repos"][0]["ok"])
        self.assertFalse(self.dest.exists())
        self.assertEqual(events_of(self.a, "TICK_RAN"), [])

    def test_due_routines_are_reported_and_never_fired(self):
        routines.define(self.a / ".company", actor="t", data={
            "id": "R-001", "cron": "0 3 * * *", "spec": SPEC, "enabled": True})
        later = NOW + dt.timedelta(days=2)
        out = tick.run([self.a], now=later, backup_dest=self.dest)
        due = out["repos"][0]["routines_due"]
        self.assertEqual([d["routine"] for d in due], ["R-001"])
        self.assertEqual(events_of(self.a, "ROUTINE_FIRED"), [])
        self.assertEqual(events_of(self.a, "TASK_CREATED"), [])
        self.assertEqual(events_of(self.a, "TICK_RAN")[0]["data"]["routines_due"], 1)

    def test_never_started_launches_are_reported(self):
        workers = self.a / ".company" / "state" / "workers"
        for actor, age_s, started in (("stale", 3600, False), ("fresh", 60, False),
                                      ("came-up", 3600, True)):
            f = workers / actor / "detached.json"
            f.parent.mkdir(parents=True)
            f.write_text("{}")
            t = NOW.timestamp() - age_s
            os.utime(f, (t, t))
            if started:
                EventLog(self.a / ".company").append({
                    "ts": (NOW - dt.timedelta(seconds=age_s - 5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "event": "WORKER_STARTED", "actor": actor, "project": "p", "task": "T-1"})
        out = tick.run([self.a], now=NOW, backup_dest=self.dest)
        self.assertEqual([n["actor"] for n in out["repos"][0]["never_started"]], ["stale"])


class CfoTests(unittest.TestCase):
    @staticmethod
    def merged_task(task, merged_days_ago, cost):
        return [
            {"seq": 0, "ts": day(merged_days_ago + 1), "event": "TASK_CREATED",
             "actor": "pm", "project": "p", "task": task},
            {"seq": 0, "ts": day(merged_days_ago + 0.5), "event": "WORKER_EXITED",
             "actor": f"w-{task}", "project": "p", "task": task,
             "data": {"session_id": f"s-{task}", "cost_usd_estimate": cost}},
            {"seq": 0, "ts": day(merged_days_ago), "event": "MERGED",
             "actor": "pm", "project": "p", "task": task},
        ]

    def events(self, recent_cost, base_cost=1.0):
        rows = []
        for i, d in enumerate((10, 15, 20)):
            rows += self.merged_task(f"B{i}", d, base_cost)
        rows += self.merged_task("R0", 2, recent_cost)
        for i, e in enumerate(sorted(rows, key=lambda e: e["ts"]), 1):
            e["seq"] = i
        return rows

    def test_due_at_twice_the_prior_median(self):
        self.assertTrue(tick.cfo_advisor_due(self.events(2.0), NOW))

    def test_not_due_below_twice_the_prior_median(self):
        self.assertFalse(tick.cfo_advisor_due(self.events(1.9), NOW))

    def test_not_due_without_a_baseline(self):
        only_recent = [e for e in self.events(9.0) if e.get("task") == "R0"]
        self.assertFalse(tick.cfo_advisor_due(only_recent, NOW))

    def test_the_trigger_reaches_the_report(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"HOME": tmp}):
            repo = make_repo(Path(tmp), "app")
            with open(repo / ".company" / "events" / "events.jsonl", "w") as fh:
                for e in self.events(5.0):
                    fh.write(json.dumps(e) + "\n")
            out = tick.run([repo], now=NOW, backup_dest=Path(tmp) / "bk")
        self.assertTrue(out["repos"][0]["cfo_advisor_due"])


class VerbTests(Base):
    def run_verb(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main(["tick", *argv])
                code = 0
            except SystemExit as e:
                code = e.code or 0
        return code, out.getvalue(), err.getvalue()

    def test_dry_run_json_over_a_scan_dir(self):
        repo = make_repo(self.dev, "app")
        code, out, _ = self.run_verb("--scan", str(self.dev), "--dry-run", "--json")
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual([r["repo"] for r in report["repos"]], [str(repo)])
        self.assertEqual(events_of(repo, "TICK_RAN"), [])

    def test_install_launchd_dry_run_prints_the_plist_and_writes_nothing(self):
        """W-65: --dry-run with --install-launchd must not create the plist, the
        agents dir or the logs dir."""
        agents = self.tmp / "agents"
        code, out, _ = self.run_verb("--install-launchd", "--dry-run", "--interval-s", "3600",
                                     "--launch-agents-dir", str(agents))
        self.assertEqual(code, 0)
        plist = agents / "com.company-os.tick.plist"
        self.assertFalse(agents.exists())
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertIn(f"would write {plist}", out)
        self.assertIn("<key>StartInterval</key>", out)
        self.assertIn("com.company-os.tick", out)

    def test_install_systemd_dry_run_writes_nothing(self):
        units = self.tmp / "units"
        code, out, _ = self.run_verb("--install-systemd", "--dry-run", "--units-dir", str(units))
        self.assertEqual(code, 0)
        self.assertFalse(units.exists())
        self.assertIn("would write", out)

    def test_install_launchd_writes_only_the_plist_in_the_given_dir(self):
        agents = self.tmp / "agents"
        with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen:
            code, out, _ = self.run_verb("--install-launchd", "--interval-s", "3600",
                                         "--launch-agents-dir", str(agents))
        self.assertEqual(code, 0)
        run.assert_not_called()
        popen.assert_not_called()
        plist = agents / "com.company-os.tick.plist"
        self.assertEqual([p.name for p in agents.iterdir()], [plist.name])
        data = plistlib.loads(plist.read_bytes())
        self.assertEqual(data["Label"], "com.company-os.tick")
        self.assertEqual(data["StartInterval"], 3600)
        self.assertEqual(data["ProgramArguments"][1:], ["tick"])
        self.assertTrue(Path(data["ProgramArguments"][0]).is_absolute())
        self.assertTrue(data["ProgramArguments"][0].endswith("bin/company"))
        self.assertTrue(data["StandardOutPath"].startswith(str(self.home / ".company" / "logs")))
        self.assertIn(f"launchctl bootstrap gui/$(id -u) {plist}", out)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".company"])


if __name__ == "__main__":
    unittest.main()
