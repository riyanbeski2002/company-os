"""TC-02: the TUI shell and its Status and Escalations screens, driven through
textual's Pilot against a fake backend: nothing here runs the CLI. The app is
given its screen list, so other screens being added to tui/screens changes
nothing here.

Skipped only where textual is not importable. To really run them:
    <machine home>/tui-venv/bin/python -m unittest -v tests/test_tui_app.py
"""

import ast
import asyncio
import collections
import shlex
import sys
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

try:
    import textual
except ImportError:
    textual = None

if textual:
    from textual.widgets import ContentSwitcher, DataTable, Input, OptionList, Static

    from tui import app as tui_app
    from tui import screens
    from tui.backend import CLIError, CompanyCLI
    from tui.screens import command_center, escalations, status

SKIP = "textual is not importable: run under <machine home>/tui-venv"
SIZE = (80, 24)


def engine_payload(name, provider, eligibility, gateway=None):
    """`engine status --json`, every field verbs/engine.py gather() prints."""
    return {
        "engine": name, "binary": f"/usr/local/bin/{name}", "version": "1.2.3",
        # What gather() prints for a launchable engine too.
        "launchable": True, "reasons": ["not in harness.yaml"],
        "guards": "claude-plugin",
        "sandbox": {"mode": "outer", "platform": "darwin", "network_confined": False},
        "provider": provider,
        "terms_ack": {"date": "2026-01-01", "license_name": "PolyForm Noncommercial 1.0.0"},
        "freellmapi": gateway,
        "eligibility": eligibility,
    }


NATIVE = engine_payload(
    "claude", {"name": "native", "trust": "first_party", "key_set": None},
    "native login: no provider eligibility check")
# What the real verb prints for a free_tier provider: no free_tier field.
FREE = engine_payload(
    "opencode", {"name": "freellmapi", "trust": "third_party", "key_set": True},
    "free-tier consent for this repo: not given: run `company consent free-tier`",
    {"url": "http://127.0.0.1:3001", "ok": True, "error": None, "models": 3})
READS = ("status", "escalations", "engine")


def task(ident, state, **more):
    return {"id": ident, "title": f"Title of {ident}", "status": state,
            "owner": f"owner-{ident}", "gates": ["review", "qa", "security"],
            "evidence": {}, **more}


def status_data():
    """`status --json`, every field cli.py cmd_status prints."""
    return {
        "project": None,
        "progress": "42%",
        "progress_pct": 42,
        "tasks": [
            task("T-1", "IN_PROGRESS", acceptance_criteria=["it works"]),
            task("T-2", "REVIEW", gates_failed={"qa": {"actor": "qa-1", "findings": []}},
                 evidence={"review": "REVIEW_PASSED by r", "review_sig": {"mac": "SECRETMAC"},
                           "security_waiver": {"signed": True, "approved_by": "riyan"}}),
            task("T-3", "MERGED")],
        "escalations": list(OPEN),
        "stalled": {"T-1": "worker is gone"},
        "early_warning": {"T-2": "no event in 30h"},
        "branch_moved_after_ready": {},
        # TD-01's additions (running workers, last event): the Command Center's
        "running_workers": [],
        "last_activity": "2026-01-01T00:00:00Z",
    }


def escalation(ident, **more):
    return {"id": ident, "kind": "decision", "need": f"Pick one for {ident}", "task": "T-1",
            "status": "open", "blocking": False, "raised_at": "2026-01-01T00:00:00Z",
            "raised_by": "company-pm", **more}


OPEN = [escalation("ESC-001", blocking=True, options=["option alpha", "option beta"],
                   commands=["company consent free-tier"], detail="some context"),
        escalation("ESC-002", kind="approval")]
DONE = escalation("ESC-000", status="resolved", resolution="went with beta",
                  resolved_by="riyan")


