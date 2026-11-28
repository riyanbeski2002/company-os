"""The Status screen: every task from `company status --json`.

Also home to what the table screens share: DataView (a table fed by one backend
read that runs off the UI thread), DetailScreen and the text helpers.
"""

from __future__ import annotations

import asyncio
import re

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import DataTable, Input, Static

# After textual: without it, `company tui --check` must name textual as missing.
from rich.cells import cell_len
from rich.text import Text

# Control and bidirectional-override characters.
_UNSAFE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f‎‏‪-‮⁦-⁩]")


def clean(value) -> str:
    """Company state is partly written by workers: show control characters as
    visible escapes, so none of them reaches or rearranges the terminal."""
    return _UNSAFE.sub(lambda m: repr(m.group())[1:-1], str(value))


def line(value) -> str:
    """`value` as one clean line, for a table cell. None and "" show as '-'."""
    return clean(" ".join(str(value).split())) if value not in (None, "") else "-"


NARROW = 90  # a view narrower than this (an 80-column terminal) abbreviates


def cut(text: str, width: int) -> str:
    return text if len(text) <= width else text[:width - 1] + "…"


class Dialog(ModalScreen):
    """The app's own bindings stop at a modal screen, so q is bound again."""

    BINDINGS = [Binding("q", "app.quit", "Quit")]


class DetailScreen(Dialog):
    """A scrollable, read-only text over the current screen."""

    BINDINGS = [Binding("escape,enter", "close", "Close")]

    def __init__(self, title: str, body: str, hint: str = "Esc close · ↑↓ scroll · q quit"):
        super().__init__()
        self.heading, self.body, self.hint = title, body, hint

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog tall"):
            yield Static(self.heading, classes="title", markup=False)
            with VerticalScroll(classes="body"):
                yield Static(self.body, id="detail-body", markup=False)
            yield Static(self.hint, classes="hint", markup=False)

    def on_mount(self) -> None:
        self.query_one(VerticalScroll).focus()

    def action_close(self) -> None:
        self.dismiss(None)


class DataView(Vertical):
    """A table fed by one read verb. Subclasses define `reader()` (the blocking
    call, bound to what is on show now), `columns_and_rows()`, `summary()`,
    `empty_text()` and `open_row(key)`."""

    HINT = ""

    def __init__(self, backend, **kwargs):
        super().__init__(**kwargs)
        self.backend = backend
        self.data: dict | None = None
        self._reading = False
        self._outdated = False
        self._drawn = None

    def compose(self) -> ComposeResult:
        yield Static("", classes="summary", markup=False)
        yield Static(self.HINT, classes="hint", markup=False)
        yield Static("", classes="error", markup=False)
        yield Static("Loading…", classes="state", markup=False)
        yield DataTable(cursor_type="row")

    def on_mount(self) -> None:
        self.query_one(".error").display = False
        self.refresh_data()

    def on_resize(self) -> None:
        self.draw()

    # --- reading ------------------------------------------------------------

    def refresh_data(self, *, changed: bool = False) -> None:
        """Start one read off the UI thread. A read already running is never
        doubled; `changed` says its answer is out of date, so it reads again."""
        if self._reading:
            self._outdated = self._outdated or changed
            return
        self._reading = True
        self.run_worker(self._read(), group="read")

    async def _read(self) -> None:
        try:
            while True:
                self._outdated = False
                try:
                    data, error = await asyncio.to_thread(self.reader()), None
                except Exception as exc:  # CLIError, or anything else: never fatal
                    data, error = None, str(exc) or type(exc).__name__
                if not self._outdated:
                    break
        finally:
            self._reading = False
        if error is None:
            self.data = data
        banner = self.query_one(".error", Static)
        banner.display = error is not None
        if error is not None:
            kept = "showing the last successful read" if self.data is not None else "no data"
            banner.update(clean(f"ERROR: {error} ({kept})"))
        self.draw()

    # --- drawing ------------------------------------------------------------

    def selected_key(self) -> str | None:
        table = self.query_one(DataTable)
        if not table.row_count:
            return None
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value

    def draw(self) -> None:
        """Rebuild the table only when its content changed, keeping the cursor
        on the same row."""
        if not self.is_mounted:
            return
        state = self.query_one(".state", Static)
        if self.data is None:
            failed = self.query_one(".error").display
            state.update("" if failed else "Loading…")
            state.display = not failed
            self.query_one(".summary", Static).update("")
            self.query_one(DataTable).clear()
            self._drawn = None
            return
        columns, rows = self.columns_and_rows()
        self.query_one(".summary", Static).update(clean(self.summary(len(rows))))
        state.display = not rows
        state.update("" if rows else clean(self.empty_text()))
        if (columns, rows) == self._drawn:
            return
        self._drawn = (columns, rows)
        table = self.query_one(DataTable)
        selected, scroll_x = self.selected_key(), table.scroll_x
        table.clear(columns=True)
        for i, header in enumerate(columns):
            # An explicit width: textual can paint a rebuilt table before it has
            # measured it, and then keeps showing header-wide columns.
            table.add_column(header, width=max(
                map(cell_len, [header, *(cells[i][0] for _, cells in rows)])))
        for key, cells in rows:
            table.add_row(*(Text(text, style=style) for text, style in cells), key=key)
        keys = [key for key, _ in rows]
        if selected in keys:
            table.move_cursor(row=keys.index(selected))
        table.scroll_to(x=scroll_x, animate=False)

    def flex_width(self, rows: list[list[str]], headers: list[str], minimum: int) -> int:
        """What is left of the width for the one column that gets truncated,
        after the fixed columns (each cell is padded by one on both sides)."""
        used = sum(max(map(len, [header, *(row[i] for row in rows)]))
                   for i, header in enumerate(headers))
        return max(minimum, self.size.width - used - 2 * (len(headers) + 1) - 2)

    @on(DataTable.RowSelected)
    def _row_selected(self, event: DataTable.RowSelected) -> None:
        self.open_row(event.row_key.value)


