"""Launch screen: the tasks and gate groups that can be launched, a sheet per
launch, and the launch itself once its id has been typed exactly.

A launch is not offered, and the sheet says why, when the engine or the role's
harness cannot launch, the repo is not shown to be eligible for the role's
provider, or another session holds the orchestrator lock. All of it is read
again after the id is typed, and nothing launches if the sheet would now read
differently. The CLI stays the authority: it repeats its own checks and may
still refuse.

A read that fails, or a payload that lacks a key, refuses the launch inline and
never takes the app down. Titles, routing names and errors are partly written by
workers or the repo: all of it goes through status.line() or status.clean()."""

from __future__ import annotations

import asyncio
import re

from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.widgets import DataTable, Input, Static

# After textual: without it, `company tui --check` must name textual as missing.
from rich.text import Text

from tui.screens.setup import (CONSENT_COMMAND, UNKNOWN, Dialog, Reloading, command_line,
                               eligible, field, mapping, problem, run_confirmed, yes_no)
from tui.screens.status import clean, line

WHY = "launched from company tui"
LEVELS = ("PUBLIC", "INTERNAL", "CONFIDENTIAL", "SECRET")  # providers.LEVELS
GATE_ROLES = {"review": "code-reviewer", "qa": "qa-engineer",
              "security": "security-reviewer"}
# Statuses a task rests in while it still needs its implementer. A task with a
# failed gate needs one too, whatever its status says.
WAITING_FOR_WORK = {"PLANNED", "READY", "WAITING", "BLOCKED", "FAILED", "RETRYING",
                    "ESCALATED"}
CLOSED = {"DONE", "MERGED", "ABANDONED"}


def launchable(tasks: list[dict]) -> list[dict]:
    """{kind, id, role, state, title} rows, by what `company status` shows:
    tasks whose implementer can be launched, then gate groups with a gate still
    to pass. `company run` and `gate-group` apply the full preflight."""
    by_id = {t["id"]: t for t in tasks}

    def met(dep):  # as `company run`: finished, or a contract published
        other = by_id.get(dep) or {}
        return other.get("status") in ("DONE", "MERGED", "INTEGRATION") or bool(other.get("contracts"))

    rows = []
    for task in tasks:
        status, role = task.get("status"), _role(task.get("owner"))
        if status in CLOSED or not role or role in GATE_ROLES.values():
            continue
        if (status in WAITING_FOR_WORK or task.get("gates_failed")) \
                and all(map(met, task.get("depends_on") or [])):
            rows.append({"kind": "task", "id": task["id"], "role": role, "state": status,
                         "title": task.get("title") or ""})

    groups: dict[str, list[dict]] = {}
    for task in tasks:
        if task.get("gate_group"):
            groups.setdefault(task["gate_group"], []).append(task)
    for group, members in sorted(groups.items()):
        ready = all((m.get("evidence") or {}).get("diff")
                    and ((m.get("evidence") or {}).get("tests") or m.get("last_test_run"))
                    for m in members)
        if len(members) < 2 or len({m.get("project") for m in members}) > 1 or not ready:
            continue
        for gate, role in GATE_ROLES.items():
            pending = [m["id"] for m in members if m.get("status") not in CLOSED
                       and gate in (m.get("gates") or [])
                       and not (m.get("evidence") or {}).get(gate)
                       and not (m.get("evidence") or {}).get(f"{gate}_waiver")]
            if pending:
                rows.append({"kind": "gate", "id": group, "role": role,
                             "state": f"{gate} pending",
                             "title": "gate group: " + ", ".join(pending)})
    return rows


def _role(owner: str | None) -> str | None:
    """An owner is a role, or a worker id: the role plus the task number."""
    return re.sub(r"-\d+$", "", owner) if owner else None


def classification_check(name: str, row: dict | None, engine: dict) -> tuple[bool, str]:
    """(allowed, what was checked) for the provider a role is routed to. The
    CLI reports consent and classification only through `engine status`, for the
    engine's provider; what that cannot show for this one is refused."""
    if name == "native":
        return True, "native login: no classification check"
    if row is None:
        return False, f"provider {name} is not defined in providers.yaml"
    said = str(engine.get("eligibility") or UNKNOWN)
    used = mapping(engine.get("provider")).get("name")
    mine = used == name
    if row.get("free_tier"):
        if mine and said.startswith("free-tier consent"):
            return eligible(said), said
        return False, (f"free-tier consent for provider {name} cannot be read here "
                       f"(`engine status` reports {used or UNKNOWN})")
    top = row.get("max_classification")
    found = re.match(r"classification (\w+) versus", said)
    if not found or found.group(1) not in LEVELS or top not in LEVELS:
        return False, (f"this project's classification could not be checked against "
                       f"{name}'s ceiling {top} (engine status says: {said})")
    ok = LEVELS.index(found.group(1)) <= LEVELS.index(top)
    return ok, (f"classification {found.group(1)} versus provider ceiling {top}: "
                + ("ok" if ok else "ABOVE the ceiling"))