if textual:
    class Fake(CompanyCLI):
        """The real action builders; reads and execute() are canned. An
        exception stored as an answer is raised."""

        def __init__(self, engine=NATIVE):
            super().__init__("/repo/demo", run=self._never)
            self.answers = {"status": status_data(), "engine": engine,
                            "open": {"escalations": list(OPEN)},
                            "all": {"escalations": [DONE, *OPEN]}}
            self.reads = []  # every read answered, whoever asked
            self.screen_reads = collections.Counter()  # (screen key, read): started
            self.executed = []
            self.result = {"exit_code": 0, "stdout": "{}", "stderr": ""}
            self.gate: threading.Event | None = None  # holds status() until set

        @staticmethod
        def _never(*a, **kw):
            raise AssertionError("the fake backend must not start a process")

        def _answer(self, name):
            self.reads.append(name)
            value = self.answers[name]
            if isinstance(value, Exception):
                raise value
            return value

        def status(self):
            if self.gate:
                self.gate.wait(10)
            return self._answer("status")

        def escalations(self, which="open"):
            return self._answer(which)

        def engine(self):
            return self._answer("engine")

        def execute(self, argv):
            self.executed.append(argv)
            return self.result


    class ScreenHandle:
        """One screen's handle on the fake: its reads are counted under the
        screen's key; everything else is the fake's own."""

        def __init__(self, fake, key):
            self.fake, self.key = fake, key

        def __getattr__(self, name):
            value = getattr(self.fake, name)
            if name not in READS:
                return value

            def read(*args):
                self.fake.screen_reads[self.key, name] += 1
                return value(*args)

            return read

    # The screens under test, in discovery (module name) order.
    SHELL_SCREENS = (escalations.SCREEN, status.SCREEN)
    # A second screen reading status, as another screen on the app may.
    PEER = {"key": "peer", "title": "Peer", "factory": status.StatusView}

    def make_app(backend, refresh_s=3600, found=SHELL_SCREENS):
        """CompanyApp hosting exactly `found`, whatever tui/screens holds."""
        def counted(screen):
            return {**screen, "factory": lambda fake: screen["factory"](
                ScreenHandle(fake, screen["key"]))}

        with mock.patch.object(tui_app.screens, "discover",
                               return_value=[counted(s) for s in found]):
            return tui_app.CompanyApp(backend, refresh_s)


def text_of(widget) -> str:
    return str(widget.render())