# --- status -----------------------------------------------------------------

FLAGS = (("stalled", "STALLED", "bold red"), ("early_warning", "EARLY", "bold magenta"))
SHORT_STATUS = {"IMPLEMENTATION_READY": "IMPL_READY", "SECURITY_REVIEW": "SEC_REVIEW"}
MARKS = {"passed": "✓", "failed": "✗", "pending": "○", "waived": "⊘"}  # render.MARK's


def gate_state(task: dict, gate: str) -> str:
    """passed | waived | failed | pending, from the fields `status --json`
    prints, in `company status`'s order. A pass here is a recorded one: only
    the CLI holds the key that checks its signature."""
    evidence = task.get("evidence") or {}
    if evidence.get(gate):
        return "passed"
    if (evidence.get(f"{gate}_waiver") or {}).get("signed"):
        return "waived"
    return "failed" if gate in (task.get("gates_failed") or {}) else "pending"


def gate_cell(task: dict) -> str:
    """e.g. 'R✓ Q✗ S○' (review, qa, security)."""
    return " ".join(f"{str(g)[:1].upper()}{MARKS[gate_state(task, g)]}"
                    for g in task.get("gates") or []) or "-"


def fields(value, indent: int = 0) -> list[str]:
    """Nested JSON as indented text. Gate signatures are noise and left out."""
    pad = "  " * indent
    if isinstance(value, dict):
        pairs = [(f"{k}:", v) for k, v in value.items() if not str(k).endswith("_sig")]
    elif isinstance(value, list):
        pairs = [("-", v) for v in value]
    else:
        return [pad + clean(value)]
    out = []
    for label, item in pairs:
        if isinstance(item, (dict, list)) and item:
            out += [pad + clean(label), *fields(item, indent + 1)]
        else:
            empty = item is None or item == [] or item == {}
            out.append(f"{pad}{clean(label)} {'-' if empty else clean(item)}")
    return out


