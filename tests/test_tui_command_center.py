"""TD-02: the Command Center (tui/screens/command_center.py): its pure parts, the
backend's per-repo actions, and the screen in the real app through textual's
Pilot over a fake backend (canned per-repo reads; nothing here starts the CLI).

The textual tests are skipped only where textual is not importable. To really
run them: <machine home>/tui-venv/bin/python -m unittest -v tests/test_tui_command_center.py
The one test that reads a real event log needs portfolio.py (TD-01).
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))
sys.path.insert(0, str(ROOT / "tests"))  # test_tui_app's fake backend

from tui import backend, recent  # noqa: E402

HAS_TEXTUAL = importlib.util.find_spec("textual") is not None
HAS_PORTFOLIO = importlib.util.find_spec("portfolio") is not None
if HAS_TEXTUAL:
    from textual.widgets import ContentSwitcher, DataTable, Static

    from tui import app as tui_app
    from tui.screens import command_center as cc
    from tui.screens import escalations, status
    from tui.screens.setup import NoticeScreen

SKIP = "textual is not importable: run under <machine home>/tui-venv"
WIDE = (150, 30)
NOW_TS = "2026-12-15T12:00:00Z"


def ago(seconds: int) -> str:
    """A timestamp `seconds` before now, as the event log writes them."""
    then = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    return then.strftime("%Y-%m-%dT%H:%M:%SZ")


class Scratch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def repo(self, name, onboarded=True) -> Path:
        path = self.tmp / name
        (path / ".company" / "events" if onboarded else path).mkdir(parents=True)
        return path


def esc(ident, **more):
    return {"id": ident, "kind": "decision", "need": f"Need of {ident}", "task": "T-1",
            "status": "open", "blocking": False, "raised_at": "2026-12-01T00:00:00Z",
            "raised_by": "company-pm", **more}


def summary(entry, **more):
    return {"repo": entry["path"], "name": entry["name"], "onboarded": True,
            "counts_by_state": {"IN_PROGRESS": 1, "REVIEW": 2, "DONE": 5, "BLOCKED": 1},
            "blocking_escalations": 0, "open_escalations": 0, "running_workers": 0,
            "last_activity": None, "settled_spend_today": 0.0, "error": None, **more}


def agent(name, role="implementer", task="T-1", **more):
    """An AgentCard as portfolio.agent_cards builds it (repo is set by the fake)."""
    return {"name": name, "role": role, "repo": "", "task": task, "task_title": f"Title of {task}",
            "phase": "working", "elapsed_s": 300, "usd": None, "flag": None, **more}


def node(ident, status="READY", deps=(), gates=None, title=None):
    """A PipelineNode: gates is {gate: satisfied}."""
    return {"id": ident, "title": title or f"Title of {ident}", "status": status,
            "gates": gates if gates is not None else {}, "deps": list(deps)}


# --- the pure parts --------------------------------------------------------------

@unittest.skipIf(not HAS_TEXTUAL, SKIP)
class Pure(unittest.TestCase):
    def test_task_counts_fold_the_states_into_five_groups(self):
        counts = {"IN_PROGRESS": 2, "RETRYING": 1, "REVIEW": 1, "QA": 1, "READY": 3,
                  "PLANNED": 1, "DONE": 4, "MERGED": 2, "BLOCKED": 1, "FAILED": 1,
                  "DRAFT": 7}
        self.assertEqual(cc.task_counts(counts), "R2 IP3 Rdy4 Done6 Blk2")
        self.assertEqual(cc.task_counts({}), "R0 IP0 Rdy0 Done0 Blk0")

    def test_inbox_ranks_blocking_first_then_oldest(self):
        records = [
            {"path": "/b", "name": "b", "escalations": [
                esc("ESC-2", raised_at="2026-12-03T00:00:00Z", blocking=True),
                esc("ESC-5", raised_at="2026-12-01T00:00:00Z")]},
            {"path": "/a", "name": "a", "escalations": [
                esc("ESC-1", raised_at="2026-12-04T00:00:00Z", blocking=True),
                esc("ESC-9", raised_at="2026-12-02T00:00:00Z"),
                esc("ESC-3", raised_at="2026-12-02T00:00:00Z")]}]
        ranked = cc.rank_inbox(records)
        self.assertEqual([(i["repo"], i["esc"]["id"], i["rank"]) for i in ranked],
                         [("/b", "ESC-2", 1), ("/a", "ESC-1", 2),   # blocking, oldest first
                          ("/b", "ESC-5", 3),                       # then the rest, oldest
                          ("/a", "ESC-3", 4), ("/a", "ESC-9", 5)])  # a tie: repo, then id
        self.assertEqual(ranked[0]["name"], "b")

    @unittest.skipIf(not HAS_PORTFOLIO, "portfolio.py (TD-01) is not in this tree")
    def test_the_ranking_is_the_data_layers(self):
        import portfolio

        digests = {"/b": {"escalations": [esc("ESC-2", blocking=True, raised_at="2026-12-03T00:00:00Z"),
                                          esc("ESC-5")]},
                   "/a": {"escalations": [esc("ESC-1", blocking=True), esc("ESC-3"),
                                          esc("ESC-9", raised_at="2026-11-01T00:00:00Z")]}}
        mine = cc.rank_inbox([{"path": p, "name": p, "escalations": d["escalations"]}
                              for p, d in digests.items()])
        theirs = portfolio.inbox(digests)
        self.assertEqual([(i["repo"], i["esc"]["id"], i["rank"]) for i in mine],
                         [(i["repo"], i["esc"]["id"], i["rank"]) for i in theirs])

    def test_labels_add_the_parent_folder_only_for_a_shared_name(self):
        self.assertEqual(cc.labels([("/w/finos/app", "app"), ("/w/ht/app", "app"),
                                    ("/w/ht/api", "api")]),
                         {"/w/finos/app": "finos/app", "/w/ht/app": "ht/app", "/w/ht/api": "api"})


    def test_elapsed_reads_as_seconds_minutes_then_hours(self):
        self.assertEqual([cc.elapsed(x) for x in (0, 45, 60, 725, 3600, 3900, 90000)],
                         ["0s", "45s", "1m", "12m", "1h00m", "1h05m", "25h00m"])
        self.assertEqual([cc.elapsed(x) for x in (None, "x", True)], ["?", "?", "?"])

    def test_stuck_agents_sort_first_then_early_then_longest_running(self):
        cards = [agent("a", elapsed_s=10), agent("b", flag="EARLY", elapsed_s=5),
                 agent("c", elapsed_s=900), agent("d", flag="STUCK", elapsed_s=1),
                 agent("e", flag="STUCK", elapsed_s=50)]
        self.assertEqual([c["name"] for c in cc.sort_agents(cards)], ["e", "d", "b", "c", "a"])

    def test_node_gates_use_the_status_screens_marks(self):
        self.assertEqual(cc.node_gates(node("T-1", gates={"review": True, "qa": False,
                                                          "security": False})), "R✓ Q○ S○")
        self.assertEqual(cc.node_gates(node("T-1")), "-")

    def shape(self, nodes, show_done=True):
        rows, hidden = cc.pipeline_tree(nodes, show_done)
        return [(r["id"], r["depth"], r["missing"], r["cycle"]) for r in rows], hidden

    def test_the_tree_puts_each_task_under_what_it_waits_on_in_natural_order(self):
        rows, hidden = self.shape([node("T-10", deps=["T-2"]), node("T-2", deps=["T-1"]),
                                   node("T-1"), node("T-3", deps=["T-1"]), node("T-9")])
        self.assertEqual(rows, [("T-1", 0, False, False), ("T-2", 1, False, False),
                                ("T-10", 2, False, False), ("T-3", 1, False, False),
                                ("T-9", 0, False, False)])
        self.assertEqual(hidden, 0)

    def test_a_task_with_two_dependencies_is_drawn_once(self):
        rows, _ = self.shape([node("T-1"), node("T-2"), node("T-3", deps=["T-1", "T-2"])])
        self.assertEqual([r[0] for r in rows], ["T-1", "T-3", "T-2"])

    def test_a_missing_dependency_is_a_marked_root_with_its_dependents_under_it(self):
        rows, _ = self.shape([node("T-1", deps=["T-99"]), node("T-2", deps=["T-1"])])
        self.assertEqual(rows, [("T-99", 0, True, False), ("T-1", 1, False, False),
                                ("T-2", 2, False, False)])

    def test_cycles_are_marked_every_task_appears_once_and_nothing_raises(self):
        rows, _ = self.shape([node("T-1", deps=["T-2"]), node("T-2", deps=["T-1"]),
                              node("T-3", deps=["T-2"]), node("T-4", deps=["T-4"]),
                              node("T-5")])
        self.assertEqual(sorted(r[0] for r in rows), ["T-1", "T-2", "T-3", "T-4", "T-5"])
        self.assertEqual({r[0] for r in rows if r[3]}, {"T-1", "T-2", "T-4"})  # T-3 only hangs off it

    def test_a_cycle_that_also_has_a_root_dependency_is_still_marked(self):
        rows, _ = self.shape([node("T-0"), node("T-1", deps=["T-0", "T-2"]),
                              node("T-2", deps=["T-1"])])
        self.assertEqual(rows, [("T-0", 0, False, False), ("T-1", 1, False, True),
                                ("T-2", 2, False, True)])

    def test_bad_nodes_never_crash_the_tree(self):
        rows, _ = cc.pipeline_tree([{"id": "T-1"}, {"id": None}, {"id": 7, "deps": [None, 1]},
                                    {"id": "T-2", "deps": ["T-1"], "status": None}], True)
        self.assertEqual({r["id"] for r in rows}, {"T-1", "T-2", "7", "1"})

    def test_done_subtrees_collapse_but_a_done_task_with_open_work_under_it_stays(self):
        nodes = [node("T-1", "DONE"), node("T-2", "MERGED", deps=["T-1"]),
                 node("T-3", "DONE"), node("T-4", "IN_PROGRESS", deps=["T-3"]),
                 node("T-5", "READY")]
        rows, hidden = self.shape(nodes, show_done=False)
        self.assertEqual([r[0] for r in rows], ["T-3", "T-4", "T-5"])
        self.assertEqual(hidden, 2)
        rows, hidden = self.shape(nodes, show_done=True)
        self.assertEqual(len(rows), 5)
        self.assertEqual(hidden, 0)

    def test_a_missing_dependency_stays_while_something_open_waits_on_it(self):
        rows, _ = self.shape([node("T-1", "DONE", deps=["T-99"]),
                              node("T-2", "READY", deps=["T-99"])], show_done=False)
        self.assertEqual([r[0] for r in rows], ["T-99", "T-2"])
        rows, hidden = self.shape([node("T-1", "DONE", deps=["T-99"])], show_done=False)
        self.assertEqual((rows, hidden), ([], 1))

    @unittest.skipIf(not HAS_PORTFOLIO, "portfolio.py (TD-01) is not in this tree")
    def test_read_views_folds_a_real_log_into_cards_and_nodes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve() / "r"
            (repo / ".company" / "events").mkdir(parents=True)
            base = {"project": "p", "ts": NOW_TS, "actor": "company-pm"}
            events = [
                {**base, "seq": 1, "event": "TASK_CREATED", "task": "T-1",
                 "data": {"title": "schema"}},
                {**base, "seq": 2, "event": "TASK_CREATED", "task": "T-2",
                 "data": {"title": "api", "depends_on": ["T-1", "T-9"]}},
                {**base, "seq": 3, "event": "WORKER_STARTED", "task": "T-2",
                 "actor": "frontend-engineer-02",
                 "data": {"role": "frontend-engineer", "branch": "task/02-x",
                          "worktree": "/w/T-2"}}]
            (repo / ".company" / "events" / "events.jsonl").write_text(
                "".join(json.dumps(e) + "\n" for e in events))
            views = cc.read_views(recent.describe(str(repo)))
        (card,) = views["agents"]
        self.assertEqual((card["role"], card["task"], card["phase"], card["usd"]),
                         ("frontend-engineer", "T-2", "working", None))
        self.assertEqual(card["actor"], "frontend-engineer-02")
        self.assertEqual(card["started"]["branch"], "task/02-x")
        self.assertEqual({n["id"]: n["deps"] for n in views["nodes"]},
                         {"T-1": [], "T-2": ["T-1", "T-9"]})


# --- the backend's part: run in the item's repo ---------------------------------

class Stub:
    """Stands in for subprocess.run and records where each call ran."""

    def __init__(self):
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, 0, "{}", "")


class BackendActions(Scratch):
    def setUp(self):
        super().setUp()
        self.app_repo, self.other = self.repo("app"), self.repo("other")
        self.stub = Stub()
        self.company = backend.CompanyCLI(self.app_repo, run=self.stub,
                                          recents=recent.Recents(self.tmp / "recent.json"))
        self.company.use(self.app_repo)

    def test_a_resolve_for_another_repo_carries_it_and_runs_there(self):
        action = self.company.resolve("ESC-007", "go", repo=self.other)
        self.assertEqual(action["argv"], ["resolve", "ESC-007", "--resolution", "go"])
        self.assertEqual(action["repo"], str(self.other))
        self.assertIn(str(self.other), action["confirm_text"])
        self.company.execute(action["argv"], repo=action["repo"])
        cmd, kw = self.stub.calls[-1]
        self.assertEqual(cmd[2:], ["resolve", "ESC-007", "--resolution", "go"])
        self.assertEqual(Path(kw["cwd"]), self.other)
        self.assertEqual(kw["env"]["COMPANY_ROOT"], str(self.other / ".company"))

    def test_without_a_repo_everything_still_runs_in_the_apps(self):
        action = self.company.resolve("ESC-007", "go")
        self.assertNotIn("repo", action)
        self.company.execute(action["argv"])
        _, kw = self.stub.calls[-1]
        self.assertEqual(Path(kw["cwd"]), self.app_repo)
        self.assertEqual(kw["env"]["COMPANY_ROOT"], str(self.app_repo / ".company"))

    def test_a_repo_with_no_company_dir_is_refused_and_nothing_runs(self):
        bare = self.repo("bare", onboarded=False)
        action = self.company.resolve("ESC-007", "go", repo=bare)
        self.assertIn("COMPANY_ROOT", action["refusal"])
        self.assertNotIn("argv", action)
        with self.assertRaises(NotADirectoryError):
            self.company.execute(["resolve", "ESC-007", "--resolution", "go"], repo=bare)
        self.assertEqual(self.stub.calls, [])

    def test_the_registry_is_read_once_per_real_folder(self):
        link = self.tmp / "link"
        link.symlink_to(self.other, target_is_directory=True)
        for path in (self.app_repo, self.other):
            self.company.recents.add(path)
        self.company.recents._write([str(link), str(self.other), str(self.app_repo)])
        self.assertEqual([e["name"] for e in self.company.portfolio_entries()],
                         ["link", "app"])

    @unittest.skipIf(not HAS_PORTFOLIO, "portfolio.py (TD-01) is not in this tree")
    def test_read_repo_reads_a_real_log_and_never_raises_for_a_bad_one(self):
        good, bad = self.repo("good"), self.repo("bad")
        events = [{"seq": 1, "project": "p", "ts": NOW_TS, "event": "TASK_CREATED",
                   "actor": "company-pm", "task": "T-1", "data": {"title": "t"}},
                  {"seq": 2, "project": "p", "ts": NOW_TS, "event": "ESCALATION_RAISED",
                   "actor": "company-pm", "task": "T-1",
                   "data": {"id": "ESC-001", "kind": "information", "need": "?",
                            "blocking": True}}]
        (good / ".company" / "events" / "events.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in events))
        (bad / ".company" / "events" / "events.jsonl").write_text("{not json\n")
        read = self.company.read_repo(recent.describe(str(good)))
        self.assertIsNone(read["summary"]["error"])
        self.assertEqual(read["summary"]["blocking_escalations"], 1)
        self.assertEqual([e["id"] for e in read["escalations"]], ["ESC-001"])
        broken = self.company.read_repo(recent.describe(str(bad)))
        self.assertTrue(broken["summary"]["error"])
        self.assertEqual(broken["escalations"], [])


# --- the screen in the app --------------------------------------------------------

if HAS_TEXTUAL:
    from test_tui_app import Fake as ShellFake  # noqa: E402  (the app's canned reads)
    from test_tui_app import status_data

    class Cc(ShellFake):
        """The shell's fake plus the Command Center's reads. `repos` is
        [(name, onboarded, missing, answer)]; answer is a dict of RepoSummary
        overrides plus optional "escalations", an Exception to raise, or a
        threading.Event the read waits for first."""

        def __init__(self, base: Path, repos=(), here="app"):
            super().__init__()
            self.use(base / here)
            self.base = base
            self.entries, self.answers_for = [], {}
            self.read_log = []
            self.run_log = []
            self.recents = recent.Recents(base / "home" / "recent.json")
            self._run = self._record
            for name, onboarded, missing, answer in repos:
                self.add(name, onboarded, missing, answer)

        def add(self, name, onboarded=True, missing=False, answer=None):
            path = self.base / name
            if onboarded:
                (path / ".company" / "events").mkdir(parents=True, exist_ok=True)
            elif not missing:
                path.mkdir(parents=True, exist_ok=True)
            entry = {"path": str(path), "name": name, "onboarded": onboarded,
                     "missing": missing}
            self.entries.append(entry)
            self.answers_for[str(path)] = answer or {}
            return entry

        def _record(self, cmd, **kw):
            self.run_log.append((cmd, kw))
            return subprocess.CompletedProcess(cmd, self.exit_code, self.out, self.err)

        exit_code, out, err = 0, "{}", ""

        def portfolio_entries(self):
            return list(self.entries)

        def read_repo(self, entry):
            self.read_log.append(entry["path"])
            answer = self.answers_for[entry["path"]]
            if isinstance(answer, threading.Event):
                answer.wait(10)
                answer = {}
            if isinstance(answer, Exception):
                raise answer
            if not entry["onboarded"]:
                error = ("folder missing or no longer holds a .company/" if entry["missing"]
                         else "not onboarded: no .company/events/")
                return {"entry": entry, "escalations": [],
                        "summary": summary(entry, onboarded=False, error=error,
                                           counts_by_state={})}
            fields = {k: v for k, v in answer.items()
                      if k not in ("escalations", "agents", "nodes")}
            return {"entry": entry, "escalations": list(answer.get("escalations", [])),
                    "agents": list(answer.get("agents", [])),
                    "nodes": list(answer.get("nodes", [])),
                    "summary": summary(entry, **fields)}

        def execute(self, argv, repo=None):  # the real one, not the shell fake's canned
            return backend.CompanyCLI.execute(self, argv, repo=repo)

    def make_app(backend_, refresh_s=3600, found=None):
        found = found or (cc.SCREEN, status.SCREEN, escalations.SCREEN)
        with mock.patch.object(tui_app.screens, "discover", return_value=list(found)):
            return tui_app.CompanyApp(backend_, refresh_s)


@unittest.skipIf(not HAS_TEXTUAL, SKIP)
class Screen(Scratch, unittest.IsolatedAsyncioTestCase):
    @staticmethod
    async def settle(pilot):
        for _ in range(3):
            await pilot.pause()
            await pilot.app.workers.wait_for_complete()
        await pilot.pause()

    async def start(self, repos=(), size=WIDE, here="app", found=None, refresh_s=3600,
                    show=True):
        self.repo(here)
        backend_ = Cc(self.tmp, repos, here)
        app = make_app(backend_, refresh_s, found)
        context = app.run_test(size=size)
        pilot = await context.__aenter__()
        self.addAsyncCleanup(context.__aexit__, None, None, None)
        await self.settle(pilot)
        if show:
            await self.press(pilot, "C")
        return backend_, app, pilot

    async def press(self, pilot, *keys):
        await pilot.press(*keys)
        await self.settle(pilot)

    @staticmethod
    def view(app):
        return app.screen_stack[0].query_one("#screen-command_center")

    def part(self, app, selector) -> str:
        widget = self.view(app).query_one(selector, Static)
        return str(widget.render()) if widget.display else ""

    def rows(self, app) -> list[list[str]]:
        table = self.view(app).query_one(DataTable)
        return [[str(c) for c in table.get_row_at(i)] for i in range(table.row_count)]

    def painted(self, app) -> str:
        return "\n".join("".join(s.text for s in strip)
                         for strip in app.screen._compositor.render_strips())

    # --- the board ---------------------------------------------------------------

    async def test_a_row_per_repo_with_every_column(self):
        spec = [("finos", True, False, {"running_workers": 2, "blocking_escalations": 1,
                                        "open_escalations": 1, "last_activity": ago(3 * 3600),
                                        "settled_spend_today": 12.4, "escalations": [esc("ESC-1", blocking=True)]}),
                ("ht", True, False, {"last_activity": ago(5 * 3600)})]
        _, app, _ = await self.start(spec)
        self.assertEqual(self.part(app, ".tabs").split(),
                         ["[Board]", "Inbox", "(1)", "Agents", "(0)", "Pipeline"])
        columns = [str(c.label) for c in self.view(app).query_one(DataTable).columns.values()]
        self.assertEqual(columns, ["Repo", "Workers", "Tasks", "Blocking", "Last activity",
                                   "Today $", "Flag"])
        finos, ht = self.rows(app)
        self.assertEqual(finos[:3], ["finos", "2", "R2 IP1 Rdy0 Done5 Blk1"])
        self.assertEqual(finos[3], "1")
        self.assertRegex(finos[4], r"^\d+[dhm] ago$")
        self.assertEqual(finos[5], "$12.40")
        self.assertEqual(ht[:2], ["ht", "0"])
        self.assertEqual(ht[3], "0")
        self.assertIn("2 repos · 1 blocking · 2 workers · $12.40 settled today",
                      self.part(app, ".summary"))

    async def test_blocking_repos_sort_first_then_the_most_recent(self):
        spec = [("quiet", True, False, {"last_activity": ago(60)}),
                ("old", True, False, {"last_activity": ago(20 * 86400)}),
                ("hot", True, False, {"blocking_escalations": 1,
                                      "last_activity": ago(5 * 86400)})]
        _, app, _ = await self.start(spec)
        self.assertEqual([r[0] for r in self.rows(app)], ["hot", "quiet", "old"])

    async def test_no_repos_says_how_to_get_one(self):
        backend_, app, _ = await self.start([])
        self.assertEqual(self.rows(app), [])
        self.assertIn("No repos yet. Open the app inside an onboarded repo",
                      self.part(app, ".state"))

    async def test_one_repo_is_a_normal_board_with_a_hint(self):
        _, app, _ = await self.start([("finos", True, False, {})])
        self.assertEqual(len(self.rows(app)), 1)
        self.assertIn("Add more repos by opening the app in them", self.part(app, ".summary"))

    async def test_not_onboarded_and_missing_repos_stay_listed_and_dim(self):
        _, app, _ = await self.start([("raw", False, False, {}), ("gone", False, True, {}),
                                      ("ok", True, False, {})])
        rows = {r[0]: r for r in self.rows(app)}
        self.assertEqual(rows["raw"][-1], "not onboarded")
        self.assertEqual(rows["gone"][-1], "missing")
        self.assertEqual(rows["ok"][-1], "")
        table = self.view(app).query_one(DataTable)
        styles = {str(table.get_row_at(i)[0]): table.get_row_at(i)[0].style
                  for i in range(table.row_count)}
        self.assertEqual((styles["raw"], styles["gone"]), ("dim", "dim"))

    async def test_an_unreadable_repo_never_blanks_the_board(self):
        spec = [("good", True, False, {"running_workers": 3}),
                ("broken", True, False, RuntimeError("log is corrupt at line 4"))]
        _, app, _ = await self.start(spec)
        rows = {r[0]: r for r in self.rows(app)}
        self.assertEqual(rows["good"][1], "3")
        self.assertEqual(rows["broken"][-1], "unreadable: RuntimeError: log is corrupt at line 4")
        self.assertEqual(rows["broken"][1:5], ["-"] * 4)
        self.assertEqual(self.part(app, ".error"), "")

    async def test_a_repo_that_fails_after_a_good_read_keeps_its_numbers_marked_stale(self):
        backend_, app, pilot = await self.start([("flaky", True, False, {
            "running_workers": 2, "escalations": [esc("ESC-1")], "open_escalations": 1})])
        path = backend_.entries[0]["path"]
        backend_.answers_for[path] = OSError("disk went away")
        app.refresh_all()
        await self.settle(pilot)
        [row] = self.rows(app)
        self.assertEqual(row[1], "2")  # the last good number
        self.assertRegex(row[-1], r"^stale \d+s: unreadable: OSError: disk went away$")
        await self.press(pilot, "]")  # and its item is still in the inbox
        self.assertEqual([r[0] for r in self.rows(app)], ["flaky"])

    async def test_a_registry_that_cannot_be_read_is_an_error_banner(self):
        backend_, app, pilot = await self.start([("a", True, False, {})])
        with mock.patch.object(backend_, "portfolio_entries", side_effect=OSError("no home")):
            app.refresh_all()
            await self.settle(pilot)
        self.assertEqual(self.part(app, ".error"),
                         "ERROR: OSError: no home (showing the last successful read)")
        self.assertEqual(len(self.rows(app)), 1)

    async def test_rows_draw_at_once_and_fill_in_as_reads_land(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        spec = [("a", True, False, {"running_workers": 1}), ("b", True, False, gate),
                ("c", True, False, {"running_workers": 4}), ("d", True, False, gate)]
        _, app, pilot = await self.start(spec, show=False)
        await pilot.press("C")
        for _ in range(8):
            await pilot.pause()
        rows = {r[0]: r for r in self.rows(app)}
        self.assertEqual(sorted(rows), ["a", "b", "c", "d"])
        self.assertEqual(rows["a"][1], "1")
        self.assertEqual(rows["b"][1], "…")
        self.assertIn("reading 2/4 repos", self.part(app, ".summary"))
        gate.set()
        await self.settle(pilot)
        self.assertEqual({r[0]: r[1] for r in self.rows(app)}, {"a": "1", "b": "0", "c": "4", "d": "0"})
        self.assertNotIn("reading", self.part(app, ".summary"))

    async def test_repos_are_read_three_at_a_time(self):
        live, peak, lock = [0], [0], threading.Lock()

        class Slow(threading.Event):
            def wait(self, timeout=None):
                with lock:
                    live[0] += 1
                    peak[0] = max(peak[0], live[0])
                threading.Event().wait(0.05)
                with lock:
                    live[0] -= 1
                return True

        spec = [(f"r{i}", True, False, Slow()) for i in range(7)]
        _, app, _ = await self.start(spec)
        self.assertEqual(len(self.rows(app)), 7)
        self.assertEqual(peak[0], cc.READERS)

    async def test_80_columns_keep_repo_blocking_last_activity_and_the_error_in_view(self):
        _, app, _ = await self.start([("finos", True, False, {"blocking_escalations": 1}),
                                      ("broken", True, False, OSError("denied"))], size=(80, 24))
        columns = [str(c.label) for c in self.view(app).query_one(DataTable).columns.values()]
        self.assertEqual(columns, ["Repo", "Blocking", "Last activity", "Flag"])
        self.assertRegex(self.painted(app), r"broken +- +- +unreadable: OSE")

    async def test_enter_switches_the_app_to_that_repo(self):
        backend_, app, pilot = await self.start([("finos", True, False, {})])
        await self.press(pilot, "enter")
        self.assertEqual(Path(backend_.cwd), self.tmp / "finos")
        self.assertEqual(app.query_one(ContentSwitcher).current, "screen-status")
        self.assertEqual(backend_._env["env"]["COMPANY_ROOT"], str(self.tmp / "finos" / ".company"))

    async def test_enter_on_a_folder_that_has_gone_says_so(self):
        _, app, pilot = await self.start([("gone", False, True, {})])
        await self.press(pilot, "enter")
        self.assertIsInstance(app.screen, NoticeScreen)
        self.assertIn("Cannot switch to", app.screen.text)

    # --- agents ----------------------------------------------------------------------

    async def goto(self, pilot, app, tab):
        for _ in range(4):
            if self.tab_on_show(app) == tab:
                return
            await self.press(pilot, "right_square_bracket")
        self.fail(f"no {tab} tab")

    def cell_styles(self, app, row):
        table = self.view(app).query_one(DataTable)
        return [str(c.style) for c in table.get_row_at(row)]

    def columns(self, app):
        return [str(c.label) for c in self.view(app).query_one(DataTable).columns.values()]

    async def test_no_agents_names_the_idle_repos(self):
        _, app, pilot = await self.start([("a", True, False, {}), ("b", True, False, {}),
                                          ("raw", False, False, {})])
        await self.goto(pilot, app, "Agents")
        self.assertEqual(self.rows(app), [])
        self.assertEqual(self.part(app, ".state"), "No agents running. Idle repos: a, b")
        self.assertIn("0 agents · 0 stuck · 0 early", self.part(app, ".summary"))

    async def test_one_agent_is_one_line_with_a_dash_for_spend(self):
        _, app, pilot = await self.start([("a", True, False, {"running_workers": 1, "agents": [
            agent("Mira", task="T-7", task_title="Build the tabs", elapsed_s=725)]})])
        await self.goto(pilot, app, "Agents")
        self.assertEqual(self.columns(app),
                         ["Agent", "Repo", "Task", "Phase", "Elapsed", "$", "Title"])
        self.assertEqual(self.rows(app), [["Mira · implementer", "a", "T-7", "working", "12m",
                                           "$ —", "Build the tabs"]])
        self.assertIn("1 agent · 0 stuck · 0 early", self.part(app, ".summary"))
        self.assertEqual(self.part(app, ".state"), "")

    async def test_many_agents_stuck_first_then_early_in_their_colours(self):
        spec = [("a", True, False, {"agents": [
                    agent("Ada", task="T-1", elapsed_s=900),
                    agent("Grace", "code-reviewer", task="T-2", phase="reviewing", elapsed_s=10,
                          flag="STUCK")]}),
                ("b", True, False, {"agents": [
                    agent("Linus", task="T-3", elapsed_s=5, flag="EARLY"),
                    agent("Alan", task="T-4", elapsed_s=3000)]})]
        _, app, pilot = await self.start(spec)
        await self.goto(pilot, app, "Agents")
        self.assertEqual(self.columns(app)[:3], ["Flag", "Agent", "Repo"])
        self.assertEqual([(r[0], r[1], r[2]) for r in self.rows(app)],
                         [("STUCK", "Grace · code-reviewer", "a"),
                          ("EARLY", "Linus · implementer", "b"),
                          ("", "Alan · implementer", "b"), ("", "Ada · implementer", "a")])
        self.assertEqual(self.rows(app)[0][4], "reviewing")
        self.assertEqual(self.cell_styles(app, 0)[:3], ["bold red", "bold red", ""])
        self.assertEqual(self.cell_styles(app, 1)[:3], ["bold magenta", "bold magenta", ""])
        self.assertEqual(self.cell_styles(app, 2)[:2], ["", ""])
        self.assertIn("4 agents · 1 stuck · 1 early", self.part(app, ".summary"))
        self.assertIn("Agents (4)", self.part(app, ".tabs"))

    async def test_narrow_keeps_one_line_per_agent_and_drops_the_spend_column(self):
        spec = [("a", True, False, {"agents": [
                    agent("Ada", task="T-1", elapsed_s=900, task_title="x" * 80),
                    agent("Grace", task="T-2", flag="STUCK")]})]
        _, app, pilot = await self.start(spec, size=(80, 24))
        await self.goto(pilot, app, "Agents")
        self.assertEqual(self.columns(app),
                         ["Flag", "Agent", "Repo", "Task", "Phase", "Elapsed", "Title"])
        self.assertNotIn("$", self.columns(app))
        painted = self.painted(app)
        self.assertRegex(painted, r"STUCK +Grace · implementer +a +T-2 +working +5m")
        self.assertRegex(painted, r"Ada · implementer +a +T-1 +working +15m")
        self.assertEqual(self.view(app).query_one(DataTable).row_count, 2)

    async def test_the_flag_column_is_left_out_when_no_agent_has_one(self):
        _, app, pilot = await self.start([("a", True, False, {"agents": [agent("Ada")]})])
        await self.goto(pilot, app, "Agents")
        self.assertNotIn("Flag", self.columns(app))

    async def test_enter_opens_a_read_only_detail_with_the_worker_started_data(self):
        started = {"role": "implementer", "branch": "task/03-x", "worktree": "/w/T-3",
                   "tier": 2, "launch": {"harness": "claude"}}
        backend_, app, pilot = await self.start([("a", True, False, {"agents": [
            agent("Ada", task="T-3", flag="STUCK", started=started)]})])
        await self.goto(pilot, app, "Agents")
        await self.press(pilot, "enter")
        self.assertIsInstance(app.screen, status.DetailScreen)
        body = str(app.screen.query_one("#detail-body", Static).render())
        for want in ("repo: " + str(self.tmp / "a"), "task: T-3 Title of T-3", "branch: task/03-x",
                     "worktree: /w/T-3", "flag: STUCK", "spend: $ —", "WORKER_STARTED data:",
                     "tier: 2", "harness: claude", "derived"):
            self.assertIn(want, body)
        self.assertIn("read-only", str(app.screen.query_one(".hint", Static).render()))
        await self.press(pilot, "escape")
        self.assertNotIsInstance(app.screen, status.DetailScreen)

    async def test_there_is_no_kill_key_and_nothing_runs(self):
        backend_, app, pilot = await self.start([("a", True, False, {"agents": [agent("Ada")]})])
        await self.goto(pilot, app, "Agents")
        for key in ("x", "k", "K", "delete"):
            await self.press(pilot, key)
        self.assertEqual(backend_.run_log, [])
        self.assertEqual(self.tab_on_show(app), "Agents")
        bound = " ".join(str(b.action) + str(b.description)
                         for b in type(self.view(app)).BINDINGS).lower()
        self.assertNotIn("kill", bound)
        self.assertNotIn("stop", bound)

    async def test_agent_text_is_untrusted_and_shown_as_escapes(self):
        _, app, pilot = await self.start([("a", True, False, {"agents": [
            agent("Ada\x1b[2J", task_title="evil\x07title")]})])
        await self.goto(pilot, app, "Agents")
        row = self.rows(app)[0]
        self.assertIn("\\x1b", row[0])
        self.assertIn("\\x07", row[-1])

    async def test_an_unreadable_repo_is_a_banner_on_agents_and_the_others_still_show(self):
        _, app, pilot = await self.start([("good", True, False, {"agents": [agent("Ada")]}),
                                          ("broken", True, False, OSError("denied"))])
        await self.goto(pilot, app, "Agents")
        self.assertEqual(len(self.rows(app)), 1)
        self.assertIn("broken unreadable: OSError: denied", self.part(app, ".problems"))

    # --- pipeline ----------------------------------------------------------------------

    def pipeline_spec(self):
        return [("a", True, False, {"nodes": [
                    node("T-1", "DONE", gates={"review": True, "qa": True, "security": True}),
                    node("T-4", "BLOCKED", deps=["T-2"]),
                    node("T-2", "IN_PROGRESS", deps=["T-1"],
                         gates={"review": False, "qa": False, "security": False}),
                    node("T-3", "READY", deps=["T-1"])]}),
                ("b", True, False, {"nodes": [node("B-1", "READY")]})]

    async def test_the_pipeline_is_an_indented_tree_with_a_gate_column(self):
        _, app, pilot = await self.start(self.pipeline_spec())
        await self.goto(pilot, app, "Pipeline")
        self.assertEqual(self.columns(app), ["Task", "Status", "Gates", "Needs", "Title"])
        self.assertEqual(self.rows(app), [
            ["T-1", "DONE", "R✓ Q✓ S✓", "-", "Title of T-1"],
            ["  T-2", "IN_PROGRESS", "R○ Q○ S○", "T-1", "Title of T-2"],
            ["    T-4", "BLOCKED", "-", "T-2", "Title of T-4"],
            ["  T-3", "READY", "-", "T-1", "Title of T-3"]])
        self.assertEqual(self.cell_styles(app, 0)[0], "dim")
        self.assertEqual(self.cell_styles(app, 2)[0], "bold red")
        self.assertIn("a (1/2) · 4 tasks", self.part(app, ".summary"))

    async def test_the_pipeline_follows_the_boards_selected_repo(self):
        _, app, pilot = await self.start(self.pipeline_spec())
        await self.press(pilot, "down")  # the Board's second row
        selected = self.view(app).selected_key()
        self.assertEqual(selected, str(self.tmp / "b"))
        await self.goto(pilot, app, "Pipeline")
        self.assertEqual([r[0] for r in self.rows(app)], ["B-1"])
        self.assertIn("b (2/2) · 1 tasks", self.part(app, ".summary"))

    async def test_without_a_pick_the_pipeline_shows_the_apps_repo(self):
        spec = [("a", True, False, {"nodes": [node("A-1")]}),
                ("app", True, False, {"nodes": [node("APP-1")]})]
        _, app, pilot = await self.start(spec)
        view = self.view(app)
        view.pipeline_repo = None
        self.assertEqual(view._pipeline_path(), str(self.tmp / "app"))

    async def test_n_and_N_move_between_repos_and_wrap(self):
        _, app, pilot = await self.start(self.pipeline_spec())
        await self.goto(pilot, app, "Pipeline")
        await self.press(pilot, "n")
        self.assertEqual([r[0] for r in self.rows(app)], ["B-1"])
        await self.press(pilot, "n")
        self.assertIn("a (1/2)", self.part(app, ".summary"))
        await self.press(pilot, "N")
        self.assertIn("b (2/2)", self.part(app, ".summary"))

    async def test_d_shows_and_hides_done_tasks(self):
        spec = [("a", True, False, {"nodes": [node("T-1", "DONE"), node("T-2", "MERGED"),
                                              node("T-3", "READY")]})]
        _, app, pilot = await self.start(spec)
        await self.goto(pilot, app, "Pipeline")
        self.assertEqual([r[0] for r in self.rows(app)], ["T-3"])
        self.assertIn("2 done hidden (d shows)", self.part(app, ".summary"))
        await self.press(pilot, "d")
        self.assertEqual([r[0] for r in self.rows(app)], ["T-1", "T-2", "T-3"])
        self.assertIn("done shown (d hides)", self.part(app, ".summary"))
        await self.press(pilot, "d")
        self.assertEqual([r[0] for r in self.rows(app)], ["T-3"])

    async def test_all_done_says_so_and_how_to_see_them(self):
        _, app, pilot = await self.start([("a", True, False, {"nodes": [node("T-1", "DONE")]})])
        await self.goto(pilot, app, "Pipeline")
        self.assertEqual(self.rows(app), [])
        self.assertEqual(self.part(app, ".state"), "All 1 tasks in a are done. d shows them.")

    async def test_a_missing_dependency_is_a_marked_node(self):
        spec = [("a", True, False, {"nodes": [node("T-1", deps=["T-99"]),
                                              node("T-2", deps=["T-1"])]})]
        _, app, pilot = await self.start(spec)
        await self.goto(pilot, app, "Pipeline")
        rows = self.rows(app)
        self.assertEqual([r[0] for r in rows], ["? T-99 (missing)", "  T-1", "    T-2"])
        self.assertEqual(rows[0][1:3], ["-", "-"])
        self.assertEqual(self.cell_styles(app, 0)[0], "yellow")
        await self.press(pilot, "enter")  # on the marked node
        body = str(app.screen.query_one("#detail-body", Static).render())
        self.assertIn("is no task of this repo", body)
        self.assertIn("Needed by: T-1", body)

    async def test_a_cycle_is_marked_and_never_crashes(self):
        spec = [("a", True, False, {"nodes": [node("T-1", deps=["T-2"]),
                                              node("T-2", deps=["T-1"]),
                                              node("T-3", deps=["T-3"]), node("T-5")]})]
        _, app, pilot = await self.start(spec)
        await self.goto(pilot, app, "Pipeline")
        rows = self.rows(app)
        self.assertEqual(sorted(r[0].strip() for r in rows),
                         ["T-5", "↺ T-1 (cycle)", "↺ T-2 (cycle)", "↺ T-3 (cycle)"])
        self.assertEqual(self.cell_styles(app, [r[0].strip() for r in rows].index("↺ T-1 (cycle)"))[0],
                         "bold red")
        await self.press(pilot, "down", "enter")
        self.assertIsInstance(app.screen, status.DetailScreen)

    async def test_enter_on_a_task_shows_its_dependencies_and_gates(self):
        _, app, pilot = await self.start(self.pipeline_spec())
        await self.goto(pilot, app, "Pipeline")
        await self.press(pilot, "down", "enter")  # T-2
        self.assertEqual(app.screen.heading, "Task T-2")
        body = str(app.screen.query_one("#detail-body", Static).render())
        for want in ("status: IN_PROGRESS", "depends on: T-1", "review: not yet"):
            self.assertIn(want, body)

    async def test_an_empty_repo_has_no_tasks_yet(self):
        _, app, pilot = await self.start([("a", True, False, {})])
        await self.goto(pilot, app, "Pipeline")
        self.assertEqual(self.part(app, ".state"), "No tasks yet.")

    async def test_an_unreadable_repo_gets_the_banner_and_a_reason(self):
        _, app, pilot = await self.start([("broken", True, False, OSError("denied"))])
        await self.goto(pilot, app, "Pipeline")
        self.assertEqual(self.part(app, ".state"), "Cannot read broken: OSError: denied")
        self.assertIn("broken unreadable: OSError: denied", self.part(app, ".problems"))

    async def test_a_repo_that_goes_stale_keeps_its_last_tree(self):
        backend_, app, pilot = await self.start(
            [("flaky", True, False, {"nodes": [node("T-1")]})])
        await self.goto(pilot, app, "Pipeline")
        backend_.answers_for[str(self.tmp / "flaky")] = OSError("gone")
        app.refresh_all()
        await self.settle(pilot)
        self.assertEqual([r[0] for r in self.rows(app)], ["T-1"])
        self.assertIn("flaky unreadable", self.part(app, ".problems"))

    async def test_narrow_pipeline_drops_needs_and_shortens_status(self):
        spec = [("a", True, False, {"nodes": [node("T-1", "IMPLEMENTATION_READY"),
                                              node("T-2", "SECURITY_REVIEW", deps=["T-1"])]})]
        _, app, pilot = await self.start(spec, size=(80, 24))
        await self.goto(pilot, app, "Pipeline")
        self.assertEqual(self.columns(app), ["Task", "Status", "Gates", "Title"])
        self.assertEqual([r[:2] for r in self.rows(app)],
                         [["T-1", "IMPL_READY"], ["  T-2", "SEC_REVIEW"]])

    async def test_the_pipeline_keys_do_nothing_on_the_other_tabs(self):
        _, app, pilot = await self.start(self.pipeline_spec())
        await self.press(pilot, "d", "n", "N")  # on the Board
        self.assertEqual(self.tab_on_show(app), "Board")
        self.assertFalse(self.view(app).show_done)
        self.assertEqual(len(self.rows(app)), 2)

    # --- tabs and refresh ------------------------------------------------------------

    def tab_on_show(self, app) -> str:
        return self.part(app, ".tabs").split("[")[1].split("]")[0].split()[0]

    async def test_tab_and_brackets_switch_tabs_and_wrap(self):
        _, app, pilot = await self.start([("a", True, False, {})])
        order = ["Board", "Inbox", "Agents", "Pipeline"]
        for forward, backward in (("tab", "shift+tab"),
                                  ("right_square_bracket", "left_square_bracket")):
            seen = [self.tab_on_show(app)]
            for _ in range(4):  # forward all the way round, and the fourth wraps to Board
                await self.press(pilot, forward)
                seen.append(self.tab_on_show(app))
            self.assertEqual(seen, [*order, "Board"])
            await self.press(pilot, backward)  # backward from Board wraps to Pipeline
            self.assertEqual(self.tab_on_show(app), "Pipeline")
            await self.press(pilot, forward)
            self.assertEqual(self.tab_on_show(app), "Board")

    async def test_only_the_visible_tab_is_read(self):
        backend_, app, pilot = await self.start([("a", True, False, {})])
        reads = len(backend_.read_log)
        await self.press(pilot, "1")  # Status on show: the Command Center is hidden
        app.refresh_all()
        await self.settle(pilot)
        self.assertEqual(len(backend_.read_log), reads)
        await self.press(pilot, "C")
        self.assertEqual(len(backend_.read_log), reads + 1)

    async def test_nothing_is_read_for_the_command_center_before_it_is_shown(self):
        backend_, app, _ = await self.start([("a", True, False, {})], show=False)
        self.assertEqual(backend_.read_log, [])

    async def test_r_does_nothing_on_the_board_and_R_refreshes(self):
        backend_, app, pilot = await self.start([("a", True, False, {})])
        reads = len(backend_.read_log)
        await self.press(pilot, "r")
        self.assertEqual(backend_.run_log, [])
        self.assertEqual(len(backend_.read_log), reads)
        await self.press(pilot, "R")
        self.assertEqual(len(backend_.read_log), reads + 1)

    # --- the inbox -----------------------------------------------------------------

    def inbox_spec(self):
        return [("finos", True, False, {"escalations": [
                    esc("ESC-004", raised_at="2026-12-02T00:00:00Z", need="Rotate key"),
                    esc("ESC-007", blocking=True, raised_at="2026-12-05T00:00:00Z",
                        need="Approve deploy", options=["yes", "no"],
                        commands=["company consent free-tier"], detail="context here")]}),
                ("ht", True, False, {"escalations": [
                    esc("ESC-001", blocking=True, raised_at="2026-12-03T00:00:00Z",
                        need="Pick a vendor"),
                    esc("ESC-002", raised_at="2026-12-01T00:00:00Z", need="Older one")]})]

    async def test_the_inbox_ranks_blocking_first_then_oldest_across_repos(self):
        _, app, pilot = await self.start(self.inbox_spec())
        await self.press(pilot, "tab")
        rows = self.rows(app)
        self.assertEqual([(r[0], r[3].replace("BLOCKING ", "B:")) for r in rows],
                         [("ht", "B:Pick a vendor"), ("finos", "B:Approve deploy"),
                          ("ht", "Older one"), ("finos", "Rotate key")])
        self.assertIn("4 open · 2 blocking", self.part(app, ".summary"))
        self.assertIn("Inbox (4)", self.part(app, ".tabs"))

    async def test_opening_an_item_shows_repo_need_options_and_commands(self):
        _, app, pilot = await self.start(self.inbox_spec())
        await self.press(pilot, "tab", "down", "enter")
        self.assertIsInstance(app.screen, cc.RepoEscalationDetail)
        self.assertEqual(app.screen.heading, "finos · Escalation ESC-007")
        for expected in (f"repo: {self.tmp / 'finos'}", "Approve deploy", "1. yes", "2. no",
                         "$ company consent free-tier", "context here"):
            self.assertIn(expected, app.screen.body)

    async def test_empty_inbox_says_so_with_the_time_of_the_check(self):
        _, app, pilot = await self.start([("a", True, False, {}), ("b", True, False, {})])
        await self.press(pilot, "tab")
        self.assertEqual(self.rows(app), [])
        self.assertRegex(self.part(app, ".state"), r"^Nothing needs you\. ✓ Last checked \d\d:\d\d:\d\d$")

    async def test_a_failed_repo_is_a_banner_and_never_hides_its_items_or_the_others(self):
        spec = [("good", True, False, {"escalations": [esc("ESC-1", need="Mine")]}),
                ("broken", True, False, OSError("permission denied"))]
        _, app, pilot = await self.start(spec)
        await self.press(pilot, "tab")
        self.assertEqual([r[0] for r in self.rows(app)], ["good"])
        self.assertEqual(self.part(app, ".problems"), "broken unreadable: OSError: permission denied")
        # With nothing to show, it does not claim that nothing needs you either.
        _, app2, pilot2 = await self.start([("broken", True, False, OSError("nope"))], here="app2")
        await self.press(pilot2, "tab")
        self.assertNotIn("Nothing needs you. ✓", self.part(app2, ".state"))
        self.assertIn("1 could not be read", self.part(app2, ".state"))

    # --- resolve: in the item's repo -------------------------------------------------

    async def resolve_first(self, pilot, text="ship it"):
        await self.press(pilot, "tab", "r")
        self.assertIsInstance(pilot.app.screen, escalations.ResolutionScreen)
        await self.press(pilot, *text, "enter")

    async def test_resolve_runs_with_cwd_and_company_root_of_the_items_repo(self):
        backend_, app, pilot = await self.start(self.inbox_spec(), here="app")
        # Top of the inbox is ht's ESC-001; the app itself is in `app`.
        await self.resolve_first(pilot, "go ht")
        confirm = app.screen
        self.assertIsInstance(confirm, cc.RepoConfirmScreen)
        shown = confirm.command.splitlines()
        self.assertEqual(shown[0], f"in {self.tmp / 'ht'}")  # the repo, above the argv
        self.assertEqual(shown[1], "company resolve ESC-001 --resolution 'go ht'")
        self.assertEqual(backend_.run_log, [])  # nothing ran yet
        await self.press(pilot, "y")
        [(cmd, kw)] = backend_.run_log
        self.assertEqual(cmd[2:], ["resolve", "ESC-001", "--resolution", "go ht"])
        self.assertEqual(Path(kw["cwd"]), self.tmp / "ht")
        self.assertEqual(kw["env"]["COMPANY_ROOT"], str(self.tmp / "ht" / ".company"))
        self.assertNotEqual(Path(backend_.cwd), self.tmp / "ht")  # the app's repo is unchanged
        self.assertEqual(self.part(app, ".outcome"), "Resolved ESC-001 in ht.")

    async def test_resolving_the_second_repos_item_runs_in_that_one(self):
        backend_, app, pilot = await self.start(self.inbox_spec())
        await self.press(pilot, "tab", "down", "r")
        await self.press(pilot, *"x", "enter", "y")
        [(cmd, kw)] = backend_.run_log
        self.assertEqual(cmd[3], "ESC-007")
        self.assertEqual(Path(kw["cwd"]), self.tmp / "finos")
        self.assertEqual(kw["env"]["COMPANY_ROOT"], str(self.tmp / "finos" / ".company"))

    async def test_resolve_from_the_detail_view_is_the_same_path(self):
        backend_, app, pilot = await self.start(self.inbox_spec())
        await self.press(pilot, "tab", "enter", "r")
        self.assertIsInstance(app.screen, escalations.ResolutionScreen)
        await self.press(pilot, *"ok", "enter", "y")
        [(_, kw)] = backend_.run_log
        self.assertEqual(Path(kw["cwd"]), self.tmp / "ht")

    async def test_cancelling_runs_nothing(self):
        backend_, app, pilot = await self.start(self.inbox_spec())
        await self.resolve_first(pilot)
        await self.press(pilot, "n")
        self.assertEqual(backend_.run_log, [])

    async def test_an_item_gone_before_confirm_shows_the_clis_last_line_and_refreshes(self):
        backend_, app, pilot = await self.start(self.inbox_spec())
        backend_.exit_code, backend_.err = 1, "noise\nESC-001 is not open"
        await self.resolve_first(pilot)
        reads = len(backend_.read_log)
        await self.press(pilot, "y")
        self.assertEqual(self.part(app, ".outcome"),
                         "ERROR: resolving ESC-001 in ht failed (exit 1): ESC-001 is not open")
        self.assertGreater(len(backend_.read_log), reads)

    async def test_a_repo_that_lost_its_company_dir_is_refused_before_the_confirm(self):
        backend_, app, pilot = await self.start(self.inbox_spec())
        (self.tmp / "ht" / ".company" / "events").rmdir()
        (self.tmp / "ht" / ".company").rmdir()
        await self.resolve_first(pilot)
        self.assertIsInstance(app.screen, NoticeScreen)
        self.assertIn("COMPANY_ROOT", app.screen.text)
        self.assertEqual(backend_.run_log, [])

    async def test_untrusted_text_is_shown_as_escapes(self):
        spec = [("a", True, False, {"escalations": [esc("ESC-1", need="x\x1b[2Jy")]}),
                ("b", True, False, {})]
        _, app, pilot = await self.start(spec)
        await self.press(pilot, "tab")
        self.assertEqual(self.rows(app)[0][3], "x\\x1b[2Jy")

    # --- the home screen -----------------------------------------------------------------

    def first(self, recents=(), in_repo=True, found=None):
        """An app (not yet run) in a repo, or in a plain folder, with `recents`
        onboarded repos on the registry."""
        here = self.repo("cwd") if in_repo else self.tmp / "outside"
        here.mkdir(exist_ok=True)
        backend_ = Cc(self.tmp, [], here.name)
        for name in recents:
            backend_.recents.add(self.repo(name))
        found = found or (status.SCREEN, escalations.SCREEN, cc.SCREEN)
        return make_app(backend_, found=found), backend_

    async def test_two_onboarded_repos_open_on_the_command_center(self):
        app, _ = self.first(["other"])  # `cwd` itself is the second
        async with app.run_test(size=WIDE) as pilot:
            await self.settle(pilot)
            self.assertEqual(app.query_one(ContentSwitcher).current, "screen-command_center")
            self.assertIn("▶ 3 Command", self.painted(app))

    async def test_two_recents_outside_any_repo_open_on_it_too(self):
        app, _ = self.first(["a", "b"], in_repo=False)
        self.assertEqual(app.found[app.first]["key"], "command_center")

    async def test_one_onboarded_repo_keeps_status_as_home(self):
        app, _ = self.first([])
        self.assertEqual(app.found[app.first]["key"], "status")

    async def test_the_repo_you_are_in_is_not_counted_twice(self):
        app, backend_ = self.first([])
        backend_.recents.add(self.tmp / "cwd")
        self.assertEqual(app.found[app._first_screen()]["key"], "status")

    async def test_a_not_onboarded_recent_does_not_count(self):
        app, backend_ = self.first([])
        backend_.recents.add(self.repo("raw", onboarded=False))
        self.assertEqual(app.found[app._first_screen()]["key"], "status")

    async def test_outside_a_repo_with_one_recent_it_is_still_projects(self):
        from tui.screens import projects

        app, _ = self.first(["a"], in_repo=False,
                                  found=(status.SCREEN, projects.SCREEN, cc.SCREEN))
        self.assertEqual(app.found[app.first]["key"], "projects")

    async def test_the_real_registry_puts_the_command_center_last_so_numbers_hold(self):
        from tui import screens as registry

        app = tui_app.CompanyApp(Cc(self.tmp, [], self.repo("cwd").name))
        keys = [s["key"] for s in app.found]
        self.assertEqual(keys[0], "status")
        self.assertEqual(keys[-1], "command_center")
        self.assertEqual(keys[1:-1], sorted(k for k in
                                            (s["key"] for s in registry.discover())
                                            if k not in ("status", "command_center")))

    async def test_C_opens_it_from_any_screen_and_existing_keys_still_work(self):
        _, app, pilot = await self.start([("a", True, False, {})], show=False)
        await self.press(pilot, "2")
        self.assertEqual(app.query_one(ContentSwitcher).current, "screen-escalations")
        await self.press(pilot, "C")
        self.assertEqual(app.query_one(ContentSwitcher).current, "screen-command_center")
        await self.press(pilot, "1")
        self.assertEqual(app.query_one(ContentSwitcher).current, "screen-status")


if __name__ == "__main__":
    unittest.main()
