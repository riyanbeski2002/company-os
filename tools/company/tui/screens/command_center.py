"""The Command Center: every repo in the machine registry at a glance.

Two tabs, switched with Tab, [ and ]:
  Board  one row per repo (workers, tasks by state, blocking escalations, last
         activity, settled spend today); Enter makes it the app's repo.
  Inbox  every open escalation across repos, blocking first then oldest; Enter
         reads one, r resolves it through the same ResolutionScreen ->
         ConfirmScreen -> `company resolve` path as the Escalations screen, run
         in THAT item's repo (cwd and COMPANY_ROOT), never the app's.

Reads are per repo, three at a time, off the UI thread; each row fills in as its
read lands. A repo that cannot be read stays on the board with its error and its
last good numbers (marked stale), and its escalations stay in the inbox. Nothing
here writes: the one action is `company resolve`, shown in full and confirmed.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import DataTable, Static

from tui import recent
from tui.screens.escalations import (ConfirmScreen, EscalationDetail, ResolutionScreen,
                                     age)
from tui.screens.setup import NoticeScreen, problem
from tui.screens.status import NARROW, DataView, clean, cut, line

READERS = 3  # repos read at once: each read folds an event log
DIM = "dim"
TABS = (("board", "Board"), ("inbox", "Inbox"))

# Task states folded into the board's five counts. The rest (DRAFT, ABANDONED)
# are not work in flight and are not counted.
TASK_GROUPS = (
    ("R", ("IMPLEMENTATION_READY", "REVIEW", "QA", "SECURITY_REVIEW", "INTEGRATION")),
    ("IP", ("IN_PROGRESS", "RETRYING")),
    ("Rdy", ("PLANNED", "READY")),
    ("Done", ("DONE", "MERGED")),
    ("Blk", ("BLOCKED", "WAITING", "ESCALATED", "FAILED")),
)


def task_counts(counts: dict) -> str:
    """'R1 IP2 Rdy0 Done9 Blk1' from a RepoSummary's counts_by_state."""
    return " ".join(f"{label}{sum(counts.get(s, 0) for s in states)}"
                    for label, states in TASK_GROUPS)


def rank_inbox(records: list[dict]) -> list[dict]:
    """InboxItems {repo, name, esc, rank} from [{path, name, escalations}]:
    blocking first, then oldest first (then repo and id, so the order is
    fixed). The order portfolio.inbox gives; a test holds the two together."""
    items = [(rec["path"], rec["name"], esc) for rec in records for esc in rec["escalations"]]
    items.sort(key=lambda it: (not it[2].get("blocking"), it[2].get("raised_at") or "",
                               it[0], it[2].get("id") or ""))
    return [{"repo": path, "name": name, "esc": esc, "rank": rank}
            for rank, (path, name, esc) in enumerate(items, 1)]


def labels(paths_and_names: list[tuple[str, str]]) -> dict[str, str]:
    """A short name per repo path: the folder name, or parent/folder where two
    repos share one."""
    names = [name for _, name in paths_and_names]
    out = {}
    for path, name in paths_and_names:
        parent = path.rstrip("/").rsplit("/", 2)
        out[path] = f"{parent[-2]}/{name}" if names.count(name) > 1 and len(parent) > 2 else name
    return out


class RepoConfirmScreen(ConfirmScreen):
    """ConfirmScreen for an action that runs in another repo: the repo's path
    on the line above the argv, so there is no doubt where it will land."""

    def __init__(self, action: dict):
        super().__init__(action)
        self.command = f"in {clean(action['repo'])}\n{self.command}"


class RepoEscalationDetail(EscalationDetail):
    """EscalationDetail that says which repo the escalation is in."""

    def __init__(self, item: dict):
        super().__init__(item["esc"])
        self.heading = clean(f"{item['name']} · Escalation {item['esc'].get('id')}")
        self.body = clean(f"repo: {item['repo']}\n") + self.body


