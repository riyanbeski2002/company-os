"""TC2-03: the recent-projects list (tui/recent.py), switching repo (backend
cwd and COMPANY_ROOT) and the Projects screen in the real app over a fake
backend. The app tests are skipped only when textual is absent; run with the
private venv's python when python3 has none."""

import contextlib
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

from tui import backend, recent  # noqa: E402

HAS_TEXTUAL = importlib.util.find_spec("textual") is not None
if HAS_TEXTUAL:
    from textual.widgets import DataTable, Static

    from tui.app import CompanyApp
    from tui.screens.projects import ProjectsView, RemoveScreen
    from tui.screens.setup import NoticeScreen

# Wide enough for a macOS $TMPDIR path (/var/folders/.../T/tmpXXXX/name, ~75
# chars) in the path column: at 100 columns it was cut with an ellipsis and
# these tests failed on any machine whose temp dir is long.
WIDE = (200, 24)


class Scratch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.recents = recent.Recents(self.tmp / "home" / "recent.json")

    def repo(self, name, onboarded=True) -> Path:
        path = self.tmp / name
        (path / ".company" / "events" if onboarded else path).mkdir(parents=True)
        return path


class TheList(Scratch):
    def test_an_absent_file_is_an_empty_list_with_nothing_to_report(self):
        self.assertEqual(self.recents.read(), [])
        self.assertEqual(self.recents.problem, "")

    def test_added_most_recent_first_and_a_repeat_moves_to_the_front(self):
        a, b, c = (self.repo(n) for n in "abc")
        for path in (a, b, c, a):
            self.recents.add(path)
        self.assertEqual(self.recents.read(), [str(a), str(c), str(b)])

    def test_bump_false_only_adds_what_is_missing(self):
        a, b = self.repo("a"), self.repo("b")
        self.recents.add(a)
        self.recents.add(b)
        self.recents.add(a, bump=False)
        self.assertEqual(self.recents.read(), [str(b), str(a)])
        self.recents.add(self.repo("c"), bump=False)
        self.assertEqual(self.recents.read()[0], str(self.tmp / "c"))

    def test_a_path_is_stored_resolved(self):
        a = self.repo("a")
        self.recents.add(a / ".." / "a")
        self.assertEqual(self.recents.read(), [str(a)])

    def test_capped_at_ten_dropping_the_oldest(self):
        repos = [self.repo(f"r{i}") for i in range(recent.MAX + 3)]
        for path in repos:
            self.recents.add(path)
        self.assertEqual(self.recents.read(), [str(p) for p in reversed(repos[3:])])
        self.assertEqual(len(json.loads(self.recents.path.read_text())["projects"]), recent.MAX)

    def test_an_oversized_file_is_read_capped(self):
        self.recents.path.parent.mkdir()
        self.recents.path.write_text(json.dumps({"projects": [f"/p{i}" for i in range(30)]}))
        self.assertEqual(len(self.recents.read()), recent.MAX)

    def test_the_file_is_written_0600_even_over_a_looser_one(self):
        self.recents.add(self.repo("a"))
        self.assertEqual(stat.S_IMODE(self.recents.path.stat().st_mode), 0o600)
        self.recents.path.chmod(0o644)
        self.recents.add(self.repo("b"))
        self.assertEqual(stat.S_IMODE(self.recents.path.stat().st_mode), 0o600)

    def test_home_is_the_machines_unless_a_path_is_given(self):
        with mock.patch.dict(os.environ, {"COMPANY_HOME": str(self.tmp / "h")}):
            self.assertEqual(recent.Recents().path, self.tmp / "h" / "recent.json")

    def test_a_missing_folder_is_kept_and_described_as_missing(self):
        gone = self.repo("gone")
        bare = self.repo("bare", onboarded=False)
        ok = self.repo("ok")
        for path in (gone, bare, ok):
            self.recents.add(path)
        (gone / ".company" / "events").rmdir()
        (gone / ".company").rmdir()
        gone.rmdir()
        shown = {e["name"]: (e["onboarded"], e["missing"]) for e in self.recents.entries()}
        self.assertEqual(shown, {"gone": (False, True), "bare": (False, True),
                                 "ok": (True, False)})
        self.assertEqual(len(self.recents.read()), 3)  # nothing removed unasked

    def test_remove_takes_off_only_that_entry(self):
        a, b = self.repo("a"), self.repo("b")
        self.recents.add(a)
        self.recents.add(b)
        self.recents.remove(str(a))
        self.recents.remove("/never/there")
        self.assertEqual(self.recents.read(), [str(b)])

    def test_a_corrupt_file_reads_empty_is_reported_and_set_aside_on_write(self):
        for text in ("{not json", "[]", '{"projects": "x"}', '{"projects": [1]}',
                     '{"projects": [""]}'):
            with self.subTest(text):
                self.recents.path.parent.mkdir(exist_ok=True)
                self.recents.path.write_text(text)
                self.assertEqual(self.recents.read(), [])
                self.assertIn("cannot read", self.recents.problem)
                self.assertIn(str(self.recents.path), self.recents.problem)
        self.recents.path.write_bytes(b"\xff\xfe")  # not UTF-8
        self.assertEqual(self.recents.read(), [])
        self.recents.add(self.repo("a"))
        self.assertEqual(self.recents.read(), [str(self.tmp / "a")])
        self.assertEqual(self.recents.problem, "")
        self.assertIn("set aside as recent.json.bad", self.recents.note)
        self.assertEqual(self.recents.path.with_name("recent.json.bad").read_bytes(), b"\xff\xfe")

    @unittest.skipIf(os.geteuid() == 0, "root reads anything")
    def test_an_unreadable_file_reads_empty_and_is_reported(self):
        self.recents.add(self.repo("a"))
        self.recents.path.chmod(0)
        self.addCleanup(self.recents.path.chmod, 0o600)
        self.assertEqual(self.recents.read(), [])
        self.assertIn("PermissionError", self.recents.problem)


