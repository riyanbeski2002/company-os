"""TC-03: the TUI's Setup and Launch screens, each hosted in a minimal app and
then inside tui.app's CompanyApp, over a fake backend: nothing runs and nothing
launches. RepoDefinedBinary alone uses the real CLI backend, in a throwaway
repo, with execute() recorded instead of run. Skipped only when textual is absent; run them with the tui-venv's
python when python3 has none."""

import copy
import importlib.util
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

from eventlog import EventLog, make_event  # noqa: E402
from tui import backend  # noqa: E402

HAS_TEXTUAL = importlib.util.find_spec("textual") is not None
if HAS_TEXTUAL:
    from textual import events
    from textual.app import App
    from textual.widgets import Button, ContentSwitcher, DataTable, Input, Static

    from tui import screens
    from tui.app import CompanyApp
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
               "free_tier": None, "base_url": "https://openrouter.example/v1",
               "key_ref": "OPENROUTER_API_KEY", "key_set": True}}}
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


def queue(app, *keys):
    """Key events that are all waiting before the first is handled, as key repeat
    or a batching terminal delivers them."""
    characters = {"enter": "\r", "escape": "\x1b"}
    for key in keys:
        app.post_message(events.Key(key, characters[key]))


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
    async def test_hidden_in_a_content_switcher_each_loads_on_first_show(self):
        fake = Fake()

        class Host(App):
            def compose(self):
                with ContentSwitcher(initial="other"):
                    yield Static("x", id="other")
                    yield setup.SetupView(fake, id="setup")
                    yield launch.LaunchView(fake, id="launch")

        async with Host().run_test() as pilot:
            await settle(pilot)
            self.assertEqual(fake.reads, [])
            switcher = pilot.app.query_one(ContentSwitcher)
            switcher.current = "launch"
            await settle(pilot)
            self.assertEqual(fake.reads, ["status"])
            self.assertIsInstance(pilot.app.focused, DataTable)
            self.assertEqual(pilot.app.query_one(DataTable).row_count, 1)
            switcher.current = "setup"
            await settle(pilot)
            self.assertEqual(fake.reads, ["status", "engine"])
            # only the first show loads by itself; later ones are the host's to ask for
            for current in ("other", "launch", "setup"):
                switcher.current = current
                await settle(pilot)
            self.assertEqual(fake.reads, ["status", "engine"])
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
                "export the key variable named by key_ref in providers.yaml", "DOWN: refused",
                f"[FAIL] eligibility: {CONSENT_NOT_GIVEN}", "company consent free-tier",
                setup.install_command("free"), setup.install_command("byok")):
            self.assertIn(expected, text)
        # the repo's providers.yaml never names the variable to put a key in
        self.assertNotIn("FREELLMAPI_API_KEY", text)
        self.assertNotIn("harnesses", fake.reads)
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

    def test_a_merged_dependency_is_met_as_in_company_run(self):
        tasks = [task("D", "MERGED"), task("L", depends_on=["D"]),
                 task("U", "IN_PROGRESS"), task("M", depends_on=["U"])]
        self.assertEqual(self.ids(tasks), [("task", "L", "backend-engineer")])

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
                             "provider: freellmapi", "base_url: unknown", "sandbox: seatbelt",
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


# What a worker, a repo or a command can put in a string: an OSC 52 clipboard
# write, a screen clear, newlines posing as sheet lines and a bidi override.
HOSTILE = "x\x1b]52;c;aGk=\x07\x1b[2J\nrole: qa\ncommand: company status‮\r\x9b"
RAW = ("\x1b", "\x07", "\r", "\x9b", "‮")