class CommandCenterView(DataView):
    DEFAULT_CSS = """
    CommandCenterView .tabs { height: auto; padding: 0 1; }
    CommandCenterView .problems { height: auto; max-height: 4; padding: 0 1;
        color: ansi_red; text-style: bold; }
    """
    HINTS = {"board": "Enter open that repo · R refresh · Tab [ ] tabs",
             "inbox": "Enter details · r resolve in its repo · R refresh · Tab [ ] tabs"}
    BINDINGS = [Binding("tab", "tab(1)", "Tab", show=False),
                Binding("shift+tab", "tab(-1)", show=False),
                Binding("right_square_bracket", "tab(1)", show=False, key_display="]"),
                Binding("left_square_bracket", "tab(-1)", show=False, key_display="["),
                Binding("R", "force_refresh", "Refresh"),
                Binding("r", "resolve", "Resolve")]

    def __init__(self, backend, **kwargs):
        super().__init__(backend, **kwargs)
        self.tab = "board"
        self.repos: dict[str, dict] = {}  # path -> what is known of that repo
        self.progress = (0, 0)  # repos read of repos to read, in the pass under way
        self.checked_at: str | None = None  # when the last complete pass finished
        self._resolving: str | None = None
        self._inbox: dict[str, dict] = {}  # row key -> InboxItem, as drawn

    def compose(self) -> ComposeResult:
        yield Static("", classes="tabs", markup=False)
        yield Static("", classes="summary", markup=False)
        yield Static("", classes="hint", markup=False)
        yield Static("", classes="error", markup=False)
        yield Static("", classes="problems", markup=False)
        yield Static("", classes="outcome", markup=False)
        yield Static("Loading…", classes="state", markup=False)
        yield DataTable(cursor_type="row")

    def on_mount(self) -> None:
        # (DataView's own on_mount runs as well, and asks for a read: refresh_data
        # below declines while this is not the screen on show.)
        for part in (".error", ".problems", ".outcome"):
            self.query_one(part).display = False
        self._draw_tabs()

    # --- reading --------------------------------------------------------------

    def refresh_data(self, *, changed: bool = False) -> None:
        """Only the screen on show reads: the app mounts every screen, and each
        repo read folds an event log. (The switcher's `current` is the one thing
        that is already right when DataView.on_mount asks, before it has hidden
        the others.)"""
        if getattr(self.parent, "current", self.id) == self.id:
            super().refresh_data(changed=changed)

    async def _read(self) -> None:
        try:
            while True:
                self._outdated = False
                await self._read_all()
                if not self._outdated:
                    break
        finally:
            self._reading = False
        self.draw()

    async def _read_all(self) -> None:
        banner = self.query_one(".error", Static)
        try:
            entries = await asyncio.to_thread(self.backend.portfolio_entries)
        except Exception as exc:  # an unreadable registry: never fatal
            kept = "showing the last successful read" if self.data is not None else "no data"
            banner.update(clean(f"ERROR: {problem(exc)} ({kept})"))
            banner.display = True
            self.draw()
            return
        banner.display = False
        self._adopt(entries)
        self.progress = (0, len(entries))
        self.draw()
        gate = asyncio.Semaphore(READERS)

        async def one(entry: dict) -> None:
            async with gate:
                try:
                    read, error = await asyncio.to_thread(self.backend.read_repo, entry), None
                except Exception as exc:  # one repo must never blank the board
                    read, error = None, problem(exc)
            self._land(entry, read, error)
            self.progress = (self.progress[0] + 1, self.progress[1])
            self.draw()

        await asyncio.gather(*(one(e) for e in entries))
        self.checked_at = datetime.now().strftime("%H:%M:%S")

    def _adopt(self, entries: list[dict]) -> None:
        """Rows for the registry as it is now, at once, before any read lands;
        what is known of a repo that is still listed is kept."""
        repos = {}
        for entry in entries:
            rec = self.repos.get(entry["path"]) or {"good": None, "good_at": None,
                                                    "escalations": [], "error": None}
            repos[entry["path"]] = {**rec, "entry": entry}
        self.repos, self.data = repos, {}

    def _land(self, entry: dict, read: dict | None, error: str | None) -> None:
        rec = self.repos.get(entry["path"])
        if rec is None:  # dropped from the registry while it was read
            return
        summary = (read or {}).get("summary")
        rec["entry"], rec["error"] = entry, error or (summary or {}).get("error")
        if rec["error"] is None:  # otherwise the last good numbers and items stay
            rec.update(good=summary, escalations=list(read["escalations"]),
                       good_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))

    # --- what a repo is -------------------------------------------------------

    @staticmethod
    def _kind(rec: dict) -> str:
        """loading | missing | not onboarded | ok | stale | unreadable. Stale is
        unreadable with a last good read to show."""
        entry = rec["entry"]
        if not entry["onboarded"]:
            return "missing" if entry["missing"] else "not onboarded"
        if rec["error"]:
            return "stale" if rec["good"] else "unreadable"
        return "ok" if rec["good"] else "loading"

    def _loading(self) -> bool:
        return self.checked_at is None or self.progress[0] < self.progress[1]

    def _failed(self) -> list[tuple[str, str]]:
        """[(label, why)] for each repo that could not be read now."""
        names = self._names()
        return [(names[path], rec["error"]) for path, rec in self.repos.items()
                if rec["error"] and self._kind(rec) in ("stale", "unreadable")]

    def _names(self) -> dict[str, str]:
        return labels([(p, rec["entry"]["name"]) for p, rec in self.repos.items()])

    def _items(self) -> list[dict]:
        names = self._names()
        return rank_inbox([{"path": p, "name": names[p], "escalations": rec["escalations"]}
                           for p, rec in self.repos.items()])

    # --- drawing ----------------------------------------------------------------

    def _draw_tabs(self) -> None:
        bar = Text()
        for key, title in TABS:
            if bar:
                bar.append("   ")
            label = title
            if key == "inbox" and self.data is not None:
                label += f" ({len(self._items())})"
            bar.append(f"[{label}]" if key == self.tab else f" {label} ",
                       style="bold" if key == self.tab else "")
        self.query_one(".tabs", Static).update(bar)
        self.query_one(".hint", Static).update(self.HINTS[self.tab])

    def draw(self) -> None:
        if not self.is_mounted:
            return
        self._draw_tabs()
        failed = self._failed() if self.tab == "inbox" else []
        banner = self.query_one(".problems", Static)
        banner.display = bool(failed)
        shown = failed[:3]
        banner.update(clean("\n".join(
            [f"{label} unreadable: {why}" for label, why in shown]
            + ([f"…and {len(failed) - 3} more repos unreadable"] if len(failed) > 3 else []))))
        super().draw()

    def columns_and_rows(self):
        return self._board() if self.tab == "board" else self._inbox_rows()

    def _numbers(self, rec: dict) -> tuple[dict | None, bool]:
        """(the summary to show, whether it is a stale one)."""
        kind = self._kind(rec)
        return (rec["good"], kind == "stale") if kind in ("ok", "stale") else (None, False)

    def _board(self):
        narrow = self.size.width < NARROW  # an 80-column terminal keeps what matters
        names = self._names()
        recs = list(self.repos.items())
        # Most recent activity first, then (a stable sort) blocking repos on top.
        recs.sort(key=lambda it: (it[1]["good"] or {}).get("last_activity") or "", reverse=True)
        recs.sort(key=lambda it: not (it[1]["good"] or {}).get("blocking_escalations"))
        now = datetime.now(timezone.utc)
        records = []
        for path, rec in recs:
            kind, (shown, stale) = self._kind(rec), self._numbers(rec)
            dim = DIM if kind in ("missing", "not onboarded", "stale") else ""
            if shown is None:
                workers = tasks = blocking = last = spend = "…" if kind == "loading" else "-"
                flag = {"missing": "missing", "not onboarded": "not onboarded",
                        "unreadable": f"unreadable: {line(rec['error'])}"}.get(kind, "")
            else:
                workers, tasks = str(shown["running_workers"]), task_counts(shown["counts_by_state"])
                blocking = str(shown["blocking_escalations"])
                last = (age(shown["last_activity"], now) + " ago"
                        if shown["last_activity"] else "-")
                spend = f"${shown['settled_spend_today']:.2f}"
                flag = (f"stale {age(rec['good_at'], now)}: unreadable: {line(rec['error'])}"
                        if stale else "")
            alarm = "bold red" if kind in ("unreadable", "stale") else ""
            hot = "bold red" if shown and shown["blocking_escalations"] else dim
            records.append((path, dim, hot, alarm or dim, line(names[path]),
                            [workers, tasks, blocking, last, spend], flag))
        if narrow:  # the flag, which carries the error, must stay in view
            fixed, headers = ([[name, cells[2], cells[3]] for *_, name, cells, _ in records],
                              ["Repo", "Blocking", "Last activity"])
        else:
            fixed, headers = ([[name, cells[0], cells[2], cells[3], cells[4]]
                               for *_, name, cells, _ in records],
                              ["Repo", "Workers", "Blocking", "Last activity", "Today $"])
        width = self.flex_width(fixed, headers, 10)
        rows = []
        for path, dim, hot, alarm, name, (workers, tasks, blocking, last, spend), flag in records:
            rows.append((path, [(cut(name, 24), hot),
                                *([] if narrow else [(workers, dim), (tasks, dim)]),
                                (blocking, hot), (last, dim),
                                *([] if narrow else [(spend, dim)]),
                                (cut(flag, width), alarm)]))
        columns = ["Repo", *([] if narrow else ["Workers", "Tasks"]), "Blocking",
                   "Last activity", *([] if narrow else ["Today $"]), "Flag"]
        return columns, rows

    def _inbox_rows(self):
        items = self._items()
        self._inbox = {}
        now = datetime.now(timezone.utc)
        records = []
        for item in items:
            esc = item["esc"]
            key = f"{item['repo']}::{esc.get('id')}"
            self._inbox[key] = item
            style = "bold red" if esc.get("blocking") else ""
            records.append((key, style, line(item["name"]), age(esc.get("raised_at"), now),
                            line(esc.get("kind")),
                            ("BLOCKING " if esc.get("blocking") else "") + line(esc.get("need")),
                            cut(line(esc.get("task")), 10 if self.size.width < NARROW else 24)))
        width = self.flex_width([[r[2], r[3], r[4], r[6]] for r in records],
                                ["Repo", "Age", "Kind", "Task"], 20)
        return ["Repo", "Age", "Kind", "Need", "Task"], [
            (key, [(name, style), (old, ""), (kind, ""), (cut(need, width), style), (task, "")])
            for key, style, name, old, kind, need, task in records]

    def summary(self, shown: int) -> str:
        loading = (f" · reading {self.progress[0]}/{self.progress[1]} repos"
                   if self._loading() and self.progress[1] else "")
        recs = [self._numbers(rec)[0] for rec in self.repos.values()]
        recs = [r for r in recs if r]
        if self.tab == "inbox":
            blocking = sum(1 for i in self._items() if i["esc"].get("blocking"))
            return f"{shown} open · {blocking} blocking{loading}"
        spend = sum(r["settled_spend_today"] for r in recs)
        text = (f"{shown} repo{'' if shown == 1 else 's'} · "
                f"{sum(r['blocking_escalations'] for r in recs)} blocking · "
                f"{sum(r['running_workers'] for r in recs)} workers · "
                f"${spend:.2f} settled today{loading}")
        if shown == 1:
            text += " · Add more repos by opening the app in them."
        if shown >= recent.MAX:
            text += f" · {shown} of {recent.MAX} (limit)"
        return text

    def empty_text(self) -> str:
        if self.tab == "board":
            return ("No repos yet. Open the app inside an onboarded repo, or onboard "
                    "this one on Setup (o).")
        if self._loading():
            return "Reading repos…"
        failed = self._failed()
        if failed:
            return (f"Nothing needs you in the {len(self.repos) - len(failed)} repos that "
                    f"could be read ✓ · {len(failed)} could not be read, see above. "
                    f"Last checked {self.checked_at}")
        return f"Nothing needs you. ✓ Last checked {self.checked_at}"

    # --- tabs and refresh ---------------------------------------------------------

    def action_tab(self, step: int) -> None:
        keys = [k for k, _ in TABS]
        self.tab = keys[(keys.index(self.tab) + step) % len(keys)]
        self.query_one(".outcome").display = False
        self._drawn = None
        self.draw()

    def action_force_refresh(self) -> None:
        self.refresh_data(changed=True)

    def check_action(self, action: str, parameters) -> bool:
        return action != "resolve" or self.tab == "inbox"

    # --- open ---------------------------------------------------------------------

    def open_row(self, key: str) -> None:
        if self.tab == "board":
            self._switch(key)
            return
        item = self._inbox.get(key)
        if item is not None:
            def closed(answer):
                if answer == "resolve":
                    self._ask(item)

            self.app.push_screen(RepoEscalationDetail(item), closed)

    def _switch(self, path: str) -> None:
        try:
            self.app.switch_repo(path)
        except Exception as exc:  # a folder that has gone, or anything else: never fatal
            self.app.push_screen(NoticeScreen(
                f"Cannot switch to {clean(path)}: {problem(exc)}\n"
                "Press P for Projects to take it off the list."))

    # --- resolve --------------------------------------------------------------------

    def _say(self, text: str) -> None:
        outcome = self.query_one(".outcome", Static)
        outcome.update(clean(text))
        outcome.display = True

    def action_resolve(self) -> None:
        item = self._inbox.get(self.selected_key() or "")
        if item is None:
            self._say("No escalation selected.")
        else:
            self._ask(item)

    def _ask(self, item: dict) -> None:
        esc, repo = item["esc"], item["repo"]
        if self._resolving:
            self._say(f"Still resolving {self._resolving}; wait for it to finish.")
            return

        def typed(text):
            if text is None:
                return
            try:
                action = self.backend.resolve(esc["id"], text, repo=repo)
            except Exception as exc:
                self._say(f"ERROR: cannot resolve {esc['id']}: {problem(exc)}")
                return
            if action.get("refusal"):
                self.app.push_screen(NoticeScreen(action["refusal"]))
                return

            def answered(run):
                if run and not self._resolving:
                    self._resolving = f"{esc['id']} in {item['name']}"
                    self._say(f"Resolving {self._resolving}…")
                    self.run_worker(self._execute(item, action), group="execute")

            self.app.push_screen(RepoConfirmScreen(action), answered)

        # The dialog titles itself from the id: name the repo there too. Only
        # what is shown differs; the command is built from the real escalation.
        shown = {**esc, "id": f"{esc.get('id')} in {item['name']}"}
        self.app.push_screen(ResolutionScreen(shown), typed)

    async def _execute(self, item: dict, action: dict) -> None:
        what = f"{item['esc'].get('id')} in {item['name']}"
        try:
            result = await asyncio.to_thread(self.backend.execute, action["argv"],
                                             repo=action["repo"])
        except Exception as exc:  # never fatal: say what happened
            self._say(f"ERROR: resolving {what} failed: {problem(exc)}")
        else:
            if result["exit_code"] == 0:
                self._say(f"Resolved {what}.")
            else:
                output = (result.get("stderr") or "").strip() or \
                    (result.get("stdout") or "").strip()
                self._say(f"ERROR: resolving {what} failed (exit {result['exit_code']}): "
                          f"{output.splitlines()[-1] if output else 'no output'}")
        finally:
            self._resolving = None
        self.refresh_data(changed=True)


SCREEN = {"key": "command_center", "title": "Command Center", "factory": CommandCenterView}