@unittest.skipIf(textual is None, SKIP)
class AppTest(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    async def settle(pilot):
        for _ in range(3):
            await pilot.pause()
            await pilot.app.workers.wait_for_complete()
        await pilot.pause()

    async def start(self, backend=None, refresh_s=3600, size=SIZE, found=None):
        backend = backend or Fake()
        app = make_app(backend, refresh_s, found or SHELL_SCREENS)
        context = app.run_test(size=size)
        pilot = await context.__aenter__()
        self.addAsyncCleanup(context.__aexit__, None, None, None)
        await self.settle(pilot)
        return backend, app, pilot

    async def press(self, pilot, *keys):
        await pilot.press(*keys)
        await self.settle(pilot)

    @staticmethod
    def view(app, key):
        return app.screen_stack[0].query_one(f"#screen-{key}")

    def part(self, app, key, selector) -> str:
        widget = self.view(app, key).query_one(selector, Static)
        return text_of(widget) if widget.display else ""

    def rows(self, app, key) -> list[list[str]]:
        table = self.view(app, key).query_one(DataTable)
        return [[str(c) for c in table.get_row_at(i)] for i in range(table.row_count)]

    def painted(self, app) -> str:
        """The terminal's text, as drawn."""
        return "\n".join("".join(s.text for s in strip)
                         for strip in app.screen._compositor.render_strips())


class Shell(AppTest):
    async def test_boots_with_header_sidebar_and_status_at_80x24(self):
        _, app, _ = await self.start()
        shown = self.painted(app)
        for expected in ("repo: /repo/demo", "engine: claude · sandbox: outer",
                         "▶ 1 Status", "2 Escalations", "Progress: 42%", "T-1", "STALLED",
                         "IN_PROGRESS", "Quit"):
            self.assertIn(expected, shown)
        self.assertEqual(app.query_one(ContentSwitcher).current, "screen-status")
        self.assertIsInstance(app.focused, DataTable)

    async def test_registry_finds_both_screens(self):
        found = {s["key"]: s["factory"] for s in screens.discover()}
        self.assertIs(found["status"], status.StatusView)
        self.assertIs(found["escalations"], escalations.EscalationsView)
        self.assertIs(found["command_center"], command_center.CommandCenterView)

    async def test_number_keys_and_sidebar_switch_screens(self):
        _, app, pilot = await self.start()
        await self.press(pilot, "2")
        self.assertEqual(app.query_one(ContentSwitcher).current, "screen-escalations")
        self.assertIn("▶ 2 Escalations", self.painted(app))
        self.assertIs(app.focused, self.view(app, "escalations").query_one(DataTable))
        await self.press(pilot, "9")  # no such screen
        self.assertEqual(app.query_one(ContentSwitcher).current, "screen-escalations")
        sidebar = app.query_one(OptionList)
        sidebar.focus()
        await self.press(pilot, "up", "enter")
        self.assertEqual(app.query_one(ContentSwitcher).current, "screen-status")
        self.assertIs(app.focused, self.view(app, "status").query_one(DataTable))

    async def test_number_keys_do_nothing_under_a_dialog(self):
        _, app, pilot = await self.start()
        await self.press(pilot, "enter", "2")
        self.assertIsInstance(app.screen, status.DetailScreen)
        await self.press(pilot, "escape")
        self.assertEqual(app.query_one(ContentSwitcher).current, "screen-status")

    async def test_main_runs_the_app_with_the_backend_and_interval(self):
        backend = Fake()
        with mock.patch.object(tui_app.CompanyApp, "run", autospec=True) as run:
            tui_app.main(backend, 7.5)
        app = run.call_args.args[0]
        self.assertEqual((app.backend, app.refresh_s), (backend, 7.5))

    async def test_q_quits(self):
        _, app, pilot = await self.start()
        await pilot.press("q")
        await pilot.pause()
        self.assertFalse(app.is_running)

    async def test_banner_only_for_a_free_tier_provider(self):
        for engine, free in ((NATIVE, False), (FREE, True),
                             ({**NATIVE, "provider": {**NATIVE["provider"],
                                                      "free_tier": True}}, True),
                             ({**NATIVE, "eligibility": "classification INTERNAL versus "
                               "provider ceiling PUBLIC: ABOVE the ceiling"}, False)):
            with self.subTest(engine=engine):
                _, app, _ = await self.start(Fake(engine))
                self.assertEqual(app.query_one("#banner").display, free)
                self.assertEqual(tui_app.BANNER in self.painted(app), free)

    async def test_banner_persists_across_screens_and_a_failed_read(self):
        backend, app, pilot = await self.start(Fake(FREE))
        backend.answers["engine"] = CLIError(5, "engine broke")
        app.refresh_all()
        await self.press(pilot, "2")
        shown = self.painted(app)
        self.assertIn(tui_app.BANNER, shown)
        self.assertIn("ERROR: company exited 5: engine broke", shown)
        self.assertIn("engine: opencode", shown)
        backend.answers["engine"] = NATIVE
        app.refresh_all()
        await self.settle(pilot)
        self.assertNotIn(tui_app.BANNER, self.painted(app))
        self.assertNotIn("engine broke", self.painted(app))

    async def test_free_tier_wording_matches_the_engine_verb(self):
        source = (ROOT / "tools" / "company" / "verbs" / "engine.py").read_text("utf-8")
        self.assertIn(f'"{tui_app.FREE_TIER_ELIGIBILITY}: ', source)

    async def test_fakes_have_the_shape_the_verbs_print(self):
        def printed(source, function):
            """The dict literals `function` returns or emits, as dicts of ast."""
            tree = ast.parse((ROOT / "tools" / "company" / source).read_text("utf-8"))
            body = next(n for n in ast.walk(tree)
                        if isinstance(n, ast.FunctionDef) and n.name == function)
            found = [n.value for n in ast.walk(body) if isinstance(n, ast.Return)]
            found += [n.args[0] for n in ast.walk(body) if isinstance(n, ast.Call)
                      and getattr(n.func, "id", None) == "emit"]
            return [keyed(n) for n in found if isinstance(n, ast.Dict)]

        def keyed(node):
            return {k.value: v for k, v in zip(node.keys, node.values)}

        [engine] = printed("verbs/engine.py", "gather")
        for fake in (NATIVE, FREE):
            self.assertEqual(set(fake), set(engine))
            for name in ("sandbox", "provider", "terms_ack"):
                self.assertEqual(set(fake[name]), set(keyed(engine[name])), name)
        # The healthy answer: the longer of _gateway's two.
        gateway = max(printed("verbs/engine.py", "_gateway"), key=len)
        self.assertEqual(set(FREE["freellmapi"]), set(gateway))
        [shown] = printed("cli.py", "cmd_status")
        # The two keys TD-01 added to `status --json` may not be in this tree yet.
        added = {"running_workers", "last_activity"}
        self.assertEqual(set(status_data()) - added, set(shown) - added)
        self.assertLessEqual(set(shown) & added, set(status_data()))

    async def test_cli_error_renders_inline_and_recovers(self):
        backend = Fake()
        good = backend.answers["status"]
        backend.answers["status"] = CLIError(3, "boom [/not-markup]")
        _, app, pilot = await self.start(backend)
        self.assertEqual(self.part(app, "status", ".error"),
                         "ERROR: company exited 3: boom [/not-markup] (no data)")
        self.assertIn("ERROR: company exited 3", self.painted(app))
        await self.press(pilot, "2")  # the other screen is unaffected
        self.assertEqual(len(self.rows(app, "escalations")), 2)
        self.assertEqual(self.part(app, "escalations", ".error"), "")
        backend.answers["status"] = good
        await self.press(pilot, "1")
        self.assertEqual(self.part(app, "status", ".error"), "")
        self.assertEqual(len(self.rows(app, "status")), 3)
        backend.answers["status"] = CLIError(1, "later")
        app.refresh_all()
        await self.settle(pilot)
        self.assertIn("showing the last successful read", self.part(app, "status", ".error"))
        self.assertEqual(len(self.rows(app, "status")), 3)

    async def test_an_unexpected_exception_does_not_crash(self):
        backend = Fake()
        good = dict(backend.answers)
        backend.answers.update(status=RuntimeError("odd"), open=KeyError("binary"),
                               engine=RuntimeError("worse"))
        _, app, pilot = await self.start(backend)
        self.assertTrue(app.is_running)
        self.assertIn("ERROR: odd", self.part(app, "status", ".error"))
        shown = self.painted(app)
        self.assertIn("engine: unavailable", shown)
        self.assertIn("ERROR: worse", shown)
        await self.press(pilot, "2")
        self.assertIn("ERROR: 'binary'", self.part(app, "escalations", ".error"))
        app.refresh_all()  # nor on a later read
        await self.settle(pilot)
        self.assertTrue(app.is_running)
        backend.answers.update(good)
        app.refresh_all()
        await self.press(pilot, "1")
        self.assertEqual(self.part(app, "status", ".error"), "")
        self.assertEqual(len(self.rows(app, "status")), 3)
        self.assertIn("engine: claude", self.painted(app))

    async def test_an_engine_read_finishing_after_teardown_touches_no_widget(self):
        # W-75: the read's thread can finish just as the app closes; the worker
        # then resumed on a torn-down screen (NoMatches / IndexError) and the
        # run failed at random. It must leave quietly instead.
        app = make_app(Fake())
        async with app.run_test(size=SIZE) as pilot:
            await self.settle(pilot)
        self.assertFalse(app.is_running)
        app._reading_engine = True
        await app._load_engine()  # raises on a closed app unless it exits early
        self.assertFalse(app._reading_engine)

    async def test_a_slow_read_neither_blocks_the_ui_nor_doubles(self):
        backend = Fake()
        backend.gate = threading.Event()
        self.addCleanup(backend.gate.set)
        app = make_app(backend, found=(*SHELL_SCREENS, PEER))
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            self.assertIn("Loading…", self.part(app, "status", ".state"))
            for _ in range(3):
                app.refresh_all()
            await pilot.press("2")
            await pilot.pause()
            self.assertEqual(app.query_one(ContentSwitcher).current, "screen-escalations")
            self.assertNotIn("status", backend.reads)  # none has answered yet
            backend.gate.set()
            await self.settle(pilot)
            self.assertEqual(backend.screen_reads["status", "status"], 1)
            self.assertEqual(backend.screen_reads["peer", "status"], 1)
            self.assertEqual(len(self.rows(app, "status")), 3)

    async def test_refreshes_on_the_interval_only_what_is_on_show(self):
        backend, _, pilot = await self.start(refresh_s=0.1, found=(*SHELL_SCREENS, PEER))
        before = backend.screen_reads.copy()
        engine_reads = backend.reads.count("engine")
        for _ in range(100):
            await asyncio.sleep(0.05)
            await pilot.pause()
            if backend.screen_reads["status", "status"] >= before["status", "status"] + 2:
                break
        self.assertGreaterEqual(backend.screen_reads["status", "status"],
                                before["status", "status"] + 2)
        self.assertGreater(backend.reads.count("engine"), engine_reads)
        for hidden in (("escalations", "escalations"), ("peer", "status")):
            self.assertEqual(backend.screen_reads[hidden], before[hidden], hidden)


class Legibility(AppTest):
    def unreadable(self, app) -> list[str]:
        """Words drawn in the terminal's own text colour on a background that is
        not its own: dark on dark, or light on light, on one kind of terminal."""
        own = (None, "default")
        found = []
        for strip in app.screen._compositor.render_strips():
            for segment in strip:
                style = segment.style
                if style and any(c.isalnum() for c in segment.text):
                    fg = style.color.name if style.color else None
                    bg = style.bgcolor.name if style.bgcolor else None
                    if (fg in own) != (bg in own):
                        if fg in own:
                            found.append(f"{segment.text!r} on {bg}")
        return found

    async def test_text_keeps_the_terminals_colours_even_under_the_mouse(self):
        _, app, pilot = await self.start(Fake(FREE))
        self.assertTrue(app.current_theme.ansi)
        self.assertEqual(self.unreadable(app), [])
        for target, offset in ((DataTable, (3, 2)), ("#sidebar", (4, 1)),
                               ("FooterKey", (1, 0))):
            await pilot.hover(target, offset=offset)
            await pilot.pause()
            self.assertEqual(self.unreadable(app), [], target)
        await self.press(pilot, "slash", "r")
        self.assertEqual(self.unreadable(app), [])
        await self.press(pilot, "escape", "2", "r", "o", "k")
        self.assertEqual(self.unreadable(app), [])
        await self.press(pilot, "enter")
        for target in ("#cancel", "#confirm"):
            await pilot.hover(target)
            await pilot.pause()
            self.assertEqual(self.unreadable(app), [], target)


class Status(AppTest):
    async def test_rows_come_from_the_data_with_flags_in_text(self):
        _, app, _ = await self.start(size=(140, 30))
        self.assertEqual(self.rows(app, "status"), [
            ["T-1", "STALLED", "IN_PROGRESS", "R○ Q○ S○", "Title of T-1", "owner-T-1"],
            ["T-2", "EARLY", "REVIEW", "R✓ Q✗ S⊘", "Title of T-2", "owner-T-2"],
            ["T-3", "-", "MERGED", "R○ Q○ S○", "Title of T-3", "owner-T-3"]])
        self.assertIn("Progress: 42% · 3 tasks · 1 stalled · 1 early warning",
                      self.part(app, "status", ".summary"))

    async def test_enter_opens_the_fields(self):
        _, app, pilot = await self.start()
        await self.press(pilot, "down", "enter")
        self.assertIsInstance(app.screen, status.DetailScreen)
        body = app.screen.body
        for expected in ("id: T-2", "title: Title of T-2", "status: REVIEW", "owner: owner-T-2",
                         "EARLY: no event in 30h", "qa: failed", "review: passed",
                         "security: waived", "actor: qa-1"):
            self.assertIn(expected, body)
        self.assertNotIn("SECRETMAC", body)
        await self.press(pilot, "escape")
        self.assertNotIsInstance(app.screen, status.DetailScreen)

    async def test_slash_filters_by_status(self):
        _, app, pilot = await self.start()
        await self.press(pilot, "slash")
        self.assertIsInstance(app.focused, Input)
        await self.press(pilot, *"review", "enter")
        self.assertEqual([r[0] for r in self.rows(app, "status")], ["T-2"])
        self.assertIn("filter 'review': 1 shown", self.part(app, "status", ".summary"))
        self.assertIsInstance(app.focused, DataTable)
        await self.press(pilot, "escape")
        self.assertEqual(len(self.rows(app, "status")), 3)
        # Keys typed into the filter are text: no quit, no screen switch.
        await self.press(pilot, "slash", "q", "2")
        self.assertTrue(app.is_running)
        self.assertEqual(self.rows(app, "status"), [])
        self.assertIn("No task has a status containing 'q2'", self.part(app, "status", ".state"))
        await self.press(pilot, "escape")
        self.assertEqual(len(self.rows(app, "status")), 3)
        self.assertFalse(self.view(app, "status").query_one(Input).display)

    async def test_empty(self):
        backend = Fake()
        backend.answers["status"] = {"progress": "unknown", "tasks": []}
        _, app, pilot = await self.start(backend)
        self.assertEqual(self.part(app, "status", ".state"), "No tasks yet.")
        await self.press(pilot, "enter")
        self.assertTrue(app.is_running)

    async def test_refresh_keeps_the_selected_task(self):
        backend, app, pilot = await self.start()
        await self.press(pilot, "down")
        backend.answers["status"]["tasks"].insert(0, task("T-0", "NEW"))
        app.refresh_all()
        await self.settle(pilot)
        self.assertEqual(len(self.rows(app, "status")), 4)
        self.assertEqual(self.view(app, "status").selected_key(), "T-2")

    async def test_fast_typing_leaves_the_columns_painted_in_full(self):
        _, app, pilot = await self.start()
        await self.press(pilot, "slash", *"re")  # rebuilt twice before an idle
        self.assertRegex(self.painted(app), r"T-2 +EARLY +REVIEW +R✓ Q✗ S⊘ +Title of T-2")

    async def test_80_columns_keep_flag_status_gates_and_title_in_view(self):
        backend = Fake()
        backend.answers["status"] = {
            "tasks": [task("SECURITY-AUDIT-001", "IMPLEMENTATION_READY",
                           title="Rotate the signing key everywhere")],
            "stalled": {"SECURITY-AUDIT-001": "gone"}}
        _, app, pilot = await self.start(backend)
        self.assertRegex(self.painted(app),
                         r"SECURITY-AU… +STALLED +IMPL_READY +R○ Q○ S○ +Rotate the ")
        await self.press(pilot, "enter")  # nothing is lost: the detail is in full
        self.assertIn("status: IMPLEMENTATION_READY", app.screen.body)
        await self.press(pilot, "escape")
        backend.answers["status"]["stalled"] = {}
        app.refresh_all()
        await self.settle(pilot)  # with nothing flagged, Title gets the Flag column
        self.assertNotIn("Flag", self.painted(app))
        self.assertRegex(self.painted(app), r"IMPL_READY +R○ Q○ S○ +Rotate the signing")

    async def test_hostile_text_is_shown_not_interpreted(self):
        backend = Fake()
        backend.answers["status"] = {"tasks": [task(
            "T-9", "NEW", title="[/oops] \x1b[2J‮evil\nsecond", owner=None)]}
        _, app, pilot = await self.start(backend, size=(140, 30))
        row = self.rows(app, "status")[0]
        self.assertEqual(row[4], "[/oops] \\x1b[2J\\u202eevil second")
        self.assertEqual(row[5], "-")
        await self.press(pilot, "enter")
        self.assertNotIn("\x1b", app.screen.body)
        self.assertIn("[/oops]", self.painted(app))


class Escalations(AppTest):
    async def open_screen(self, backend=None, size=SIZE):
        backend, app, pilot = await self.start(backend, size=size)
        await self.press(pilot, "2")
        return backend, app, pilot

    async def to_confirm(self, backend=None, text="go with beta"):
        backend, app, pilot = await self.open_screen(backend)
        await self.press(pilot, "r")
        self.assertIsInstance(app.screen, escalations.ResolutionScreen)
        await self.press(pilot, *("space" if c == " " else c for c in text), "enter")
        self.assertIsInstance(app.screen, escalations.ConfirmScreen)
        return backend, app, pilot

    async def test_lists_open_escalations_and_a_shows_all(self):
        _, app, pilot = await self.open_screen()
        rows = self.rows(app, "escalations")
        self.assertEqual([r[0] for r in rows], ["ESC-001", "ESC-002"])
        self.assertEqual(rows[0][1], "decision")
        self.assertTrue(rows[0][2].startswith("BLOCKING Pick one"))
        self.assertEqual(rows[0][3], "T-1")
        self.assertRegex(rows[0][4], r"^\d+d$")
        shown = self.painted(app)  # all five columns fit 80 columns
        for expected in ("ESC-001", "approval", "BLOCKING", "T-1", "Age", rows[0][4]):
            self.assertIn(expected, shown)
        await self.press(pilot, "a")
        rows = self.rows(app, "escalations")
        self.assertEqual([r[0] for r in rows], ["ESC-000", "ESC-001", "ESC-002"])
        self.assertTrue(rows[0][2].startswith("RESOLVED "))
        self.assertIn("All escalations: 3 · 2 open", self.part(app, "escalations", ".summary"))
        await self.press(pilot, "a")
        self.assertEqual(len(self.rows(app, "escalations")), 2)

    async def test_long_task_ids_leave_age_in_view_at_80_columns(self):
        backend = Fake()
        backend.answers["open"] = {"escalations": [
            escalation(f"ESC-{n:03}", kind="human_action", task="SECURITY-AUDIT-001",
                       need="Decide what happens to the audit branch")
            for n in range(30)]}  # enough rows for a scrollbar
        _, app, _ = await self.open_screen(backend)
        self.assertRegex(self.painted(app),
                         r"ESC-000 +human_action +Decide what.*… +SECURITY-… +\d+d")

    async def test_age(self):
        now = datetime(2026, 1, 3, tzinfo=timezone.utc)
        for stamp, expected in (("2026-01-01T00:00:00Z", "2d"), ("2026-01-02T19:00:00Z", "5h"),
                                ("2026-01-02T23:55:00Z", "5m"), ("2026-01-02T23:59:30Z", "30s"),
                                (None, "?"), ("yesterday", "?")):
            self.assertEqual(escalations.age(stamp, now), expected)

    async def test_empty_and_error(self):
        backend = Fake()
        backend.answers["open"] = {"escalations": []}
        backend.answers["all"] = CLIError(2, "log unreadable")
        _, app, pilot = await self.open_screen(backend)
        self.assertEqual(self.part(app, "escalations", ".state"), "No open escalations.")
        await self.press(pilot, "r")
        self.assertEqual(self.part(app, "escalations", ".outcome"), "No escalation selected.")
        await self.press(pilot, "a")
        self.assertIn("company exited 2: log unreadable",
                      self.part(app, "escalations", ".error"))
        self.assertEqual(self.rows(app, "escalations"), [])

    async def test_enter_shows_options_and_commands(self):
        backend, app, pilot = await self.open_screen()
        await self.press(pilot, "enter")
        self.assertIsInstance(app.screen, escalations.EscalationDetail)
        for expected in ("1. option alpha", "2. option beta", "$ company consent free-tier",
                         "some context", "BLOCKING"):
            self.assertIn(expected, app.screen.body)
        await self.press(pilot, "r")  # answer it from the detail
        self.assertIsInstance(app.screen, escalations.ResolutionScreen)
        await self.press(pilot, "escape")
        self.assertEqual(len(app.screen_stack), 1)
        self.assertEqual(backend.executed, [])

    async def test_confirm_executes_the_exact_argv_once(self):
        for how in ("y", "button"):
            with self.subTest(how):
                backend, app, pilot = await self.to_confirm()
                argv = ["resolve", "ESC-001", "--resolution", "go with beta"]
                self.assertEqual(app.screen.command,
                                 "company resolve ESC-001 --resolution 'go with beta'")
                self.assertIn(app.screen.command, self.painted(app))
                self.assertEqual(backend.executed, [])
                reads = backend.screen_reads["escalations", "escalations"]
                if how == "y":
                    await self.press(pilot, "y")
                else:
                    await pilot.click("#confirm")
                    await self.settle(pilot)
                self.assertEqual(backend.executed, [argv])
                self.assertEqual(len(app.screen_stack), 1)
                self.assertEqual(self.part(app, "escalations", ".outcome"), "Resolved ESC-001.")
                self.assertGreater(backend.screen_reads["escalations", "escalations"], reads)

    async def test_every_way_of_cancelling_executes_nothing(self):
        # "enter": Cancel holds the focus, so a repeated Enter cancels.
        for key in ("n", "escape", "enter", "click"):
            with self.subTest(key):
                backend, app, pilot = await self.to_confirm()
                self.assertEqual(app.focused.id, "cancel")
                if key == "click":
                    await pilot.click("#cancel")
                    await self.settle(pilot)
                else:
                    await self.press(pilot, key)
                self.assertEqual(len(app.screen_stack), 1)
                self.assertEqual(backend.executed, [])

    async def test_quitting_at_the_confirmation_executes_nothing(self):
        backend, app, pilot = await self.to_confirm()
        await pilot.press("q")
        await pilot.pause()
        self.assertFalse(app.is_running)
        self.assertEqual(backend.executed, [])

    async def test_cancel_at_the_input_executes_nothing(self):
        backend, app, pilot = await self.open_screen()
        await self.press(pilot, "r", "x", "escape")
        self.assertEqual(len(app.screen_stack), 1)
        self.assertEqual(backend.executed, [])

    async def test_empty_or_unsafe_resolution_is_refused(self):
        backend, app, pilot = await self.open_screen()
        await self.press(pilot, "r", "space", "enter")
        self.assertIsInstance(app.screen, escalations.ResolutionScreen)
        self.assertIn("Type a resolution", text_of(app.screen.query_one(".error")))
        app.screen.query_one(Input).value = "ok‮reversed"
        await self.press(pilot, "enter")
        self.assertIsInstance(app.screen, escalations.ResolutionScreen)
        self.assertIn("Remove the control", text_of(app.screen.query_one(".error")))
        self.assertEqual(backend.executed, [])

    async def test_a_long_quoted_resolution_stays_exact_and_cancel_stays_visible(self):
        text = "it's [bold] $(rm -rf x); " * 40
        backend, app, pilot = await self.open_screen()
        await self.press(pilot, "r")
        app.screen.query_one(Input).value = text
        await self.press(pilot, "enter")
        self.assertEqual(shlex.split(app.screen.command),
                         ["company", "resolve", "ESC-001", "--resolution", text.strip()])
        shown = self.painted(app)
        self.assertIn("Cancel (n)", shown)
        self.assertIn("Run (y)", shown)
        await self.press(pilot, "y")
        self.assertEqual(backend.executed,
                         [["resolve", "ESC-001", "--resolution", text.strip()]])

    async def test_a_failed_resolve_is_shown_inline(self):
        backend = Fake()
        backend.result = {"exit_code": 1, "stdout": "", "stderr": "note\nno such escalation\n"}
        backend, app, pilot = await self.to_confirm(backend)
        await self.press(pilot, "y")
        self.assertEqual(self.part(app, "escalations", ".outcome"),
                         "ERROR: resolving ESC-001 failed (exit 1): no such escalation")
        self.assertTrue(app.is_running)

    async def test_a_resolve_that_raises_is_shown_inline(self):
        backend = Fake()
        backend, app, pilot = await self.to_confirm(backend)

        def explode(argv):
            raise OSError("no python")

        backend.execute = explode
        await self.press(pilot, "y")
        self.assertIn("ERROR: resolving ESC-001 failed: no python",
                      self.part(app, "escalations", ".outcome"))

    async def test_a_second_resolve_waits_for_the_first(self):
        backend, app, pilot = await self.to_confirm()
        release = threading.Event()
        self.addCleanup(release.set)
        run = backend.execute

        def slow(argv):
            release.wait(10)
            return run(argv)

        backend.execute = slow
        await pilot.press("y")
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        self.assertEqual(len(app.screen_stack), 1)
        self.assertIn("Still resolving ESC-001", self.part(app, "escalations", ".outcome"))
        await pilot.press("1")  # move on while it runs
        await pilot.pause()
        release.set()
        await self.settle(pilot)
        self.assertEqual(len(backend.executed), 1)
        # Finishing does not pull the keyboard back to the hidden screen.
        self.assertIs(app.focused, self.view(app, "status").query_one(DataTable))

    async def test_a_resolved_escalation_cannot_be_resolved_again(self):
        backend, app, pilot = await self.open_screen()
        await self.press(pilot, "a", "r")
        self.assertEqual(len(app.screen_stack), 1)
        self.assertEqual(self.part(app, "escalations", ".outcome"),
                         "ESC-000 is already resolved.")
        await self.press(pilot, "enter", "r")  # nor from its detail
        self.assertIsInstance(app.screen, escalations.EscalationDetail)
        self.assertEqual(backend.executed, [])


if __name__ == "__main__":
    unittest.main()