class Switching(Scratch):
    def test_use_changes_the_cwd_and_the_company_root_of_every_child(self):
        a, b = self.repo("a"), self.repo("b")
        calls = []

        def run(cmd, **kw):
            calls.append(kw)
            return subprocess.CompletedProcess(cmd, 0, "{}", "")

        company = backend.CompanyCLI(a, run=run, recents=self.recents)
        company.status()
        self.assertNotIn("env", calls[-1])  # until a switch: as started
        company.use(b)
        company.status()
        company.execute(["onboard"])
        company.attach(["pm"])
        self.assertEqual(len(calls), 4)
        for kw in calls[1:]:
            self.assertEqual(kw["cwd"], b)
            self.assertEqual(kw["env"]["COMPANY_ROOT"], str(b / ".company"))
            self.assertEqual(kw["env"]["PATH"], os.environ["PATH"])

    def test_use_resolves_and_refuses_what_is_not_a_directory(self):
        a = self.repo("a")
        company = backend.CompanyCLI(a, run=mock.Mock(), recents=self.recents)
        for bad in (self.tmp / "nope", a / ".company" / "x"):
            with self.assertRaises(NotADirectoryError):
                company.use(bad)
        (self.tmp / "file").write_text("x")
        with self.assertRaises(NotADirectoryError):
            company.use(self.tmp / "file")
        self.assertEqual((company.cwd, company._env), (a, {}))  # nothing changed
        company.use(a / ".." / "a")
        self.assertEqual(company.cwd, a)

    def test_the_repo_root_follows_the_switch(self):
        a, b = self.repo("a"), self.repo("b", onboarded=False)
        company = backend.CompanyCLI(a, run=mock.Mock(), recents=self.recents)
        self.assertEqual(company.repo_root(), a)
        company.use(b)
        self.assertIsNone(company.repo_root())


class Fake:
    """The backend's surface the app uses, over a real Recents."""

    def __init__(self, cwd, recents):
        self.cwd, self.recents, self.used = cwd, recents, []

    def use(self, path):
        if not Path(path).is_dir():
            raise NotADirectoryError(f"{path} is not a directory")
        self.cwd = Path(path).resolve()
        self.used.append(self.cwd)

    def repo_root(self):
        return recent.repo_root(self.cwd)

    def engine(self):
        return {"engine": "opencode", "cwd": str(self.cwd)}

    def status(self):
        return {"tasks": [{"id": f"T-{Path(self.cwd).name}", "status": "TODO"}]}

    def escalations(self, which="open"):
        return {"escalations": []}

    def harnesses(self):
        return {"default": "claude", "roles": {}, "harnesses": {}, "problems": [],
                "providers": {"default": "native", "roles": {}, "providers": {}}}

    def costs(self):
        return {}

    def metrics(self):
        return {}