def plan(backend, item: dict) -> dict:
    """Read everything one launch depends on: {item, argv, reasons, confirm_text,
    sheet}. `reasons` empty means the launch may be offered. A payload that
    lacks something a check needs is a reason; a failed read raises."""
    engine, routing = mapping(backend.engine()), mapping(backend.harnesses())
    build = backend.run_task if item["kind"] == "task" else backend.gate_group
    action = build(item["id"], item["role"], WHY)
    role, reasons = item["role"], []

    if engine.get("launchable") is not True:
        said = engine.get("reasons")
        reasons.append(f"engine {field(engine, 'engine')} cannot launch: "
                       + ("; ".join(map(str, said)) if isinstance(said, list) and said
                          else "launchability unknown"))
    harness = mapping(routing.get("roles")).get(role) or routing.get("default")
    row = mapping(mapping(routing.get("harnesses")).get(harness))
    if row.get("launchable") is not True:
        reasons.append(f"harness {harness or UNKNOWN} cannot launch: "
                       + "; ".join(map(str, row.get("reasons") or ["not in harness.yaml"])))

    providers = routing.get("providers")
    base_url = UNKNOWN  # where the prompts would go
    if not isinstance(providers, dict):
        provider, allowed = UNKNOWN, False
        check = ("; ".join(map(str, routing.get("problems") or []))
                 or "providers.yaml could not be read")
    else:
        name = mapping(providers.get("roles")).get(role) or providers.get("default")
        if not name:
            provider, allowed = UNKNOWN, False
            check = "no provider is reported for this role"
        else:
            spec = mapping(providers.get("providers")).get(name)
            spec = spec if isinstance(spec, dict) else None
            allowed, check = classification_check(name, spec, engine)
            provider = str(name)
            if name == "native":
                base_url = "none (native login)"
            if spec:
                if "base_url" in spec:
                    base_url = spec["base_url"] or "none declared"
                key = yes_no(spec, "key_set")
                top = spec.get("max_classification") or (
                    "none: free tier" if spec.get("free_tier") else UNKNOWN)
                provider += (f" (trust {field(spec, 'trust')}, ceiling {top}"
                             + (f", key set: {key}" if "key_set" in spec else "") + ")")
    if not allowed:
        fix = f". Run in a terminal: {CONSENT_COMMAND}" if "free-tier" in check else ""
        reasons.append(f"repo not eligible for the provider: {check}{fix}")
    argv = action.get("argv")
    if "refusal" in action:
        reasons.append(f"orchestrator lock held by {action.get('holder') or UNKNOWN}: "
                       f"{action['refusal']}")
    elif not argv:
        reasons.append("no command was built")
    # The id and the role come from the event log. One that cannot be shown
    # exactly as it would run cannot be confirmed.
    if argv and any(line(part) != part for part in argv):
        reasons.append("the command holds control characters, line breaks or irregular "
                       "spacing, so it cannot be shown exactly")
    reasons = [line(r) for r in reasons]

    sandbox = mapping(engine.get("sandbox"))
    confined = yes_no(sandbox, "network_confined")
    if harness != engine.get("engine"):
        confined = f"not reported for harness {harness or UNKNOWN}"
    kind = "Task" if item["kind"] == "task" else "Gate group"
    sheet = [f"{kind}: {line(item['id'])}",
             f"role: {line(role)}",
             f"harness: {line(harness or UNKNOWN)}",
             f"provider: {line(provider)}",
             f"base_url: {line(base_url)}",
             f"sandbox: {field(sandbox, 'mode')}, network confined: {line(confined)}",
             f"classification check: {line(check)}",
             "command: " + (command_line(argv) if argv else "none built"),
             # Last and labelled: a long title cannot pose as a line above the command.
             f"title: {line(item['title'])}"]
    if reasons:
        sheet += ["", "LAUNCH NOT OFFERED:"] + [f"- {r}" for r in reasons]
    return {"item": item, "argv": None if reasons else argv, "reasons": reasons,
            "confirm_text": clean(action.get("confirm_text") or ""),
            "sheet": "\n".join(sheet)}


def recheck(backend, shown: dict) -> list[str]:
    """Why the confirmed launch must not run any more: everything the sheet
    showed is read again. Empty means nothing has changed."""
    listed = shown["item"] in launchable(backend.status()["tasks"])
    fresh = plan(backend, shown["item"])
    changes = list(fresh["reasons"])
    if not listed:
        changes.append("`company status` no longer lists this launch as it was shown")
    if any(fresh[part] != shown[part] for part in ("sheet", "argv", "confirm_text")):
        before = shown["sheet"].split("\n")
        new = [f"now {row}" for row in fresh["sheet"].split("\n")
               if row and row not in before and not row.startswith(("- ", "LAUNCH "))]
        changes += new or ([] if changes else ["the details of the launch differ"])
    return changes