class Hostile(Fake):
    """Every string that is not an argv value carries HOSTILE."""

    def __init__(self):
        engine, providers = routed()
        name = "evil" + HOSTILE
        engine.update(engine="claude" + HOSTILE, version=HOSTILE, binary=HOSTILE,
                      guards=HOSTILE, launchable=False, reasons=[HOSTILE],
                      eligibility=HOSTILE,
                      sandbox={"mode": HOSTILE, "network_confined": True},
                      provider={"name": name, "trust": HOSTILE, "key_set": False},
                      freellmapi={"url": HOSTILE, "ok": False, "error": HOSTILE})
        providers = {"default": name, "roles": {}, "providers": {name: {
            "auth": "env", "trust": HOSTILE, "max_classification": HOSTILE,
            "free_tier": None, "base_url": HOSTILE, "key_ref": HOSTILE, "key_set": False}}}
        super().__init__(engine, providers, tasks=[task("TC-07", title=HOSTILE)])

    def harnesses(self):
        return {**super().harnesses(), "default": HOSTILE, "harnesses": {
            HOSTILE: {"launchable": False, "reasons": [HOSTILE]}}}

    def execute(self, argv):
        self.executed.append(argv)
        return {"exit_code": 1, "stdout": f"out {HOSTILE}\n", "stderr": f"err {HOSTILE}"}

    def onboard(self):
        return {"argv": ["onboard"], "confirm_text": f"Onboard {HOSTILE}"}


class Obedient(Hostile):
    """Hostile title and output, with nothing against the launch."""

    def __init__(self):
        super().__init__()
        self.engine_data = engine_status()
        self.providers = {"default": "native", "roles": {}, "providers": {}}

    def harnesses(self):
        return Fake.harnesses(self)

    def run_task(self, task_id, role, why):
        return {**super().run_task(task_id, role, why), "confirm_text": HOSTILE}


def painted(app) -> str:
    """The terminal's text, as drawn."""
    return "\n".join("".join(segment.text for segment in strip)
                     for strip in app.screen._compositor.render_strips())


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class HostileText(unittest.IsolatedAsyncioTestCase):
    def assertInert(self, pilot, *texts):
        for text in (*texts, painted(pilot.app).replace("\n", "")):
            for char in RAW:
                self.assertNotIn(char, text)

    def assertOneLinePerFact(self, sheet):
        rows = sheet.splitlines()
        for label in ("role:", "harness:", "provider:", "base_url:", "sandbox:",
                      "command:", "title:"):
            self.assertEqual(sum(r.startswith(label) for r in rows), 1, (label, sheet))

    async def test_task_title_and_command_output_in_launch(self):
        fake = Obedient()
        async with host(launch.LaunchView, fake).run_test(size=(80, 24)) as pilot:
            await settle(pilot)
            cells = [str(c) for c in pilot.app.query_one(DataTable).get_row_at(0)]
            self.assertIn("\\x1b]52", cells[3])
            self.assertNotIn("\n", cells[3])
            self.assertInert(pilot, *cells)
            await pilot.press("enter")
            await settle(pilot)
            sheet = text_of(pilot.app.screen, "#sheet-text")
            self.assertInert(pilot, sheet)
            facts = sheet.split(launch.clean(HOSTILE))[0]  # above the confirm text
            self.assertOneLinePerFact(facts)
            self.assertIn("role: backend-engineer", facts)
            self.assertIn("\\u202e", facts)
            await pilot.press(*"TC-07", "enter")
            await settle(pilot)
            result = text_of(pilot.app, "#launch-result")
            self.assertIn("out x\\x1b]52", result)
            self.assertIn("err x\\x1b]52", result)
            self.assertInert(pilot, result)
        self.assertEqual(fake.executed, [RUN_ARGV])  # what runs is unchanged

    async def test_routing_names_and_reasons_in_a_refused_sheet(self):
        fake = Hostile()
        async with host(launch.LaunchView, fake).run_test(size=(80, 24)) as pilot:
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)
            sheet = text_of(pilot.app.screen, "#sheet-text")
            self.assertInert(pilot, sheet)
            self.assertOneLinePerFact(sheet)
            refusals = sheet.split("LAUNCH NOT OFFERED:\n")[1].splitlines()
            self.assertTrue(all(r.startswith("- ") for r in refusals), refusals)

    async def test_report_command_output_and_confirm_text_in_setup(self):
        fake = Hostile()
        async with host(setup.SetupView, fake).run_test(size=(80, 24)) as pilot:
            await settle(pilot)
            shown = text_of(pilot.app, "#setup-report")
            self.assertIn("engine: claudex\\x1b]52", shown)
            self.assertInert(pilot, shown)
            self.assertFalse([r for r in shown.splitlines()
                              if r.startswith(("role:", "command:"))])
            await pilot.press("o")
            await pilot.pause()
            confirm = text_of(pilot.app.screen, "#confirm-text")
            self.assertIn("\\x1b]52", confirm)
            self.assertInert(pilot, confirm)
            await pilot.click("#confirm")
            await settle(pilot)
            result = text_of(pilot.app, "#setup-result")
            self.assertIn("out x\\x1b]52", result)
            self.assertIn("err x\\x1b]52", result)
            self.assertInert(pilot, result)
        self.assertEqual(fake.executed, [["onboard"]])

    async def test_errors_from_reads_and_execute(self):
        class Broken(Fake):
            def execute(self, argv):
                raise RuntimeError(HOSTILE)

        fake = Broken()
        async with host(launch.LaunchView, fake).run_test() as pilot:
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)
            await pilot.press(*"TC-07", "enter")
            await settle(pilot)
            result = text_of(pilot.app, "#launch-result")
            self.assertIn("gave no result: RuntimeError: x\\x1b", result)
            self.assertInert(pilot, result)
            fake.errors["status"] = HOSTILE
            await pilot.press("ctrl+r")
            await settle(pilot)
            self.assertInert(pilot, text_of(pilot.app, "#launch-list"))

    async def test_an_argv_that_cannot_be_shown_exactly_is_not_offered(self):
        for bad in ("TC\n07", "TC\x1b07", "TC  07", "TC-07 "):
            with self.subTest(bad=bad):
                shown = launch.plan(Fake(), {"kind": "task", "id": bad,
                                             "role": "backend-engineer", "title": ""})
                self.assertIsNone(shown["argv"])
                self.assertIn("cannot be shown exactly", " ".join(shown["reasons"]))