class StatusView(DataView):
    HINT = ("Enter details · / filter by status · gates R/Q/S: "
            "✓ passed ✗ failed ○ pending ⊘ waived")
    BINDINGS = [Binding("slash", "filter", "Filter", key_display="/"),
                Binding("escape", "clear_filter", "Clear filter", show=False)]

    def __init__(self, backend, **kwargs):
        super().__init__(backend, **kwargs)
        self.status_filter = ""

    def compose(self) -> ComposeResult:
        yield Input(placeholder="status contains… (Enter apply, Esc clear)", id="filter")
        yield from super().compose()

    def on_mount(self) -> None:
        self.query_one("#filter").display = False

    def reader(self):
        return self.backend.status

    def _tasks(self) -> list[dict]:
        return (self.data or {}).get("tasks") or []

    def _shown(self) -> list[dict]:
        wanted = self.status_filter.strip().lower()
        return [t for t in self._tasks() if wanted in str(t.get("status", "")).lower()]

    def columns_and_rows(self):
        narrow = self.size.width < NARROW
        records = []
        for task in self._shown():
            flag, style = next(((word, style) for key, word, style in FLAGS
                                if task.get("id") in (self.data.get(key) or {})), ("-", ""))
            ident, status = line(task.get("id")), line(task.get("status"))
            if narrow:  # Enter shows both in full
                ident, status = cut(ident, 12), SHORT_STATUS.get(status, status)
            gates = gate_cell(task)
            records.append((task, [(ident, style), (flag, style), (status, ""),
                                   (gates, "red" if MARKS["failed"] in gates else "")]))
        columns = ["ID", "Flag", "Status", "Gates"]
        if narrow and all(cells[1][0] == "-" for _, cells in records):
            columns.remove("Flag")
            records = [(task, [cells[0], *cells[2:]]) for task, cells in records]
        # Title takes what is left; on a narrow terminal Owner scrolls off.
        fixed = [[text for text, _ in cells] + ([] if narrow else [line(task.get("owner"))])
                 for task, cells in records]
        width = self.flex_width(fixed, columns + ([] if narrow else ["Owner"]), 12)
        rows = [(task.get("id"), [*cells, (cut(line(task.get("title")), width), ""),
                                  (line(task.get("owner")), "")])
                for task, cells in records]
        return [*columns, "Title", "Owner"], rows

    def summary(self, shown: int) -> str:
        data = self.data
        text = (f"Progress: {data.get('progress') or 'unknown'} · {len(self._tasks())} tasks"
                f" · {len(data.get('stalled') or {})} stalled"
                f" · {len(data.get('early_warning') or {})} early warning")
        if self.status_filter.strip():
            text += f" · filter '{self.status_filter.strip()}': {shown} shown"
        return text

    def empty_text(self) -> str:
        if not self._tasks():
            return "No tasks yet."
        return f"No task has a status containing '{self.status_filter.strip()}'."

    def open_row(self, key: str) -> None:
        task = next((t for t in self._tasks() if t.get("id") == key), None)
        if task is None:
            return
        notes = [f"{word}: {clean(why)}" for source, word, _ in FLAGS
                 if (why := (self.data.get(source) or {}).get(key))]
        moved = (self.data.get("branch_moved_after_ready") or {}).get(key)
        if moved:
            notes.append(clean(f"BRANCH MOVED after IMPLEMENTATION_READY: ready "
                               f"{moved.get('ready')}, tip {moved.get('tip')}"))
        gates = [f"  {clean(g)}: {gate_state(task, g)}" for g in task.get("gates") or []]
        if gates:
            notes += ["Gates (as recorded; `company gates` verifies signatures):", *gates]
        body = "\n".join([*notes, "", *fields(task)] if notes else fields(task))
        self.app.push_screen(DetailScreen(f"Task {clean(key)}", body))

    # --- filter -------------------------------------------------------------

    def action_filter(self) -> None:
        box = self.query_one("#filter", Input)
        box.display = True
        box.focus()

    def action_clear_filter(self) -> None:
        box = self.query_one("#filter", Input)
        box.value = ""
        self._close_filter()

    def _close_filter(self) -> None:
        self.query_one(DataTable).focus()
        self.query_one("#filter").display = False

    @on(Input.Changed, "#filter")
    def _filter_changed(self, event: Input.Changed) -> None:
        self.status_filter = event.value
        self.draw()

    @on(Input.Submitted, "#filter")
    def _filter_submitted(self) -> None:
        self._close_filter()


SCREEN = {"key": "status", "title": "Status", "factory": StatusView}
