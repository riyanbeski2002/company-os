"""The Projects screen: the machine's recent repos (tui/recent.py). Enter makes
one the app's repo; x takes a dead one off the list, after asking. Nothing is
ever removed unasked: a folder that has gone just shows as missing.
"""

from __future__ import annotations

from pathlib import Path

from textual.binding import Binding

from tui import recent
from tui.screens.setup import ConfirmScreen, NoticeScreen, problem
from tui.screens.status import DataView, clean, cut, line

DIM = "dim"


class RemoveScreen(ConfirmScreen):
    """ConfirmScreen for a change that runs no command."""

    def __init__(self, text: str):
        super(ConfirmScreen, self).__init__()
        self.text = clean(text)


class ProjectsView(DataView):
    HINT = "Enter switch to it · x remove from the list · greyed: its folder or .company/ is gone"
    BINDINGS = [Binding("x", "remove", "Remove")]

    def reader(self):
        return self.read_list

    def read_list(self) -> dict:
        """Off the UI thread: the file and one stat per entry."""
        here = recent.repo_root(self.backend.cwd) or Path(self.backend.cwd).resolve()
        entries = self.backend.recents.entries()
        return {"projects": [{**e, "current": Path(e["path"]).resolve() == here}
                             for e in entries],
                "problem": " · ".join(filter(None, (self.backend.recents.problem,
                                                    self.backend.recents.note)))}

    def _projects(self) -> list[dict]:
        return (self.data or {}).get("projects") or []

    def columns_and_rows(self):
        # Path is the one column that is cut, to what the others leave.
        fixed = [[("▶" if p["current"] else ""), line(p["name"]),
                  "missing" if p["missing"] else "yes" if p["onboarded"] else "no"]
                 for p in self._projects()]
        width = self.flex_width(fixed, ["", "Name", "Onboarded"], 12)
        rows = []
        for p, (mark, name, onboarded) in zip(self._projects(), fixed):
            style = DIM if p["missing"] else ""
            rows.append((p["path"], [(mark, "bold"), (name, style),
                                     (cut(line(p["path"]), width), style), (onboarded, style)]))
        return ["", "Name", "Path", "Onboarded"], rows

    def summary(self, shown: int) -> str:
        text = f"{shown} recent project{'' if shown == 1 else 's'}"
        if (self.data or {}).get("problem"):
            text += f" · ERROR: {self.data['problem']}"
        return text

    def empty_text(self) -> str:
        return "No recent projects yet: a repo is added when the app opens in it or onboards it."

    def open_row(self, key: str) -> None:
        try:
            self.app.switch_repo(key)
        except Exception as exc:  # a folder that has gone, or anything else: never fatal
            self.app.push_screen(NoticeScreen(
                f"Cannot switch to {clean(key)}: {problem(exc)}\n"
                "Press x to take it off the list."))

    def action_remove(self) -> None:
        key = self.selected_key()
        if key is None:
            return
        if any(p["current"] for p in self._projects() if p["path"] == key):
            # The app keeps its own repo on the list, so removing it would not last.
            self.app.push_screen(NoticeScreen("That is the repo you are in: switch to "
                                              "another one first."))
            return

        def answered(confirmed):
            if confirmed:
                try:
                    self.backend.recents.remove(key)
                except Exception as exc:
                    self.app.push_screen(NoticeScreen(f"Cannot remove it: {problem(exc)}"))
                self.refresh_data(changed=True)

        self.app.push_screen(RemoveScreen(
            f"Remove {key} from the recent projects? Nothing on disk is touched; "
            "opening or onboarding it adds it again."), answered)


SCREEN = {"key": "projects", "title": "Projects", "factory": ProjectsView}
