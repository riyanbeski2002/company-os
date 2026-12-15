"""The terminal app shell: header, free-tier banner, sidebar and the screens
that tui.screens.discover() finds.

A screen's SCREEN['factory'](backend) returns a widget. It loads itself when
mounted; if it has refresh_data(), the app calls that whenever the widget is
shown and every refresh_s seconds while it is.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import ContentSwitcher, Footer, OptionList, Static

from tui import recent, screens
from tui.screens.setup import ConfirmScreen, NoticeScreen, problem
from tui.screens.status import DataView, clean

BANNER = "FREE TIER: prompts may be logged or used for training"
# How `engine status` words the eligibility of a free_tier provider (and only
# of one). A test holds this to verbs/engine.py.
FREE_TIER_ELIGIBILITY = "free-tier consent for this repo"
HOME_SCREEN = "status"
PROJECTS_SCREEN = "projects"
COMMAND_CENTER_SCREEN = "command_center"
HOME_REPOS = 2  # onboarded repos from which the Command Center is the first screen


def is_free_tier(engine: dict) -> bool:
    return bool((engine.get("provider") or {}).get("free_tier")) or \
        str(engine.get("eligibility") or "").startswith(FREE_TIER_ELIGIBILITY)


class CompanyApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "Company OS"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [Binding("q", "quit", "Quit"),
                Binding("p", "start_pm", "Start PM"),
                Binding("P", "show_projects", "Projects"),
                Binding("C", "show_command_center", "Command Center"),
                *(Binding(str(n), f"show({n - 1})", show=False) for n in range(1, 10))]

    def __init__(self, backend, refresh_s: float = 5):
        super().__init__()
        self.backend = backend
        self.refresh_s = max(0.1, refresh_s)
        # Status is key 1 and the rest keep discovery order, with the Command
        # Center last so that every number key means what it always did.
        self.found = sorted(screens.discover(), key=lambda s: (
            s["key"] != HOME_SCREEN, s["key"] == COMMAND_CENTER_SCREEN))
        self.views = [s["factory"](backend) for s in self.found]
        for screen, view in zip(self.found, self.views):
            view.id = f"screen-{screen['key']}"
        self.engine: dict | None = None
        self.engine_error: str | None = None
        self._reading_engine = False
        self._starting_pm = False
        self.recents = getattr(backend, "recents", None)  # a backend without one: no list
        self.first = self._first_screen()

    def _first_screen(self) -> int:
        """The Command Center once there are two or more onboarded repos to look
        over (the one the app is in counts, as it joins the list on mount). Else
        Status, as ever, unless the app was opened outside any onboarded repo and
        there are recent ones to go to."""
        keys = [s["key"] for s in self.found]
        if self.recents is not None:
            if COMMAND_CENTER_SCREEN in keys and self._onboarded_repos() >= HOME_REPOS:
                return keys.index(COMMAND_CENTER_SCREEN)
            if (PROJECTS_SCREEN in keys and recent.repo_root(self.backend.cwd) is None
                    and self.recents.read()):
                return keys.index(PROJECTS_SCREEN)
        return 0

    def _onboarded_repos(self) -> int:
        paths = {str(Path(e["path"]).resolve()) for e in self.recents.entries()
                 if e["onboarded"]}
        here = recent.repo_root(self.backend.cwd)
        return len(paths | ({str(here)} if here is not None else set()))

    def compose(self) -> ComposeResult:
        yield Static(id="header", markup=False)
        yield Static(BANNER, id="banner", markup=False)
        with Horizontal(id="main"):
            yield OptionList(*self._menu(self.first), id="sidebar", markup=False)
            with ContentSwitcher(initial=self.views[self.first].id if self.views else None):
                yield from self.views
        yield Footer()

    def on_mount(self) -> None:
        self.theme = "ansi-dark"  # the terminal's own colours: light or dark
        self.query_one("#banner").display = False
        # 16 columns (app.tcss) hold every title but "Command Center": widen for
        # the longest, and no more, so the other screens keep their room.
        self.query_one("#sidebar").styles.width = max(
            16, 1 + max(map(len, self._menu(self.first)), default=0))
        self._draw_header()
        if self.views:
            self.action_show(self.first)
        self._remember_repo(bump=True)
        self._read_engine()
        self.set_interval(self.refresh_s, self.refresh_all)

    # --- screens ------------------------------------------------------------

    def _menu(self, current: int) -> list[str]:
        return [f"{'▶' if i == current else ' '} {i + 1} {s['title']}"
                for i, s in enumerate(self.found)]

    def action_show(self, index: int) -> None:
        if not 0 <= index < len(self.views):
            return
        view = self.views[index]
        self.query_one(ContentSwitcher).current = view.id
        sidebar = self.query_one("#sidebar", OptionList)
        for i, prompt in enumerate(self._menu(index)):
            sidebar.replace_option_prompt_at_index(i, prompt)
        sidebar.highlighted = index
        # After the switch has made the view visible, or it cannot take focus.
        self.call_after_refresh(self._focus_into, view)
        self._refresh_view(view)

    def _show_screen(self, key: str) -> None:
        for index, screen in enumerate(self.found):
            if screen["key"] == key:
                self.action_show(index)

    def action_show_projects(self) -> None:
        self._show_screen(PROJECTS_SCREEN)

    def action_show_command_center(self) -> None:
        self._show_screen(COMMAND_CENTER_SCREEN)

    def _focus_into(self, view) -> None:
        if len(self.screen_stack) > 1 or not view.display:
            return
        target = next((w for w in [view, *view.query("DataTable"), *view.query("*")]
                       if w.focusable), None)
        if target is not None:
            target.focus()

    @on(OptionList.OptionSelected, "#sidebar")
    def _picked(self, event: OptionList.OptionSelected) -> None:
        self.action_show(event.option_index)

    # --- refresh ------------------------------------------------------------

    @staticmethod
    def _refresh_view(view) -> None:
        refresh = getattr(view, "refresh_data", None)
        if view.is_mounted and callable(refresh):
            refresh()

    def refresh_all(self) -> None:
        """The header and the screen on show."""
        self._read_engine()
        self._remember_repo()
        for view in self.views:
            if view.display:
                self._refresh_view(view)

    # --- the repo -------------------------------------------------------------

    def _remember(self, path, bump: bool) -> None:
        """Only on open or a switch does a repo jump to the front of the recent
        list; a failure shows on the Projects screen, never here."""
        if self.recents is None:
            return
        try:
            self.recents.add(path, bump=bump)
        except Exception as exc:  # an unwritable home: never fatal
            self.recents.note = f"cannot write {self.recents.path}: {problem(exc)}"

    def _remember_repo(self, bump: bool = False) -> None:
        """Put the repo the app is in on the list once it is onboarded, so one
        onboarded from here is added too."""
        root = recent.repo_root(self.backend.cwd)
        if root is not None:
            self._remember(root, bump)

    def switch_repo(self, path) -> None:
        """Make `path` the repo: the backend's cwd and COMPANY_ROOT, and every
        screen read again from it. Raises, changing nothing, if it is not a
        directory."""
        self.backend.use(path)
        self.engine = self.engine_error = None
        self._remember(path, bump=True)
        for view in self.views:
            if isinstance(view, DataView):  # the rows on show belong to the old repo
                view.data = None
                view.draw()
        self._draw_header()
        self._read_engine()
        self._show_screen(HOME_SCREEN)

    def _read_engine(self) -> None:
        if not self._reading_engine:
            self._reading_engine = True
            self.run_worker(self._load_engine(), group="engine")

    async def _load_engine(self) -> None:
        try:
            self.engine = await asyncio.to_thread(self.backend.engine)
            self.engine_error = None
            # Only a successful read changes the banner: a failed one keeps it.
            self.query_one_main("#banner").display = is_free_tier(self.engine)
        except Exception as exc:  # CLIError, or anything else: never fatal
            self.engine_error = str(exc) or type(exc).__name__
        finally:
            self._reading_engine = False
        self._draw_header()

    # --- the PM --------------------------------------------------------------

    def action_start_pm(self) -> None:
        # Not while a dialog is up, or while one start is already under way.
        if not self._starting_pm and len(self.screen_stack) == 1:
            self._starting_pm = True
            self.run_worker(self._start_pm(), group="pm")

    async def _start_pm(self) -> None:
        """Confirm, then hand the terminal to `company pm` and take it back.
        Whatever goes wrong is said in a dialog: the app never exits for it."""
        said = None
        try:
            action = await asyncio.to_thread(self.backend.start_pm)
            said = action.get("refusal")
            if said is None and await self.push_screen_wait(ConfirmScreen(action)):
                with self.suspend():
                    code = self.backend.attach(action["argv"])
                if code:
                    said = f"`company pm` exited {code}."
        except Exception as exc:  # CLIError, SuspendNotSupported, OSError: never fatal
            said = f"The PM did not start: {problem(exc)}"
        finally:
            self._starting_pm = False
        if said:
            await self.push_screen_wait(NoticeScreen(said))
        self.refresh_all()

    def query_one_main(self, selector: str):
        """A widget of the main screen, even while a dialog is over it."""
        return self.screen_stack[0].query_one(selector)

    def _draw_header(self) -> None:
        engine = self.engine or {}
        if self.engine is None:
            facts = "engine: " + ("unavailable" if self.engine_error else "loading…")
        else:
            facts = (f"engine: {engine.get('engine') or 'unknown'} · sandbox: "
                     f"{(engine.get('sandbox') or {}).get('mode') or 'unknown'}")
        path = clean(self.backend.cwd)
        room = max(20, self.size.width - len("Company OS · repo: ") - 2)
        if len(path) > room:  # keep the end: it names the repo
            path = "…" + path[1 - room:]
        text = f"Company OS · repo: {path}\n{facts}"
        if self.engine_error:
            text += clean(f"\nERROR: {self.engine_error}")
        self.query_one_main("#header").update(text)

    def on_resize(self) -> None:
        if self.is_mounted and self.screen_stack[0].query("#header"):
            self._draw_header()


def main(backend, refresh_s: float = 5) -> None:
    CompanyApp(backend, refresh_s).run()