async def settle(pilot):
    for _ in range(3):
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()
    await pilot.pause()


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class TheScreen(Scratch, unittest.IsolatedAsyncioTestCase):
    @contextlib.asynccontextmanager
    async def running(self, cwd, *repos):
        for path in repos:
            self.recents.add(path)
        fake = Fake(cwd, self.recents)
        async with CompanyApp(fake, refresh_s=3600).run_test(size=WIDE) as pilot:
            await settle(pilot)
            yield pilot, fake

    @staticmethod
    def rows(pilot):
        table = pilot.app.screen_stack[0].query_one("#screen-projects").query_one(DataTable)
        return [[str(c) for c in table.get_row_at(i)] for i in range(table.row_count)]

    @staticmethod
    def current(pilot):
        return pilot.app.query_one("#sidebar").highlighted

    def shown(self, pilot):
        return pilot.app.found[self.current(pilot)]["key"]

    async def test_opens_on_the_command_center_with_two_onboarded_repos(self):
        here, other = self.repo("here"), self.repo("other")
        async with self.running(here, other) as (pilot, _):
            self.assertEqual(self.shown(pilot), "command_center")

    async def test_opens_on_status_inside_the_only_onboarded_repo(self):
        here, bare = self.repo("here"), self.repo("bare", onboarded=False)
        async with self.running(here, bare) as (pilot, _):
            self.assertEqual(self.shown(pilot), "status")

    async def test_opens_on_projects_outside_one_when_there_are_recents(self):
        outside, other = self.repo("outside", onboarded=False), self.repo("other")
        async with self.running(outside, other) as (pilot, _):
            self.assertEqual(self.shown(pilot), "projects")
            self.assertEqual(pilot.app.screen_stack[0].query_one("ContentSwitcher").current,
                             "screen-projects")
            self.assertEqual(self.rows(pilot)[0][1:], ["other", str(other), "yes"])

    async def test_opens_on_status_outside_one_with_no_recents(self):
        async with self.running(self.repo("outside", onboarded=False)) as (pilot, _):
            self.assertEqual(self.shown(pilot), "status")
            self.assertEqual(self.recents.read(), [])  # not onboarded: not added

    async def test_a_backend_with_no_recents_opens_on_status(self):
        fake = Fake(self.repo("o", onboarded=False), None)
        del fake.recents
        async with CompanyApp(fake, refresh_s=3600).run_test(size=WIDE) as pilot:
            await settle(pilot)
            self.assertEqual(self.shown(pilot), "status")

    async def test_opening_in_an_onboarded_repo_adds_it_first(self):
        here, other = self.repo("here"), self.repo("other")
        (here / "sub").mkdir()
        async with self.running(here / "sub", other) as (pilot, _):
            self.assertEqual(self.recents.read(), [str(here), str(other)])

    async def test_onboarding_from_inside_adds_it_on_the_next_refresh(self):
        outside, other = self.repo("outside", onboarded=False), self.repo("other")
        async with self.running(outside, other) as (pilot, _):
            self.assertEqual(self.recents.read(), [str(other)])
            (outside / ".company" / "events").mkdir(parents=True)
            pilot.app.refresh_all()
            await settle(pilot)
            self.assertEqual(self.recents.read(), [str(outside), str(other)])

    async def test_P_opens_the_screen_and_lists_name_path_onboarded_and_current(self):
        here, other = self.repo("here"), self.repo("other")
        bare = self.repo("bare", onboarded=False)
        async with self.running(here, bare, other) as (pilot, _):
            self.assertEqual(self.shown(pilot), "command_center")
            await pilot.press("P")
            await settle(pilot)
            self.assertEqual(self.shown(pilot), "projects")
            by_name = {r[1]: r for r in self.rows(pilot)}
            self.assertEqual(by_name["here"], ["▶", "here", str(here), "yes"])
            self.assertEqual(by_name["other"], ["", "other", str(other), "yes"])
            self.assertEqual(by_name["bare"], ["", "bare", str(bare), "missing"])

    async def test_missing_rows_are_greyed(self):
        here, gone = self.repo("here"), self.repo("gone")
        async with self.running(here, gone) as (pilot, _):
            (gone / ".company" / "events").rmdir()
            (gone / ".company").rmdir()
            gone.rmdir()
            await pilot.press("P")
            await settle(pilot)
            table = pilot.app.screen_stack[0].query_one("#screen-projects").query_one(DataTable)
            styles = {str(table.get_row_at(i)[1]): table.get_row_at(i)[1].style
                      for i in range(table.row_count)}
            self.assertEqual(str(styles["gone"]), "dim")
            self.assertEqual(str(styles["here"]), "")

    async def test_enter_switches_the_repo_and_every_screen_reloads(self):
        here, other = self.repo("here"), self.repo("other")
        async with self.running(here, other) as (pilot, fake):
            self.assertIn("T-here", self.status_ids(pilot))
            await pilot.press("P")
            await settle(pilot)
            pilot.app.screen_stack[0].query_one("#screen-projects").query_one(DataTable) \
                .move_cursor(row=[r[1] for r in self.rows(pilot)].index("other"))
            await pilot.press("enter")
            await settle(pilot)
            self.assertEqual(fake.used, [other])
            self.assertEqual(self.shown(pilot), "status")
            self.assertEqual(self.status_ids(pilot), ["T-other"])
            self.assertIn(str(other), str(pilot.app.query_one("#header").render()))
            self.assertEqual(self.recents.read()[0], str(other))  # moved to the front

    def status_ids(self, pilot):
        table = pilot.app.screen_stack[0].query_one("#screen-status").query_one(DataTable)
        return [str(table.get_row_at(i)[0]) for i in range(table.row_count)]

    async def test_switching_to_a_folder_that_has_gone_says_so_and_stays_put(self):
        here, gone = self.repo("here"), self.repo("gone")
        async with self.running(here, gone) as (pilot, fake):
            (gone / ".company" / "events").rmdir()
            (gone / ".company").rmdir()
            gone.rmdir()
            await pilot.press("P")
            await settle(pilot)
            self.assertIsNone(pilot.app.screen_stack[0].query_one("#screen-projects")
                              .open_row(str(gone)))
            await settle(pilot)
            self.assertIsInstance(pilot.app.screen, NoticeScreen)
            self.assertIn("is not a directory", str(pilot.app.screen.query_one("#notice-text")
                                                    .render()))
            self.assertEqual((fake.used, fake.cwd), ([], here))
            self.assertEqual(len(self.recents.read()), 2)

    async def test_x_removes_a_dead_entry_only_after_confirming(self):
        here, gone = self.repo("here"), self.repo("gone")
        async with self.running(here, gone) as (pilot, _):
            (gone / ".company" / "events").rmdir()
            (gone / ".company").rmdir()
            gone.rmdir()
            await pilot.press("P")
            await settle(pilot)
            table = pilot.app.screen_stack[0].query_one("#screen-projects").query_one(DataTable)
            table.move_cursor(row=[r[1] for r in self.rows(pilot)].index("gone"))
            await pilot.press("x")
            await settle(pilot)
            self.assertIsInstance(pilot.app.screen, RemoveScreen)
            await pilot.click("#cancel")
            await settle(pilot)
            self.assertEqual(len(self.recents.read()), 2)
            await pilot.press("x")
            await settle(pilot)
            await pilot.click("#confirm")
            await settle(pilot)
            self.assertEqual(self.recents.read(), [str(here)])
            self.assertEqual([r[1] for r in self.rows(pilot)], ["here"])

    async def test_the_current_repo_cannot_be_removed(self):
        here, other = self.repo("here"), self.repo("other")
        async with self.running(here, other) as (pilot, _):
            await pilot.press("P")
            await settle(pilot)
            table = pilot.app.screen_stack[0].query_one("#screen-projects").query_one(DataTable)
            table.move_cursor(row=[r[1] for r in self.rows(pilot)].index("here"))
            await pilot.press("x")
            await settle(pilot)
            self.assertIsInstance(pilot.app.screen, NoticeScreen)
            self.assertEqual(len(self.recents.read()), 2)

    async def test_a_corrupt_file_is_reported_on_the_screen_and_the_app_stays_up(self):
        outside = self.repo("outside", onboarded=False)
        self.recents.path.parent.mkdir()
        self.recents.path.write_text("{oops")
        async with self.running(outside) as (pilot, _):
            await pilot.press("P")
            await settle(pilot)
            summary = str(pilot.app.screen_stack[0].query_one("#screen-projects .summary",
                                                              Static).render())
            self.assertIn("cannot read", summary)
            self.assertEqual(self.rows(pilot), [])
            self.assertTrue(pilot.app.is_running)

    async def test_control_characters_in_a_stored_path_are_shown_escaped(self):
        here = self.repo("here")
        evil = "/tmp/\x1b[31mred\x07"
        self.recents.path.parent.mkdir()
        self.recents.path.write_text(json.dumps({"projects": [evil]}))
        async with self.running(here) as (pilot, _):
            await pilot.press("P")
            await settle(pilot)
            for row in self.rows(pilot):
                for cell in row:
                    self.assertNotRegex(cell, r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
            self.assertTrue(any("\\x1b" in cell for row in self.rows(pilot) for cell in row))

    async def test_p_still_starts_the_pm_and_P_is_in_the_footer(self):
        here = self.repo("here")
        async with self.running(here) as (pilot, _):
            bindings = pilot.app.active_bindings
            self.assertEqual((bindings["P"].binding.description, bindings["P"].binding.show),
                             ("Projects", True))
            self.assertEqual(bindings["p"].binding.description, "Start PM")


if __name__ == "__main__":
    unittest.main()
