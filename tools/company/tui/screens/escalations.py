"""The Escalations screen: what is waiting on a human, and the one change this
screen can make, `company resolve`, run only after its exact argv is confirmed.
"""

from __future__ import annotations

import asyncio
import shlex
from datetime import datetime, timezone

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, DataTable, Input, Static

from tui.screens.status import (NARROW, DataView, DetailScreen, Dialog, clean, cut,
                                line)


def age(ts, now: datetime | None = None) -> str:
    try:
        then = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return "?"
    seconds = max(0, int(((now or datetime.now(timezone.utc)) - then).total_seconds()))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def describe(esc: dict) -> str:
    lines = [f"status: {esc.get('status') or '-'}"
             + (" · BLOCKING" if esc.get("blocking") and esc.get("status") == "open" else ""),
             f"kind: {esc.get('kind') or '-'}",
             f"task: {esc.get('task') or '-'}",
             f"project: {esc.get('project') or '-'}",
             f"raised: {esc.get('raised_at') or '-'} by {esc.get('raised_by') or '-'}",
             "", "Need:", str(esc.get("need") or "-")]
    if esc.get("detail"):
        lines += ["", "Detail:", str(esc["detail"])]
    if esc.get("options"):
        lines += ["", "Options:",
                  *(f"  {i}. {o}" for i, o in enumerate(esc["options"], 1))]
    if esc.get("commands"):
        lines += ["", "Commands (shown only, never run from here):",
                  *(f"  $ {c}" for c in esc["commands"])]
    if esc.get("status") == "resolved":
        lines += ["", f"Resolution (by {esc.get('resolved_by') or '-'} at "
                      f"{esc.get('resolved_at') or '-'}):", str(esc.get("resolution") or "-")]
    return clean("\n".join(lines))


class EscalationDetail(DetailScreen):
    """Dismisses with 'resolve' when the reader asks to answer it."""

    BINDINGS = [Binding("r", "resolve", "Resolve")]

    def __init__(self, esc: dict):
        self.resolvable = esc.get("status") == "open"
        hint = ("r resolve · " if self.resolvable else "") + "Esc close · ↑↓ scroll · q quit"
        super().__init__(clean(f"Escalation {esc.get('id')}"), describe(esc), hint)

    def check_action(self, action: str, parameters) -> bool:
        return action != "resolve" or self.resolvable

    def action_resolve(self) -> None:
        self.dismiss("resolve")