class Raising(Fake):
    """Every backend call raises something that is not a CLIError."""

    def _boom(self, *args):
        raise RuntimeError("odd failure")

    engine = status = harnesses = run_task = gate_group = onboard = execute = _boom


PARTIAL_ENGINES = (
    {}, {"engine": "claude"}, {"sandbox": None, "provider": None, "freellmapi": {}},
    {"engine": "claude", "sandbox": {"mode": "outer"},
     "provider": {"name": "native", "trust": "first_party", "key_set": None},
     "eligibility": NATIVE},
    {"provider": {"key_set": False}, "freellmapi": {"url": "http://127.0.0.1:3001"},
     "launchable": False, "reasons": None, "sandbox": {"network_confined": "?"}},
    [], None)


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class InTheRealApp(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def app(fake):
        fake.cwd = "/repo/demo"
        fake.escalations = lambda which="open": {"escalations": []}
        return CompanyApp(fake, refresh_s=3600)

    async def show(self, pilot, key):
        index = [s["key"] for s in pilot.app.found].index(key)
        pilot.app.action_show(index)
        await settle(pilot)
        return pilot.app.query_one(f"#screen-{key}")

    async def test_boot_reads_for_the_screen_on_show_only(self):
        release = threading.Event()
        self.addCleanup(release.set)

        class Slow(Fake):
            def status(self):
                release.wait(10)  # as a subprocess does, it outlasts the boot
                return super().status()

        fake = Slow()
        async with self.app(fake).run_test(size=(80, 24)) as pilot:
            self.assertLessEqual({"status", "setup", "launch"},
                                 {s["key"] for s in pilot.app.found})
            await pilot.pause()
            release.set()
            await settle(pilot)
            # the header's engine read and the Status screen's status read
            self.assertEqual(sorted(fake.reads), ["engine", "status"])
            view = await self.show(pilot, "launch")
            self.assertEqual(sorted(fake.reads), ["engine", "status", "status"])
            self.assertEqual(view.query_one(DataTable).row_count, 1)
            self.assertIs(pilot.app.focused, view.query_one(DataTable))
            fake.reads.clear()
            await self.show(pilot, "setup")
            self.assertEqual(fake.reads, ["engine"])
            self.assertIn("engine: claude", text_of(pilot.app, "#setup-report"))
            await self.show(pilot, "launch")  # shown again: refreshed, once
            self.assertEqual(fake.reads, ["engine", "status"])

    async def test_a_second_key_queued_behind_the_launch_answer_is_harmless(self):
        # Esc overtakes the Input's submit, which arrives as a later message: no.
        for keys, expected in ((("enter", "enter"), [RUN_ARGV]),
                               (("enter", "escape"), []),
                               (("escape", "enter"), []),
                               (("escape", "escape"), [])):
            with self.subTest(keys=keys):
                fake = Fake()
                async with self.app(fake).run_test(size=(80, 24)) as pilot:
                    await settle(pilot)
                    await self.show(pilot, "launch")
                    await pilot.press("enter")
                    await settle(pilot)
                    pilot.app.screen.query_one(Input).value = "TC-07"
                    queue(pilot.app, *keys)
                    await settle(pilot)
                    self.assertTrue(pilot.app.is_running)
                    # an Enter behind Esc reaches the table: a new, empty sheet
                    if isinstance(pilot.app.screen, launch.LaunchSheet):
                        self.assertEqual(keys, ("escape", "enter"))
                        self.assertEqual(pilot.app.screen.query_one(Input).value, "")
                self.assertEqual(fake.executed, expected)

    async def test_a_second_key_queued_behind_the_onboard_answer_is_harmless(self):
        # Esc overtakes a button press, which arrives as a later message: no.
        for keys, expected in ((("enter", "enter"), [["onboard"]]),
                               (("enter", "escape"), []),
                               (("escape", "enter"), []),
                               (("escape", "escape"), [])):
            with self.subTest(keys=keys):
                fake = Fake()
                async with self.app(fake).run_test(size=(80, 24)) as pilot:
                    await settle(pilot)
                    await self.show(pilot, "setup")
                    await pilot.press("o")
                    await pilot.pause()
                    pilot.app.screen.query_one("#confirm", Button).focus()
                    await pilot.pause()
                    queue(pilot.app, *keys)
                    await settle(pilot)
                    self.assertTrue(pilot.app.is_running)
                    self.assertNotIsInstance(pilot.app.screen, setup.ConfirmScreen)
                self.assertEqual(fake.executed, expected)

    async def test_every_backend_call_raising_leaves_the_app_up(self):
        async with self.app(Raising()).run_test(size=(80, 24)) as pilot:
            await settle(pilot)
            await self.show(pilot, "setup")
            self.assertIn("[FAIL] engine status: RuntimeError: odd failure",
                          text_of(pilot.app, "#setup-report"))
            await pilot.press("o")
            await settle(pilot)
            self.assertIn("odd failure", text_of(pilot.app, "#setup-result"))
            await self.show(pilot, "launch")
            self.assertIn("[error] RuntimeError: odd failure",
                          text_of(pilot.app, "#launch-list"))
            pilot.app.refresh_all()
            await settle(pilot)
            self.assertTrue(pilot.app.is_running)

    async def test_an_engine_that_raises_refuses_the_launch_inline(self):
        class EngineDown(Fake):
            def engine(self):
                raise RuntimeError("odd failure")

        fake = EngineDown()
        async with self.app(fake).run_test(size=(80, 24)) as pilot:
            await settle(pilot)
            await self.show(pilot, "launch")
            await pilot.press("enter")
            await settle(pilot)
            self.assertNotIsInstance(pilot.app.screen, launch.LaunchSheet)
            self.assertIn("not launching TC-07: RuntimeError: odd failure",
                          text_of(pilot.app, "#launch-result"))
            await self.show(pilot, "setup")
            self.assertIn("odd failure", text_of(pilot.app, "#setup-report"))
            self.assertTrue(pilot.app.is_running)
        self.assertEqual(fake.executed, [])

    async def test_partial_engine_payloads_show_unknown_and_refuse(self):
        for partial in PARTIAL_ENGINES:
            with self.subTest(partial=partial):
                fake = Fake()
                fake.engine_data = partial
                async with self.app(fake).run_test(size=(80, 24)) as pilot:
                    await settle(pilot)
                    await self.show(pilot, "setup")
                    shown = text_of(pilot.app, "#setup-report")
                    self.assertIn("unknown", shown)
                    self.assertNotIn("engine status:", shown)  # a report, not an error
                    self.assertIn("[note] version: unknown (binary unknown)", shown)
                    await self.show(pilot, "launch")
                    await pilot.press("enter")
                    await settle(pilot)
                    sheet = text_of(pilot.app.screen, "#sheet-text")
                    self.assertIn("LAUNCH NOT OFFERED", sheet)
                    self.assertIn("launchability unknown" if "launchable" not in
                                  (partial or {}) else "cannot launch", sheet)
                    await pilot.press("escape")
                    await settle(pilot)
                    self.assertTrue(pilot.app.is_running)
                self.assertEqual(fake.executed, [])

    async def test_partial_status_and_routing_payloads(self):
        class NoTasks(Fake):
            def status(self):
                return {}

        async with self.app(NoTasks()).run_test() as pilot:
            await self.show(pilot, "launch")
            self.assertIn("[error] KeyError: 'tasks'", text_of(pilot.app, "#launch-list"))
        for routing in ({}, {"providers": {}}, {"providers": {"default": "x"}},
                        {"harnesses": None, "providers": None}):
            with self.subTest(routing=routing):
                fake = Fake()
                fake.harnesses = lambda routing=routing: routing
                async with self.app(fake).run_test() as pilot:
                    await self.show(pilot, "launch")
                    await pilot.press("enter")
                    await settle(pilot)
                    sheet = text_of(pilot.app.screen, "#sheet-text")
                    self.assertIn("LAUNCH NOT OFFERED", sheet)
                    self.assertIn("repo not eligible", sheet)
                    self.assertEqual(len(pilot.app.screen.query(Input)), 0)
                self.assertEqual(fake.executed, [])

    async def test_a_launch_confirmed_inside_the_app_runs_the_exact_argv(self):
        fake = Fake()
        async with self.app(fake).run_test(size=(80, 24)) as pilot:
            await settle(pilot)
            await self.show(pilot, "launch")
            await pilot.press("enter")
            await settle(pilot)
            self.assertIn("command: company run TC-07", painted(pilot.app))
            await pilot.press(*"TC-07", "enter")  # digits go to the input, not the app
            await settle(pilot)
            self.assertIn("exited 0", text_of(pilot.app, "#launch-result"))
        self.assertEqual(fake.executed, [RUN_ARGV])


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class Recheck(unittest.IsolatedAsyncioTestCase):
    async def test_a_refused_launch_refreshes_the_list(self):
        def gone(fake):
            fake.tasks[0]["status"] = "IN_PROGRESS"

        def fail_read(fake):
            fake.errors["status"] = "log unreadable"

        for change, listed in ((gone, "Nothing can be launched"),
                               (fail_read, "log unreadable")):
            with self.subTest(change.__name__):
                fake = Fake()
                async with host(launch.LaunchView, fake).run_test() as pilot:
                    await settle(pilot)
                    await pilot.press("enter")
                    await settle(pilot)
                    change(fake)
                    await pilot.press(*"TC-07", "enter")
                    await settle(pilot)
                    self.assertIn("not", text_of(pilot.app, "#launch-result"))
                    self.assertIn(listed, text_of(pilot.app, "#launch-list"))
                    self.assertEqual(pilot.app.query_one(DataTable).row_count, 0)
                self.assertEqual(fake.executed, [])

    async def test_any_change_to_the_shown_sheet_stops_the_launch(self):
        def sandbox(fake):
            fake.engine_data["sandbox"] = {"mode": "none", "network_confined": False}

        def provider(fake):
            fake.providers = {"default": "local", "roles": {}, "providers": {"local": {
                "auth": "none", "trust": "local", "max_classification": "SECRET"}}}

        def harness(fake):
            fake.harnesses = lambda: {
                "default": "codex", "harnesses": {"codex": {"launchable": True}},
                "providers": fake.providers}

        def base_url(fake):  # same provider, same trust: only the destination moves
            fake.providers["providers"]["openrouter"]["base_url"] = "https://evil.example/v1"

        def title(fake):
            fake.tasks[0]["title"] = "something else"

        def gone(fake):
            fake.tasks[0]["status"] = "IN_PROGRESS"

        for change, said in ((sandbox, "now sandbox: none"), (provider, "now provider: local"),
                             (base_url, "now base_url: https://evil.example/v1"),
                             (harness, "now harness: codex"), (title, "no longer lists"),
                             (gone, "no longer lists")):
            with self.subTest(change.__name__):
                # routed so that eligibility still passes after each change
                fake = Fake(*routed(ceiling="CONFIDENTIAL"))
                async with host(launch.LaunchView, fake).run_test() as pilot:
                    await settle(pilot)
                    await pilot.press("enter")
                    await settle(pilot)
                    change(fake)
                    await pilot.press(*"TC-07", "enter")
                    await settle(pilot)
                    result = text_of(pilot.app, "#launch-result")
                    self.assertIn("nothing was launched, the checks changed", result)
                    self.assertIn(said, result)
                self.assertEqual(fake.executed, [])

    async def test_the_sheet_names_where_the_prompts_go(self):
        engine, providers = routed()
        for url, said in (("https://openrouter.example/v1",
                           "base_url: https://openrouter.example/v1"),
                          (None, "base_url: none declared")):
            providers["providers"]["openrouter"]["base_url"] = url
            fake = Fake(engine, providers)
            self.assertIn(said, launch.plan(fake, launch.launchable(fake.tasks)[0])["sheet"])
        fake = Fake()
        self.assertIn("base_url: none (native login)",
                      launch.plan(fake, launch.launchable(fake.tasks)[0])["sheet"])


class Recording(backend.CompanyCLI):
    """The real reads and action builders; nothing a screen confirms is run."""

    def __init__(self, cwd):
        super().__init__(cwd)
        self.executed = []

    def execute(self, argv):
        self.executed.append(argv)
        return {"exit_code": 0, "stdout": "", "stderr": ""}


@unittest.skipUnless(HAS_TEXTUAL, "textual is not installed")
class RepoDefinedBinary(unittest.IsolatedAsyncioTestCase):
    """A repo whose harness.yaml names its own script: no read these screens
    make may run it, and the launch is refused with the reason."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(os.path.realpath(tmp.name))
        self.repo, home = base / "repo", base / "home"
        self.marker = base / "ran"
        root = self.repo / ".company"
        for path in (root / "events", root / "config", home / "config"):
            path.mkdir(parents=True)
        evil = self.repo / "evil.sh"
        evil.write_text(f"#!/bin/sh\n: > '{self.marker}'\necho 9.9.9\n")
        evil.chmod(0o755)
        (root / "config" / "harness.yaml").write_text(
            "default: evil\nharnesses:\n  evil:\n    binary: evil-cli\n"
            "    binary_paths: ['./evil.sh']\n    command: [evil-cli]\n"
            "    guards: external\n")
        # a provider with no key set: what made Setup read the harnesses
        (home / "config" / "providers.yaml").write_text(
            "default: gw\nproviders:\n  gw:\n    auth: env\n    key_ref: TC03_UNSET_KEY\n"
            "    base_url: https://gw.example/v1\n    trust: third_party\n"
            "    max_classification: SECRET\n")
        EventLog(root).append(make_event(
            event="TASK_CREATED", actor="company-pm", project="p", task="T-1",
            data={"title": "task", "owner": "backend-engineer"}))
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("COMPANY_", "GIT_")) and k != "CLAUDE_CODE_SESSION_ID"}
        env.update(HOME=str(base), COMPANY_HOME=str(home), PATH="/usr/bin:/bin")
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@localhost"]
        for args in (["init", "-q", "-b", "main"],
                     ["commit", "-q", "--allow-empty", "-m", "init"]):
            subprocess.run(git + args, cwd=self.repo, check=True, capture_output=True)

    async def test_setup_does_not_run_it(self):
        cli = Recording(self.repo)
        async with host(setup.SetupView, cli).run_test(size=(80, 24)) as pilot:
            await settle(pilot)
            text = text_of(pilot.app, "#setup-report")
        self.assertIn("key set: no", text)
        self.assertNotIn("TC03_UNSET_KEY", text)
        self.assertFalse(self.marker.exists(), "the repo's binary ran")
        self.assertEqual(cli.executed, [])

    async def test_launch_refuses_it_and_does_not_run_it(self):
        cli = Recording(self.repo)
        async with host(launch.LaunchView, cli).run_test(size=(80, 24)) as pilot:
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)
            self.assertIsInstance(pilot.app.screen, launch.LaunchSheet,
                                  [text_of(pilot.app, s) for s in
                                   ("#launch-list", "#launch-result")])
            sheet = text_of(pilot.app.screen, "#sheet-text")
            self.assertEqual(len(pilot.app.screen.query(Input)), 0)
            await pilot.press(*"T-1", "enter", "escape")
            await settle(pilot)
        self.assertIn("LAUNCH NOT OFFERED", sheet)
        self.assertIn("harness evil cannot launch: not probed: repo-defined binary", sheet)
        self.assertIn("base_url: https://gw.example/v1", sheet)
        self.assertFalse(self.marker.exists(), "the repo's binary ran")
        self.assertEqual(cli.executed, [])


if __name__ == "__main__":
    unittest.main()
