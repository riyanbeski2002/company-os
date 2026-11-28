"""TC-03: the TUI's Setup and Launch screens, each hosted in a minimal app over
a fake backend: nothing runs and nothing launches. Skipped only when textual is
absent; run them with the tui-venv's python when python3 has none."""

import copy
import importlib.util
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

from tui import backend  # noqa: E402

HAS_TEXTUAL = importlib.util.find_spec("textual") is not None
if HAS_TEXTUAL:
    from textual.app import App
    from textual.widgets import Button, ContentSwitcher, DataTable, Input, Static

    from tui import screens
    from tui.screens import launch, setup

WHY = "launched from company tui"
RUN_ARGV = ["run", "TC-07", "--role", "backend-engineer", "--detach", "--why", WHY]
GATE_ARGV = ["gate-group", "g1", "--role", "code-reviewer", "--detach", "--why", WHY]
CONSENT_NOT_GIVEN = ("free-tier consent for this repo: not given: run "
                     "`company consent free-tier`")
NATIVE = "native login: no provider eligibility check"


def engine_status(**changes):
    status = {
        "engine": "claude", "binary": "/bin/claude", "version": "2.1.0",
        "launchable": True, "reasons": ["not in harness.yaml"], "guards": "claude-plugin",
        "sandbox": {"mode": "seatbelt", "platform": "macos", "network_confined": True},
        "provider": {"name": "native", "trust": "first_party", "key_set": None},
        "terms_ack": {"date": None, "license_name": None}, "freellmapi": None,
        "eligibility": NATIVE,
    }
    return {**status, **changes}


def routed(name="openrouter", *, ceiling="INTERNAL", classification="CONFIDENTIAL"):
    """(engine, providers) for a repo whose workers go to a non-free provider."""
    ok = ["PUBLIC", "INTERNAL", "CONFIDENTIAL"].index(classification) <= \
        ["PUBLIC", "INTERNAL", "CONFIDENTIAL"].index(ceiling)
    verdict = "ok" if ok else "ABOVE the ceiling: the PM will refuse to launch"
    engine = engine_status(
        provider={"name": name, "trust": "third_party", "key_set": True},
        eligibility=f"classification {classification} versus provider ceiling "
                    f"{ceiling}: {verdict}")
    providers = {"default": name, "roles": {}, "providers": {
        name: {"auth": "env", "trust": "third_party", "max_classification": ceiling,
               "free_tier": None, "key_ref": "OPENROUTER_API_KEY", "key_set": True}}}
    return engine, providers


def free(eligibility):
    engine = engine_status(
        provider={"name": "freellmapi", "trust": "third_party", "key_set": True},
        eligibility=eligibility)
    providers = {"default": "freellmapi", "roles": {}, "providers": {
        "freellmapi": {"auth": "env", "trust": "third_party", "max_classification": None,
                       "free_tier": True, "key_set": True}}}
    return engine, providers


def task(tid, status="READY", **fields):
    return {"id": tid, "status": status, "owner": "backend-engineer-07",
            "title": f"title of {tid}", "evidence": {}, **fields}


def reviewed(tid, **fields):
    return task(tid, "IMPLEMENTATION_READY", gate_group="g1", gates=["review"],
                evidence={"diff": "abc", "tests": "exit 0"}, **fields)


class Fake:
    """The backend's surface, with the real builders' shapes. `executed` is
    every argv that would have run."""

    def __init__(self, engine=None, providers=None, tasks=None, holder=None):
        self.engine_data = engine or engine_status()
        self.providers = providers or {"default": "native", "roles": {}, "providers": {}}
        self.tasks = [task("TC-07")] if tasks is None else tasks
        self.holder, self.harness_launchable = holder, True
        self.executed, self.errors, self.reads = [], {}, []

    def _read(self, name, value):
        self.reads.append(name)
        if name in self.errors:
            raise backend.CLIError(1, self.errors[name])
        return copy.deepcopy(value)

    def engine(self):
        return self._read("engine", self.engine_data)

    def status(self):
        return self._read("status", {"tasks": self.tasks})

    def harnesses(self):
        row = {"launchable": self.harness_launchable,
               "reasons": [] if self.harness_launchable else ["not installed"]}
        return self._read("harnesses", {
            "default": "claude", "roles": {}, "harnesses": {"claude": row},
            "problems": [], "providers": self.providers})

    def _launch(self, verb, target, role, why):
        if self.holder:
            return {"holder": self.holder,
                    "refusal": f"not launching: {self.holder!r} is orchestrating"}
        return {"argv": [verb, target, "--role", role, "--detach", "--why", why],
                "confirm_text": "spends tokens"}

    def run_task(self, task_id, role, why):
        return self._launch("run", task_id, role, why)

    def gate_group(self, group, role, why):
        return self._launch("gate-group", group, role, why)

    def onboard(self):
        return {"argv": ["onboard"], "confirm_text": "Onboard /repo"}

    def execute(self, argv):
        self.executed.append(argv)
        return {"exit_code": 0, "stdout": "spawned [ok]\n", "stderr": ""}