class LaunchSheet(Dialog):
    """One launch. With no reason against it, an input that answers yes only to
    the exact id; otherwise there is nothing to confirm with."""

    BINDINGS = [("escape", "cancel", "Close")]
    DEFAULT_CSS = """
    LaunchSheet { align: center middle; }
    LaunchSheet > Vertical { width: 95%; max-width: 100; height: 95%;
        padding: 0 1; background: $surface; border: thick $primary; }
    LaunchSheet VerticalScroll { height: 1fr; }
    LaunchSheet #sheet-hint { height: auto; }
    """

    def __init__(self, plan: dict):
        super().__init__()
        self.plan = plan

    def compose(self) -> ComposeResult:
        target = line(self.plan["item"]["id"])
        offered = not self.plan["reasons"]
        text = self.plan["sheet"]
        if offered:
            text += f"\n\n{self.plan['confirm_text']}"
        with Vertical():
            with VerticalScroll():
                yield Static(text, id="sheet-text", markup=False)
            yield Static(f"Type {target} and press Enter to launch. Esc cancels."
                         if offered else "Esc closes.", id="sheet-hint", markup=False)
            if offered:
                yield Input(placeholder=target, id="sheet-id")

    def on_mount(self):
        for box in self.query(Input):
            box.focus()

    def on_input_submitted(self, event: Input.Submitted):
        target = self.plan["item"]["id"]
        if not self.plan["reasons"] and event.value == target:
            self.answer(True)
        else:
            self.query_one("#sheet-hint", Static).update(
                f"That is not {line(target)}: nothing was launched. Type it exactly, "
                "or Esc.")


class LaunchView(Reloading, Vertical):
    BINDINGS = [("ctrl+r", "reload", "Refresh")]
    DEFAULT_CSS = """
    LaunchView DataTable { height: 1fr; }
    LaunchView VerticalScroll { height: auto; max-height: 50%; }
    """

    def __init__(self, backend, **kwargs):
        super().__init__(**kwargs)
        self.backend = backend
        self._items: dict[str, dict] = {}
        self._busy = False

    def compose(self) -> ComposeResult:
        yield Static("Reading tasks...", id="launch-list", markup=False)
        yield DataTable(id="launch-table", cursor_type="row")
        with VerticalScroll():
            yield Static("", id="launch-result", markup=False)

    def on_mount(self):
        self.query_one(DataTable).add_columns("id", "role", "state", "title")

    def on_show(self):
        self.query_one(DataTable).focus()

    async def _load(self):
        header = self.query_one("#launch-list", Static)
        try:
            status = await asyncio.to_thread(self.backend.status)
            rows = launchable(status["tasks"])
            self._show(rows)
        except Exception as exc:  # CLIError, or anything else: never fatal
            # Old rows must not stay selectable once they cannot be trusted.
            self._show([])
            header.update(clean(f"[error] {problem(exc)}\nctrl+r retries."))
            return
        header.update("Enter opens a launch sheet; nothing runs until its id is typed."
                      if rows else "Nothing can be launched right now. ctrl+r refreshes.")

    def _show(self, rows: list[dict]):
        items = {f"{r['kind']}:{r['id']}:{r['role']}": r for r in rows}
        if items == self._items:
            return  # a periodic refresh must not move the cursor
        table = self.query_one(DataTable)
        current = list(self._items)[table.cursor_row:table.cursor_row + 1]
        self._items = items
        table.clear()
        for key, r in items.items():
            table.add_row(*(Text(line(r[c])) for c in ("id", "role", "state", "title")),
                          key=key)
        if current and current[0] in items:
            table.move_cursor(row=list(items).index(current[0]))

    def on_data_table_row_selected(self, event: DataTable.RowSelected):
        item = self._items.get(event.row_key.value)
        if item and not self._busy:
            self._busy = True
            self.run_worker(self._open(item), group="launch-open")

    def _say(self, text: str):
        self.query_one("#launch-result", Static).update(clean(text))

    def _failed(self, item: dict, exc: Exception):
        self._say(f"[error] not launching {line(item['id'])}: {problem(exc)}")

    async def _open(self, item: dict):
        self._say(f"Checking {line(item['id'])}...")
        try:
            shown = await asyncio.to_thread(plan, self.backend, item)
        except Exception as exc:
            self._busy = False
            self._failed(item, exc)
            return
        self._say("")

        def answered(confirmed):
            if confirmed:
                self.run_worker(self._launch(shown), group="launch-run")
            else:
                self._busy = False
                self._say(f"{line(item['id'])}: nothing was launched.")

        self.app.push_screen(LaunchSheet(shown), answered)

    async def _launch(self, shown: dict):
        item = shown["item"]
        target = line(item["id"])
        try:
            self._say(f"Checking {target} again...")
            # The lock, the routing or the engine may have changed while the sheet
            # was open, and a plain terminal gets no lock check from the CLI itself.
            try:
                changes = await asyncio.to_thread(recheck, self.backend, shown)
            except Exception as exc:
                self._failed(item, exc)
            else:
                if changes:
                    self._say("\n".join([f"{target}: nothing was launched, the checks "
                                         "changed:", *changes]))
                else:
                    self._say(f"Launching {target}...")
                    self._say(await run_confirmed(self.backend, shown["argv"]))
        finally:
            self._busy = False
        self.refresh_data()  # launched or refused, the list may be out of date


SCREEN = {"key": "launch", "title": "Launch", "factory": LaunchView}