class ResolutionScreen(Dialog):
    """Dismisses with the typed resolution, or None when cancelled."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, esc: dict):
        super().__init__()
        self.esc = esc

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(clean(f"Resolve {self.esc.get('id')}"), classes="title", markup=False)
            with VerticalScroll(classes="body short"):
                yield Static(describe(self.esc), markup=False)
            yield Input(placeholder="Your resolution", id="resolution")
            yield Static("", classes="error", markup=False)
            yield Static("Enter to review the command · Esc cancel", classes="hint")

    def on_mount(self) -> None:
        self.query_one(".error").display = False
        self.query_one(Input).focus()

    @on(Input.Submitted)
    def _submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        problem = None
        if not text:
            problem = "Type a resolution, or press Esc to cancel."
        elif clean(text) != text:  # the confirmation must show exactly what runs
            problem = "Remove the control or text-direction characters."
        if problem is None:
            self.dismiss(text)
            return
        error = self.query_one(".error", Static)
        error.update(f"ERROR: {problem}")
        error.display = True

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmScreen(Dialog):
    """Shows one action's exact command. Dismisses True only on 'y' or the Run
    button; Cancel has the focus, so a repeated Enter runs nothing."""

    BINDINGS = [Binding("y", "answer(True)", "Run"),
                Binding("n,escape", "answer(False)", "Cancel"),
                Binding("left", "app.focus_previous", show=False),
                Binding("right", "app.focus_next", show=False)]

    def __init__(self, action: dict):
        super().__init__()
        self.pending = action
        self.command = clean(shlex.join(["company", *action["argv"]]))

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static("Run this command?", classes="title")
            with VerticalScroll(classes="body"):
                yield Static(self.command, id="command", markup=False)
                yield Static(clean("\n" + self.pending["confirm_text"]), markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Cancel (n)", id="cancel", compact=True)
                yield Button("Run (y)", id="confirm", compact=True)
            yield Static("Tab moves between buttons · ↑↓ scroll after Shift+Tab",
                         classes="hint")

    def on_mount(self) -> None:
        self.query_one("#cancel", Button).focus()

    def action_answer(self, run: bool) -> None:
        self.dismiss(run)

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm")


class EscalationsView(DataView):
    HINT = "Enter details · r resolve · a open/all"
    BINDINGS = [Binding("r", "resolve", "Resolve"),
                Binding("a", "toggle_all", "Open/all")]

    def __init__(self, backend, **kwargs):
        super().__init__(backend, **kwargs)
        self.which = "open"
        self._resolving: str | None = None  # the escalation being resolved

    def compose(self) -> ComposeResult:
        yield Static("", classes="outcome", markup=False)
        yield from super().compose()

    def on_mount(self) -> None:
        self.query_one(".outcome").display = False

    def reader(self):
        which = self.which
        return lambda: self.backend.escalations(which)

    def _items(self) -> list[dict]:
        return (self.data or {}).get("escalations") or []

    def _find(self, key: str | None) -> dict | None:
        return next((e for e in self._items() if e.get("id") == key), None)

    def columns_and_rows(self):
        columns = ["ID", "Kind", "Need", "Task", "Age"]
        records = []
        task_width = 10 if self.size.width < NARROW else 24  # so Age stays in view
        for esc in self._items():
            mark, style = "", ""
            if esc.get("status") == "resolved":
                mark = "RESOLVED "
            elif esc.get("blocking"):
                mark, style = "BLOCKING ", "bold red"
            records.append((esc.get("id"), style, line(esc.get("id")), line(esc.get("kind")),
                            mark + line(esc.get("need")),
                            cut(line(esc.get("task")), task_width),
                            age(esc.get("raised_at"))))
        width = self.flex_width([[r[2], r[3], r[5], r[6]] for r in records],
                                ["ID", "Kind", "Task", "Age"], 20)
        return columns, [
            (key, [(ident, style), (kind, ""), (cut(need, width), style), (task, ""), (old, "")])
            for key, style, ident, kind, need, task, old in records]

    def summary(self, shown: int) -> str:
        waiting = [e for e in self._items() if e.get("status") == "open"]
        blocking = sum(1 for e in waiting if e.get("blocking"))
        head = "All escalations" if self.which == "all" else "Open escalations"
        return (f"{head}: {shown}" + (f" · {len(waiting)} open" if self.which == "all" else "")
                + f" · {blocking} blocking")

    def empty_text(self) -> str:
        return "No escalations yet." if self.which == "all" else "No open escalations."

    def open_row(self, key: str) -> None:
        esc = self._find(key)
        if esc is None:
            return
        def closed(answer):
            if answer == "resolve":
                self._ask(esc)

        self.app.push_screen(EscalationDetail(esc), closed)

    def action_toggle_all(self) -> None:
        self.which = "all" if self.which == "open" else "open"
        self.data = None  # the rows on show answer the other question
        self.query_one(".error").display = False
        self.draw()
        self.refresh_data(changed=True)

    # --- resolve ------------------------------------------------------------

    def _say(self, text: str) -> None:
        outcome = self.query_one(".outcome", Static)
        outcome.update(clean(text))
        outcome.display = True

    def action_resolve(self) -> None:
        esc = self._find(self.selected_key())
        if esc is None:
            self._say("No escalation selected.")
        else:
            self._ask(esc)

    def _ask(self, esc: dict) -> None:
        if self._resolving:
            self._say(f"Still resolving {self._resolving}; wait for it to finish.")
            return
        if esc.get("status") != "open":
            self._say(f"{esc.get('id')} is already resolved.")
            return

        def typed(text):
            if text is None:
                return
            action = self.backend.resolve(esc["id"], text)

            def answered(run):
                if run and not self._resolving:
                    self._resolving = esc["id"]
                    self._say(f"Resolving {esc['id']}…")
                    self.run_worker(self._execute(esc["id"], action["argv"]), group="execute")

            self.app.push_screen(ConfirmScreen(action), answered)

        self.app.push_screen(ResolutionScreen(esc), typed)

    async def _execute(self, esc_id: str, argv: list[str]) -> None:
        try:
            result = await asyncio.to_thread(self.backend.execute, argv)
        except Exception as exc:  # never fatal: say what happened
            self._say(f"ERROR: resolving {esc_id} failed: {exc}")
        else:
            if result["exit_code"] == 0:
                self._say(f"Resolved {esc_id}.")
            else:
                output = (result.get("stderr") or "").strip() or \
                    (result.get("stdout") or "").strip()
                self._say(f"ERROR: resolving {esc_id} failed (exit {result['exit_code']}): "
                          f"{output.splitlines()[-1] if output else 'no output'}")
        finally:
            self._resolving = None
        self.refresh_data(changed=True)


SCREEN = {"key": "escalations", "title": "Escalations", "factory": EscalationsView}