def host(view_class, fake):
    class Host(App):
        def compose(self):
            yield view_class(fake)

    return Host()


async def settle(pilot):
    """Until every key press is handled and every worker has finished."""
    for _ in range(3):
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()
    await pilot.pause()


def text_of(root, selector):
    return str(root.query_one(selector, Static).render())


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class Registration(unittest.TestCase):
    def test_both_screens_register_a_factory_that_takes_the_backend(self):
        found = {s["key"]: s["factory"] for s in screens.discover()}
        fake = Fake()
        for key, view in (("setup", setup.SetupView), ("launch", launch.LaunchView)):
            widget = found[key](fake)
            self.assertIsInstance(widget, view)
            self.assertIs(widget.backend, fake)
        self.assertEqual(fake.reads, [])  # building a screen reads nothing


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class AppProtocol(unittest.IsolatedAsyncioTestCase):
    async def test_hidden_in_a_content_switcher_each_loads_on_mount(self):
        fake = Fake()

        class Host(App):
            def compose(self):
                with ContentSwitcher(initial="other"):
                    yield Static("x", id="other")
                    yield setup.SetupView(fake, id="setup")
                    yield launch.LaunchView(fake, id="launch")

        async with Host().run_test() as pilot:
            await settle(pilot)
            self.assertEqual(sorted(fake.reads), ["engine", "status"])
            pilot.app.query_one(ContentSwitcher).current = "launch"
            await settle(pilot)
            self.assertIsInstance(pilot.app.focused, DataTable)
            pilot.app.query_one(launch.LaunchView).refresh_data()
            await settle(pilot)
            self.assertEqual(fake.reads.count("status"), 2)

    async def test_a_refresh_during_a_slow_read_does_not_restart_it(self):
        release = threading.Event()
        self.addCleanup(release.set)

        class Slow(Fake):
            def engine(self):
                release.wait(10)
                return super().engine()

        fake = Slow()
        async with host(setup.SetupView, fake).run_test() as pilot:
            await pilot.pause()
            view = pilot.app.query_one(setup.SetupView)
            view.refresh_data()
            view.refresh_data()
            release.set()
            await settle(pilot)
            self.assertEqual(fake.reads, ["engine"])
            self.assertIn("engine: claude", text_of(pilot.app, "#setup-report"))


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class Setup(unittest.IsolatedAsyncioTestCase):
    async def shown(self, fake):
        async with host(setup.SetupView, fake).run_test(size=(80, 24)) as pilot:
            await settle(pilot)
            return text_of(pilot.app, "#setup-report")

    async def test_healthy_engine_has_no_failures_and_shows_every_fact(self):
        text = await self.shown(Fake())
        self.assertNotIn("[FAIL]", text)
        for fact in ("engine: claude", "2.1.0", "launchable: yes", "guards: claude-plugin",
                     "sandbox: seatbelt", "network confined: yes", "provider: native",
                     "trust: first_party", "ceiling: none (native login)", "key set: n/a",
                     f"eligibility: {NATIVE}"):
            self.assertIn(fact, text)
        # the CLI's placeholder reason is not shown for a launchable engine
        self.assertNotIn("not in harness.yaml", text)
        for choice in ("free", "byok", "claude", "codex", "agy"):
            self.assertIn(setup.install_command(choice), text)

    async def test_failures_show_with_their_fixes(self):
        engine, providers = free(CONSENT_NOT_GIVEN)
        engine.update(
            engine="opencode", binary=None, version=None, launchable=False,
            reasons=["not installed [looked on PATH]"], guards=None,
            sandbox={"mode": "none", "platform": "linux", "network_confined": False},
            provider={"name": "freellmapi", "trust": "third_party", "key_set": False},
            freellmapi={"url": "http://127.0.0.1:3001", "ok": False, "error": "refused"})
        providers["providers"]["freellmapi"]["key_ref"] = "FREELLMAPI_API_KEY"
        fake = Fake(engine, providers)
        text = await self.shown(fake)
        for expected in (
                "[FAIL] version: unknown (binary not found)", "[FAIL] launchable: no",
                "not installed [looked on PATH]", "[FAIL] guards: none",
                "[FAIL] sandbox: none", "bubblewrap", "[note] network confined: no",
                "ceiling: none (free tier", "[FAIL] key set: no",
                "export FREELLMAPI_API_KEY", "DOWN: refused",
                f"[FAIL] eligibility: {CONSENT_NOT_GIVEN}", "company consent free-tier",
                setup.install_command("free"), setup.install_command("byok")):
            self.assertIn(expected, text)
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if line.startswith("[FAIL]"):
                rest = lines[i + 1:]
                while rest and rest[0].startswith("       - "):
                    rest = rest[1:]
                self.assertTrue(rest[0].startswith("       fix: "), line)
        self.assertEqual(fake.executed, [])

    async def test_classification_against_the_ceiling(self):
        engine, providers = routed()
        text = await self.shown(Fake(engine, providers))
        self.assertIn("ceiling: INTERNAL", text)
        self.assertIn("[FAIL] eligibility: classification CONFIDENTIAL", text)
        self.assertIn("reclassify", text)

    async def test_an_engine_read_that_fails_is_shown_inline(self):
        fake = Fake()
        fake.errors["engine"] = "boom"
        text = await self.shown(fake)
        self.assertIn("boom", text)
        self.assertIn("fix:", text)

    async def test_onboard_runs_only_after_confirm(self):
        fake = Fake()
        async with host(setup.SetupView, fake).run_test(size=(80, 24)) as pilot:
            await settle(pilot)
            await pilot.press("o")
            await pilot.pause()
            self.assertIn("company onboard",
                          text_of(pilot.app.screen, "#confirm-text"))
            self.assertEqual(fake.executed, [])
            await pilot.click("#confirm")
            await settle(pilot)
            self.assertEqual(fake.executed, [["onboard"]])
            result = text_of(pilot.app, "#setup-result")
            self.assertIn("`company onboard` exited 0", result)
            self.assertIn("spawned [ok]", result)

    async def test_cancel_escape_and_a_stray_enter_run_nothing(self):
        fake = Fake()
        async with host(setup.SetupView, fake).run_test(size=(80, 24)) as pilot:
            await settle(pilot)
            for dismiss in ("click", "escape", "enter"):
                with self.subTest(dismiss):
                    await pilot.press("o")
                    await pilot.pause()
                    self.assertIsInstance(pilot.app.screen, setup.ConfirmScreen)
                    self.assertEqual(pilot.app.screen.focused,
                                     pilot.app.screen.query_one("#cancel", Button))
                    if dismiss == "click":
                        await pilot.click("#cancel")
                    else:
                        await pilot.press(dismiss)
                    await settle(pilot)
                    self.assertNotIsInstance(pilot.app.screen, setup.ConfirmScreen)
            self.assertEqual(fake.executed, [])


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class Launchable(unittest.TestCase):
    def ids(self, tasks):
        return [(r["kind"], r["id"], r["role"]) for r in launch.launchable(tasks)]

    def test_only_tasks_waiting_for_their_implementer(self):
        tasks = [
            task("A"), task("B", "PLANNED", owner="frontend-engineer"),
            task("C", "IN_PROGRESS"), task("D", "MERGED"), task("E", "DRAFT"),
            task("F", depends_on=["C"]), task("G", depends_on=["H"]),
            task("H", "IN_PROGRESS", contracts=["api"]),
            task("I", "IMPLEMENTATION_READY", gates_failed={"review": {}}),
            task("J", owner=None), task("K", owner="code-reviewer-01")]
        self.assertEqual(self.ids(tasks), [
            ("task", "A", "backend-engineer"), ("task", "B", "frontend-engineer"),
            ("task", "G", "backend-engineer"), ("task", "I", "backend-engineer")])

    def test_a_group_offers_each_gate_still_pending(self):
        members = [reviewed("A"), reviewed("B")]
        for member in members:
            member["gates"] = ["review", "qa", "security"]
        members[0]["evidence"]["qa"] = "QA_PASSED by q"
        members[1]["evidence"]["qa_waiver"] = {"signed": True}
        self.assertEqual(self.ids(members), [("gate", "g1", "code-reviewer"),
                                             ("gate", "g1", "security-reviewer")])

    def test_no_group_launch_until_every_member_is_ready(self):
        self.assertEqual(self.ids([reviewed("A")]), [])
        unready = task("B", "IN_PROGRESS", gate_group="g1", gates=["review"])
        self.assertEqual(self.ids([reviewed("A"), unready]), [])


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class Launch(unittest.IsolatedAsyncioTestCase):
    async def open_sheet(self, pilot):
        await settle(pilot)
        await pilot.press("enter")
        await settle(pilot)
        self.assertIsInstance(pilot.app.screen, launch.LaunchSheet)
        return text_of(pilot.app.screen, "#sheet-text")

    async def refused(self, fake):
        async with host(launch.LaunchView, fake).run_test(size=(80, 24)) as pilot:
            text = await self.open_sheet(pilot)
            self.assertIn("LAUNCH NOT OFFERED", text)
            self.assertEqual(len(pilot.app.screen.query(Input)), 0)
            await pilot.press(*"TC-07", "enter")
            await pilot.press("escape")
            await settle(pilot)
        self.assertEqual(fake.executed, [])
        return text

    async def test_refused_when_another_session_holds_the_lock(self):
        text = await self.refused(Fake(holder="session-other"))
        self.assertIn("orchestrator lock held by session-other", text)

    async def test_refused_when_classification_is_above_the_ceiling(self):
        text = await self.refused(Fake(*routed()))
        self.assertIn("repo not eligible", text)
        self.assertIn("CONFIDENTIAL versus provider ceiling INTERNAL: ABOVE", text)

    async def test_refused_without_free_tier_consent(self):
        text = await self.refused(Fake(*free(CONSENT_NOT_GIVEN)))
        self.assertIn("repo not eligible", text)
        self.assertIn("company consent free-tier", text)

    async def test_refused_when_the_engine_cannot_launch(self):
        engine = engine_status(launchable=False, reasons=["claude is not installed"])
        text = await self.refused(Fake(engine))
        self.assertIn("engine claude cannot launch: claude is not installed", text)

    async def test_refused_when_the_role_harness_cannot_launch(self):
        fake = Fake()
        fake.harness_launchable = False
        self.assertIn("harness claude cannot launch: not installed",
                      await self.refused(fake))

    async def test_refused_when_the_role_is_routed_where_eligibility_is_unknown(self):
        _, providers = routed()
        text = await self.refused(Fake(providers=providers))  # engine itself is native
        self.assertIn("could not be checked", text)
        _, providers = free(CONSENT_NOT_GIVEN)
        self.assertIn("cannot be read here",
                      await self.refused(Fake(providers=providers)))

    async def test_the_role_ceiling_is_the_one_compared(self):
        engine, providers = routed()  # the engine's own ceiling is too low...
        providers["roles"] = {"backend-engineer": "local"}
        providers["providers"]["local"] = {"auth": "none", "trust": "local",
                                           "max_classification": "SECRET"}
        shown = launch.plan(Fake(engine, providers),
                            {"kind": "task", "id": "TC-07", "role": "backend-engineer",
                             "title": ""})
        self.assertEqual((shown["reasons"], shown["argv"]), ([], RUN_ARGV))

    async def test_sheet_shows_what_will_run_and_a_wrong_id_does_not_launch(self):
        fake = Fake(*free("free-tier consent for this repo: given 2026-11-28"))
        async with host(launch.LaunchView, fake).run_test(size=(80, 24)) as pilot:
            text = await self.open_sheet(pilot)
            for expected in ("role: backend-engineer", "harness: claude",
                             "provider: freellmapi", "sandbox: seatbelt",
                             "classification check: free-tier consent",
                             "company run TC-07 --role backend-engineer --detach --why "
                             f"'{WHY}'"):
                self.assertIn(expected, text)
            box = pilot.app.screen.query_one(Input)
            for wrong in ("", "tc-07", "TC-0", "TC-07 ", "TC-08", "yes"):
                with self.subTest(wrong):
                    box.value = wrong
                    await pilot.press("enter")
                    await settle(pilot)
                    self.assertIsInstance(pilot.app.screen, launch.LaunchSheet)
                    self.assertIn("nothing was launched",
                                  text_of(pilot.app.screen, "#sheet-hint"))
            await pilot.press("escape")
            await settle(pilot)
        self.assertEqual(fake.executed, [])

    async def test_the_typed_task_id_runs_the_exact_argv_once(self):
        fake = Fake()
        async with host(launch.LaunchView, fake).run_test(size=(80, 24)) as pilot:
            await self.open_sheet(pilot)
            self.assertEqual(fake.executed, [])
            await pilot.press(*"TC-07", "enter")
            await settle(pilot)
            self.assertIn("exited 0", text_of(pilot.app, "#launch-result"))
            # opening the same row again starts empty: one typed id, one launch
            await pilot.press("enter")
            await settle(pilot)
            self.assertEqual(pilot.app.screen.query_one(Input).value, "")
            await pilot.press("enter", "escape")
            await settle(pilot)
        self.assertEqual(fake.executed, [RUN_ARGV])

    async def test_a_gate_group_is_confirmed_by_its_group_id(self):
        fake = Fake(tasks=[reviewed("TC-01"), reviewed("TC-02")])
        async with host(launch.LaunchView, fake).run_test(size=(80, 24)) as pilot:
            await self.open_sheet(pilot)
            await pilot.press(*"TC-01", "enter")
            await settle(pilot)
            self.assertEqual(fake.executed, [])
            pilot.app.screen.query_one(Input).value = ""
            await pilot.press(*"g1", "enter")
            await settle(pilot)
        self.assertEqual(fake.executed, [GATE_ARGV])

    async def test_checks_run_again_after_the_id_is_typed(self):
        def take_lock(fake):
            fake.holder = "session-late"

        def break_engine(fake):
            fake.engine_data = engine_status(launchable=False, reasons=["gone"])

        def fail_read(fake):
            fake.errors["harnesses"] = "log unreadable"

        for change, said in ((take_lock, "session-late"), (break_engine, "gone"),
                             (fail_read, "log unreadable")):
            with self.subTest(said):
                fake = Fake()
                async with host(launch.LaunchView, fake).run_test() as pilot:
                    await self.open_sheet(pilot)
                    change(fake)
                    await pilot.press(*"TC-07", "enter")
                    await settle(pilot)
                    self.assertIn(said, text_of(pilot.app, "#launch-result"))
                self.assertEqual(fake.executed, [])

    async def test_read_errors_show_inline_and_leave_nothing_to_select(self):
        fake = Fake()
        async with host(launch.LaunchView, fake).run_test() as pilot:
            await settle(pilot)
            table = pilot.app.query_one(DataTable)
            self.assertEqual(table.row_count, 1)
            fake.errors["engine"] = "engine broke"
            await pilot.press("enter")
            await settle(pilot)
            self.assertIn("engine broke", text_of(pilot.app, "#launch-result"))
            fake.errors["status"] = "no repo"
            await pilot.press("ctrl+r")
            await settle(pilot)
            self.assertIn("no repo", text_of(pilot.app, "#launch-list"))
            self.assertEqual(table.row_count, 0)
        self.assertEqual(fake.executed, [])

    async def test_refresh_keeps_the_cursor_and_markup_is_text(self):
        fake = Fake(tasks=[task("A"), task("B", title="[/oops] [bold")])
        async with host(launch.LaunchView, fake).run_test() as pilot:
            await settle(pilot)
            await pilot.press("down")
            fake.tasks.insert(0, task("0"))
            await pilot.press("ctrl+r")
            await settle(pilot)
            self.assertEqual(pilot.app.query_one(DataTable).cursor_row, 2)
            await pilot.press("enter")
            await settle(pilot)
            self.assertIn("[/oops] [bold", text_of(pilot.app.screen, "#sheet-text"))
            await pilot.press("escape")
            await settle(pilot)
        self.assertEqual(fake.executed, [])


if __name__ == "__main__":
    unittest.main()
