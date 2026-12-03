"""TC2-02: the Start PM key (p) in the real app over a fake backend: it asks,
suspends the app, runs the PM with the user's terminal and resumes and
refreshes; a refusal or a failure is shown in a dialog and the app stays up.
Textual's headless driver cannot suspend, so suspend() is a recording stand-in.
Skipped only when textual is absent; run with the tui-venv's python when
python3 has none."""

import contextlib
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

HAS_TEXTUAL = importlib.util.find_spec("textual") is not None
if HAS_TEXTUAL:
    from textual.widgets import Static

    from tui.app import CompanyApp
    from tui.screens.setup import ConfirmScreen, NoticeScreen

ACTION = {"argv": ["pm"], "confirm_text": "Start the PM for /repo/demo on engine opencode."}
ENGINE = {"engine": "opencode", "launchable": True}


class Fake:
    """The backend's surface the app uses. `events` is what happened, in order."""

    cwd = "/repo/demo"

    def __init__(self, action=None, code=0, error=None):
        self.action, self.code, self.error = action or dict(ACTION), code, error
        self.events, self.engine_reads = [], 0

    def engine(self):
        self.engine_reads += 1
        return dict(ENGINE)

    def status(self):
        return {"tasks": []}

    def harnesses(self):
        return {"default": "claude", "roles": {}, "harnesses": {}, "problems": [],
                "providers": {"default": "native", "roles": {}, "providers": {}}}

    def escalations(self, which="open"):
        return {"escalations": []}

    def costs(self):
        return {}

    def metrics(self):
        return {}

    def start_pm(self):
        self.events.append("start_pm")
        return self.action

    def attach(self, argv):
        self.events.append(("attach", argv))
        if self.error:
            raise self.error
        return self.code

    def onboard(self):
        return {"argv": ["onboard", "--keep-engine"], "confirm_text": "Onboard /repo/demo"}

    def execute(self, argv):
        self.events.append(("execute", argv))
        return {"exit_code": 0, "stdout": "", "stderr": ""}


async def settle(pilot):
    """Until every key press is handled and every worker has finished. Not for
    while the PM's own worker waits on a dialog: that worker finishes after the
    answer, so use asked() there."""
    for _ in range(3):
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()
    await pilot.pause()


