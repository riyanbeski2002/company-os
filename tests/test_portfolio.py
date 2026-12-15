"""The Command Center data layer (portfolio.py) and `company portfolio --json`:
temp repos with hand-written logs, no network. Covers the four shapes, the
per-repo error rows, the read-only promise, the cache and the 10-repo budget."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

import portfolio  # noqa: E402
from tui import recent  # noqa: E402

CLI = ROOT / "tools" / "company" / "cli.py"
FMT = "%Y-%m-%dT%H:%M:%SZ"
NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)


def stamp(delta_s=0) -> str:
    return (NOW + timedelta(seconds=delta_s)).strftime(FMT)


class Repos(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        portfolio._cache.clear()

    def repo(self, name, events=(), raw=None) -> Path:
        """An onboarded repo whose log holds `events` (seq assigned)."""
        path = self.tmp / name
        (path / ".company" / "events").mkdir(parents=True)
        lines = raw if raw is not None else [
            json.dumps({"seq": i, "project": "p", **ev}, sort_keys=True)
            for i, ev in enumerate(events, 1)]
        (path / ".company" / "events" / "events.jsonl").write_text(
            "".join(line + "\n" for line in lines), encoding="utf-8")
        return path

    def row(self, path) -> dict:
        return portfolio.repo_summary(recent.describe(str(path)), NOW)


def task(tid, ts=0, **data):
    return {"ts": stamp(ts), "event": "TASK_CREATED", "actor": "company-pm", "task": tid,
            "data": {"title": f"title {tid}", **data}}


def started(actor, tid, role="backend-engineer", ts=0):
    return {"ts": stamp(ts), "event": "WORKER_STARTED", "actor": actor, "task": tid,
            "data": {"role": role}}


def exited(actor, tid, cost=None, ts=0, session=None):
    data = {"cost_usd_estimate": cost}
    if session:
        data["session_id"] = session
    return {"ts": stamp(ts), "event": "WORKER_EXITED", "actor": actor, "task": tid, "data": data}


def escalation(esc_id, tid, blocking=True, ts=0):
    return {"ts": stamp(ts), "event": "ESCALATION_RAISED", "actor": "company-pm", "task": tid,
            "data": {"id": esc_id, "kind": "information", "need": "?", "blocking": blocking}}


class RepoRows(Repos):
    def test_a_healthy_repo(self):
        path = self.repo("healthy", [
            task("T-1"), task("T-2"), started("w1", "T-1", ts=10), started("w2", "T-2", ts=20),
            exited("w2", "T-2", cost=0.5, ts=30), escalation("ESC-1", "T-1", ts=40),
            escalation("ESC-2", "T-2", blocking=False, ts=50)])
        row = self.row(path)
        self.assertEqual(row["repo"], str(path))
        self.assertEqual(row["name"], "healthy")
        self.assertTrue(row["onboarded"])
        self.assertIsNone(row["error"])
        self.assertEqual(sum(row["counts_by_state"].values()), 2)
        self.assertEqual((row["blocking_escalations"], row["open_escalations"]), (1, 2))
        self.assertEqual(row["running_workers"], 1)
        self.assertEqual(row["last_activity"], stamp(50))
        self.assertEqual(set(row), {"repo", "name", "onboarded", "counts_by_state",
                                    "blocking_escalations", "open_escalations",
                                    "running_workers", "last_activity",
                                    "settled_spend_today", "error"})

    def test_a_repo_that_was_never_onboarded_gets_an_error_row(self):
        path = self.tmp / "bare"
        path.mkdir()
        (path / ".company").mkdir()
        row = self.row(path)
        self.assertFalse(row["onboarded"])
        self.assertIn("not onboarded", row["error"])
        self.assertEqual(row["counts_by_state"], {})

    def test_a_missing_path_gets_an_error_row(self):
        row = self.row(self.tmp / "gone")
        self.assertFalse(row["onboarded"])
        self.assertIn("missing", row["error"])

    def test_a_corrupt_line_is_that_repos_error_and_nobody_elses(self):
        bad = self.repo("bad", raw=['{"seq":1,"ts":"x","event":"TASK_CREATED"}', "{not json"])
        good = self.repo("good", [task("T-1")])
        rows = portfolio.portfolio([recent.describe(str(bad)), recent.describe(str(good))], NOW)
        self.assertEqual([r["name"] for r in rows], ["bad", "good"])
        self.assertIn("cannot read", rows[0]["error"])
        self.assertIsNone(rows[1]["error"])

    def test_an_unreadable_log_is_an_error_row(self):
        path = self.repo("unreadable", raw=[])
        path.joinpath(".company/events/events.jsonl").write_bytes(b"\xff\xfe\n")
        self.assertIn("cannot read", self.row(path)["error"])


class RunningWorkers(unittest.TestCase):
    def test_started_minus_exited_per_actor(self):
        events = [started("a", "T-1", ts=1), started("b", "T-2", role="code-reviewer", ts=2),
                  exited("a", "T-1", ts=3), started("c", "T-3", ts=4)]
        self.assertEqual(portfolio.running_workers(events), [
            {"actor": "b", "role": "code-reviewer", "task": "T-2", "started_at": stamp(2)},
            {"actor": "c", "role": "backend-engineer", "task": "T-3", "started_at": stamp(4)}])

    def test_a_relaunch_under_the_same_actor_is_one_worker(self):
        events = [started("a", "T-1", ts=1), exited("a", "T-1", ts=2), started("a", "T-1", ts=3)]
        self.assertEqual([w["started_at"] for w in portfolio.running_workers(events)], [stamp(3)])

    def test_scoped_to_a_project(self):
        events = [{**started("a", "T-1"), "project": "p"}, {**started("b", "T-2"), "project": "q"}]
        self.assertEqual([w["actor"] for w in portfolio.running_workers(events, "q")], ["b"])

    def test_last_activity(self):
        self.assertIsNone(portfolio.last_activity([]))
        self.assertEqual(portfolio.last_activity([task("T-1"), task("T-2", ts=9)]), stamp(9))


class Names(unittest.TestCase):
    def test_the_same_actor_always_gets_the_same_name(self):
        self.assertEqual(portfolio.agent_name("backend-engineer-01"),
                         portfolio.agent_name("backend-engineer-01"))
        self.assertIn(portfolio.agent_name("x"), portfolio.NAMES)

    def test_the_name_is_stable_across_processes(self):
        """Not hash(): that is salted per process."""
        code = ("import sys; sys.path.insert(0, %r); import portfolio; "
                "print(portfolio.agent_name('backend-engineer-01'))" % str(ROOT / "tools" / "company"))
        out = {subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}).stdout
               for seed in ("1", "2", "3")}
        self.assertEqual(len(out), 1)
        self.assertEqual(out.pop().strip(), portfolio.agent_name("backend-engineer-01"))

    def test_different_actors_spread_over_the_list(self):
        names = {portfolio.agent_name(f"actor-{i}") for i in range(200)}
        self.assertGreater(len(names), len(portfolio.NAMES) // 2)


class Inbox(Repos):
    def test_blocking_first_then_oldest(self):
        a = self.repo("a", [escalation("ESC-1", "T-1", blocking=False, ts=1),
                            escalation("ESC-2", "T-1", blocking=True, ts=30)])
        b = self.repo("b", [escalation("ESC-3", "T-9", blocking=True, ts=10),
                            escalation("ESC-4", "T-9", blocking=False, ts=2)])
        digests = {str(p): portfolio.digest(p / ".company") for p in (a, b)}
        items = portfolio.inbox(digests)
        self.assertEqual([(i["rank"], i["esc"]["id"], Path(i["repo"]).name) for i in items],
                         [(1, "ESC-3", "b"), (2, "ESC-2", "a"), (3, "ESC-1", "a"), (4, "ESC-4", "b")])
        self.assertEqual(set(items[0]), {"repo", "esc", "rank"})

    def test_a_resolved_escalation_is_gone(self):
        path = self.repo("r", [escalation("ESC-1", "T-1"),
                               {"ts": stamp(5), "event": "ESCALATION_RESOLVED", "actor": "riyan",
                                "data": {"id": "ESC-1"}}])
        self.assertEqual(portfolio.inbox({str(path): portfolio.digest(path / ".company")}), [])


class Spend(Repos):
    def test_sums_todays_exits_by_local_date(self):
        local_now = NOW.astimezone()
        today = local_now.replace(hour=12, minute=0, second=0).astimezone(timezone.utc)
        yesterday = today - timedelta(days=1)
        fmt = lambda d: d.strftime(FMT)  # noqa: E731
        path = self.repo("s", [
            {**exited("a", "T-1", cost=0.25), "ts": fmt(today)},
            {**exited("b", "T-1", cost=0.5), "ts": fmt(today)},
            {**exited("c", "T-1", cost=9.0), "ts": fmt(yesterday)},
            {**exited("d", "T-1", cost=None), "ts": fmt(today)},
            {**started("e", "T-1"), "ts": fmt(today)}])
        self.assertEqual(portfolio.repo_summary(recent.describe(str(path)), today)
                         ["settled_spend_today"], 0.75)
        self.assertEqual(portfolio.repo_summary(recent.describe(str(path)), yesterday)
                         ["settled_spend_today"], 9.0)

    def test_a_doubled_exit_for_one_session_counts_once(self):
        events = [exited("a", "T-1", cost=0.1, session="s1"), exited("a", "T-1", cost=0.4, session="s1")]
        self.assertEqual(list(portfolio.spend_by_day(events).values()), [0.4])


class Cards(Repos):
    def digest(self, events):
        return portfolio.digest(self.repo("c", events) / ".company")

    def test_phase_is_derived(self):
        d = self.digest([
            task("T-1"), task("T-2"), task("T-3"),
            started("impl", "T-1", ts=-90), started("rev", "T-2", role="code-reviewer", ts=-60),
            started("wait", "T-3", ts=-30), escalation("ESC-1", "T-3", ts=-20)])
        cards = {c["task"]: c for c in portfolio.agent_cards("/r", d, NOW)}
        self.assertEqual({t: c["phase"] for t, c in cards.items()},
                         {"T-1": "working", "T-2": "reviewing", "T-3": "waiting"})
        card = cards["T-1"]
        self.assertEqual(set(card), {"name", "role", "repo", "task", "task_title", "phase",
                                     "elapsed_s", "usd", "flag"})
        self.assertEqual((card["repo"], card["task_title"], card["elapsed_s"], card["usd"]),
                         ("/r", "title T-1", 90, None))
        self.assertEqual(card["name"], portfolio.agent_name("impl"))
        self.assertIsNone(card["flag"])

    def test_flags_come_from_stalled_and_early_warning(self):
        old = lambda days: -days * 86400  # noqa: E731
        d = self.digest([
            task("T-1", ts=old(3)), {"ts": stamp(old(3)), "event": "STATUS_CHANGED",
                                     "actor": "company-pm", "task": "T-1",
                                     "data": {"to": "IN_PROGRESS"}},
            started("a", "T-1", ts=old(3)),
            task("T-2", ts=old(1) - 3600), {"ts": stamp(old(1) - 3600), "event": "STATUS_CHANGED",
                                            "actor": "company-pm", "task": "T-2",
                                            "data": {"to": "IN_PROGRESS"}},
            started("b", "T-2", ts=old(1) - 3600)])
        cards = {c["task"]: c["flag"] for c in portfolio.agent_cards("/r", d, NOW)}
        self.assertEqual(cards, {"T-1": "STUCK", "T-2": "EARLY"})

    def test_pipeline_nodes(self):
        d = self.digest([task("T-1", gates=["review"]),
                         task("T-2", depends_on=["T-1"])])
        nodes = {n["id"]: n for n in portfolio.pipeline_nodes(d)}
        self.assertEqual(set(nodes["T-1"]), {"id", "title", "status", "gates", "deps"})
        self.assertEqual(nodes["T-1"]["gates"], {"review": False})
        self.assertEqual(nodes["T-2"]["deps"], ["T-1"])
        self.assertEqual(nodes["T-2"]["title"], "title T-2")


class Registry(unittest.TestCase):
    def test_the_cap_is_thirty_and_keeps_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            recents = recent.Recents(Path(tmp) / "recent.json")
            repos = []
            for i in range(recent.MAX + 5):
                (Path(tmp) / f"r{i}" / ".company" / "events").mkdir(parents=True)
                repos.append(str((Path(tmp) / f"r{i}").resolve()))
                recents.add(repos[-1])
            self.assertEqual(recent.MAX, 30)
            self.assertEqual(recents.read(), list(reversed(repos))[:30])


class Cache(Repos):
    def test_an_unchanged_log_is_not_refolded_and_a_changed_one_is(self):
        path = self.repo("c", [task("T-1")])
        with mock.patch.object(portfolio, "_fold", wraps=portfolio._fold) as fold:
            first = portfolio.digest(path / ".company")
            self.assertIs(portfolio.digest(path / ".company"), first)
            self.assertEqual(fold.call_count, 1)
            log = path / ".company" / "events" / "events.jsonl"
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"seq": 2, "ts": stamp(1), "event": "TASK_CREATED",
                                     "actor": "company-pm", "project": "p", "task": "T-2"}) + "\n")
            self.assertEqual(len(portfolio.digest(path / ".company")["tasks"]), 2)
            self.assertEqual(fold.call_count, 2)


class Cli(Repos):
    def run_portfolio(self, home, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
        env["COMPANY_HOME"] = str(home)
        return subprocess.run([sys.executable, str(CLI), "portfolio", *args], cwd=self.tmp,
                              capture_output=True, text=True, env=env)

    def register(self, home, *repos):
        recents = recent.Recents(Path(home) / "recent.json")
        for r in repos:
            recents.add(r)

    def test_json_lists_every_registry_repo_and_writes_nothing(self):
        home = self.tmp / "home"
        good = self.repo("good", [task("T-1"), started("w", "T-1")])
        corrupt = self.repo("corrupt", raw=["{nope"])
        bare = self.tmp / "bare"
        (bare / ".company").mkdir(parents=True)
        gone = self.tmp / "gone"
        (gone / ".company" / "events").mkdir(parents=True)
        self.register(home, good, corrupt, bare, gone)
        gone.joinpath(".company/events").rmdir()
        gone.joinpath(".company").rmdir()
        gone.rmdir()
        before = self.tree(good, corrupt, bare)

        r = self.run_portfolio(home, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = json.loads(r.stdout)
        self.assertEqual([x["name"] for x in rows], ["gone", "bare", "corrupt", "good"])
        self.assertEqual([bool(x["error"]) for x in rows], [True, True, True, False])
        self.assertEqual(rows[3]["running_workers"], 1)
        self.assertEqual(self.tree(good, corrupt, bare), before)

    def tree(self, *repos):
        return {str(p): (p.stat().st_mtime_ns, p.stat().st_size if p.is_file() else None)
                for repo in repos for p in [repo, *repo.rglob("*")]}

    def test_no_registry_is_an_empty_list(self):
        r = self.run_portfolio(self.tmp / "nohome", "--json")
        self.assertEqual((r.returncode, json.loads(r.stdout)), (0, []))

    def test_the_text_form_has_a_line_per_repo(self):
        home = self.tmp / "home"
        self.register(home, self.repo("one", [task("T-1")]))
        r = self.run_portfolio(home)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("one", r.stdout)
        self.assertIn("settled", r.stdout)


class Speed(Repos):
    def test_ten_repos_of_three_thousand_events_in_under_two_seconds(self):
        entries = []
        for n in range(10):
            events = [task("T-1"), task("T-2")]
            for i in range(1500):
                events += [started(f"w{i % 7}", "T-1", ts=i), exited(f"w{i % 7}", "T-1", cost=0.01, ts=i)]
            entries.append(recent.describe(str(self.repo(f"r{n}", events))))
        t0 = time.perf_counter()
        rows = portfolio.portfolio(entries, NOW)
        cold = time.perf_counter() - t0
        self.assertLess(cold, 2.0)
        self.assertEqual([r["error"] for r in rows], [None] * 10)
        t0 = time.perf_counter()
        portfolio.portfolio(entries, NOW)
        self.assertLess(time.perf_counter() - t0, cold)


if __name__ == "__main__":
    unittest.main()