async def asked(pilot, kind):
    """Until `kind` of dialog is on show (the backend's read runs off the UI
    thread first)."""
    for _ in range(100):
        await pilot.pause(0.02)
        if isinstance(pilot.app.screen, kind):
            return
    raise AssertionError(f"no {kind.__name__}: {pilot.app.screen}")


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class StartPM(unittest.IsolatedAsyncioTestCase):
    @contextlib.asynccontextmanager
    async def running(self, fake):
        app = CompanyApp(fake, refresh_s=3600)

        @contextlib.contextmanager
        def suspend():
            fake.events.append("suspended")
            try:
                yield
            finally:
                fake.events.append("resumed")

        with mock.patch.object(app, "suspend", suspend):
            async with app.run_test(size=(80, 24)) as pilot:
                await settle(pilot)
                yield pilot

    async def confirm(self, pilot):
        await pilot.press("p")
        await asked(pilot, ConfirmScreen)

    async def answer(self, pilot, button):
        await pilot.click(f"#{button}")
        await settle(pilot)  # the PM's worker ends with the last dialog

    def text(self, pilot):
        return str(pilot.app.screen.query_one("#notice-text", Static).render())

    async def test_p_is_in_the_footer_on_every_screen(self):
        async with self.running(Fake()) as pilot:
            for index, screen in enumerate(pilot.app.found):
                pilot.app.action_show(index)
                await settle(pilot)
                binding = pilot.app.active_bindings["p"].binding
                self.assertEqual((binding.description, binding.show), ("Start PM", True),
                                 screen["key"])

    async def test_confirming_suspends_runs_the_pm_resumes_and_refreshes(self):
        fake = Fake()
        async with self.running(fake) as pilot:
            await self.confirm(pilot)
            shown = str(pilot.app.screen.query_one("#confirm-text", Static).render())
            self.assertIn("/repo/demo", shown)
            self.assertIn("engine opencode", shown)
            self.assertIn("company pm", shown)
            self.assertEqual(fake.events, ["start_pm"])  # nothing ran yet
            reads = fake.engine_reads
            await self.answer(pilot, "confirm")
            self.assertEqual(fake.events,
                             ["start_pm", "suspended", ("attach", ["pm"]), "resumed"])
            self.assertGreater(fake.engine_reads, reads)  # refreshed on the way back
            self.assertTrue(pilot.app.is_running)
            self.assertNotIsInstance(pilot.app.screen, (ConfirmScreen, NoticeScreen))

    async def test_cancelling_runs_nothing(self):
        for button in ("cancel", None):
            with self.subTest(button):
                fake = Fake()
                async with self.running(fake) as pilot:
                    await self.confirm(pilot)
                    if button:
                        await self.answer(pilot, button)
                    else:
                        await pilot.press("escape")
                        await settle(pilot)
                    self.assertEqual(fake.events, ["start_pm"])
                    self.assertNotIsInstance(pilot.app.screen, ConfirmScreen)

    async def test_a_refusal_is_shown_and_the_app_stays_up(self):
        fake = Fake(action={"refusal": "`company pm` refused (exit 1): agy cannot run the PM"})
        async with self.running(fake) as pilot:
            await pilot.press("p")
            await asked(pilot, NoticeScreen)
            self.assertIn("agy cannot run the PM", self.text(pilot))
            await self.answer(pilot, "ok")
            self.assertEqual(fake.events, ["start_pm"])
            self.assertTrue(pilot.app.is_running)
            self.assertNotIsInstance(pilot.app.screen, NoticeScreen)

    async def test_a_repo_that_is_not_onboarded_says_to_press_o_first(self):
        fake = Fake(action={"refusal": "/repo/demo is not onboarded: press o first, then p."})
        async with self.running(fake) as pilot:
            await pilot.press("p")
            await asked(pilot, NoticeScreen)
            self.assertIn("press o first", self.text(pilot))

    async def test_a_pm_that_exits_non_zero_is_reported_after_the_app_is_back(self):
        fake = Fake(code=3)
        async with self.running(fake) as pilot:
            await self.confirm(pilot)
            await pilot.click("#confirm")
            await asked(pilot, NoticeScreen)
            self.assertEqual(fake.events[-1], "resumed")
            self.assertIn("exited 3", self.text(pilot))

    async def test_a_failure_to_run_it_never_crashes_the_app(self):
        fake = Fake(error=FileNotFoundError("no such directory"))
        async with self.running(fake) as pilot:
            await self.confirm(pilot)
            await pilot.click("#confirm")
            await asked(pilot, NoticeScreen)
            self.assertEqual(fake.events[-1], "resumed")  # the terminal is given back
            self.assertIn("no such directory", self.text(pilot))
            self.assertTrue(pilot.app.is_running)

    async def test_an_unreadable_engine_or_check_is_shown_not_raised(self):
        fake = Fake()
        fake.start_pm = mock.Mock(side_effect=RuntimeError("boom"))
        async with self.running(fake) as pilot:
            await pilot.press("p")
            await asked(pilot, NoticeScreen)
            self.assertIn("boom", self.text(pilot))
            self.assertTrue(pilot.app.is_running)

    async def test_a_second_p_while_the_dialog_is_up_asks_nothing_more(self):
        fake = Fake()
        async with self.running(fake) as pilot:
            await self.confirm(pilot)
            await pilot.press("p")
            await pilot.pause(0.1)  # not settle(): the first p's worker is waiting
            self.assertEqual(fake.events, ["start_pm"])
            self.assertEqual(len(pilot.app.screen_stack), 2)
            await pilot.press("escape")
            await settle(pilot)

    async def test_the_setup_onboard_key_runs_keep_engine_after_confirming(self):
        fake = Fake()
        async with self.running(fake) as pilot:
            pilot.app.action_show([s["key"] for s in pilot.app.found].index("setup"))
            await settle(pilot)
            await pilot.press("o")
            await settle(pilot)
            self.assertIsInstance(pilot.app.screen, ConfirmScreen)
            self.assertIn("onboard --keep-engine",
                          str(pilot.app.screen.query_one("#confirm-text", Static).render()))
            await self.answer(pilot, "confirm")
            self.assertIn(("execute", ["onboard", "--keep-engine"]), fake.events)


if __name__ == "__main__":
    unittest.main()
