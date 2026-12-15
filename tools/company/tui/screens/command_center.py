"""The Command Center: every repo in the machine registry at a glance.

Four tabs, switched with Tab, [ and ]:
  Board    one row per repo (workers, tasks by state, blocking escalations, last
           activity, settled spend today); Enter makes it the app's repo.
  Inbox    every open escalation across repos, blocking first then oldest; Enter
           reads one, r resolves it through the same ResolutionScreen ->
           ConfirmScreen -> `company resolve` path as the Escalations screen, run
           in THAT item's repo (cwd and COMPANY_ROOT), never the app's.
  Agents   one line per running worker or gate across repos (AgentCard): STUCK
           first, then EARLY; Enter reads its branch, worktree and WORKER_STARTED
           data. Read-only: there is no kill key.
  Pipeline one repo's tasks (PipelineNode) as a tree, each under what it waits
           on, with its status and R/Q/S gates. The repo is the Board's selected
           one, else the app's; n / N move between repos, d shows or hides done.
           A missing dependency or a cycle is a marked node, never a crash.

Reads are per repo, three at a time, off the UI thread; each row fills in as its
read lands. A repo that cannot be read stays on the board with its error and its
last good numbers (marked stale), and its escalations stay in the inbox. Nothing
here writes: the one action is `company resolve`, shown in full and confirmed.
"""

from __future__ import annotations

import asyncio
import importlib
import re
from datetime import datetime, timezone
from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import DataTable, Static

from tui import recent
from tui.screens.escalations import (ConfirmScreen, EscalationDetail, ResolutionScreen,
                                     age)
from tui.screens.setup import NoticeScreen, problem
from tui.screens.status import (MARKS, NARROW, SHORT_STATUS, DataView, DetailScreen, clean,
                                cut, fields, gate_cell, line)

READERS = 3  # repos read at once: each read folds an event log
DIM = "dim"
TABS = (("board", "Board"), ("inbox", "Inbox"), ("agents", "Agents"),
        ("pipeline", "Pipeline"))
FLAG_STYLE = {"STUCK": "bold red", "EARLY": "bold magenta"}  # status's own words and colours
DONE_STATES = ("DONE", "MERGED")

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


def read_views(entry: dict) -> dict:
    """{agents, nodes} for one repo: portfolio.py's AgentCards and PipelineNodes,
    from the digest the repo summary was just folded from (cached by the log's
    mtime and size, so this is no second fold). A card also carries `actor` and
    `started`, the data of its WORKER_STARTED, for the detail. Read-only; may
    raise what portfolio.digest raises."""
    portfolio = importlib.import_module("portfolio")
    digest = portfolio.digest(Path(entry["path"]) / ".company")
    started = {ev.get("actor"): ev.get("data") or {} for ev in digest["lifecycle"]
               if ev.get("event") == "WORKER_STARTED"}
    cards = portfolio.agent_cards(entry["path"], digest)
    for card, worker in zip(cards, digest["running_workers"]):  # one card per worker, in order
        card.update(actor=worker["actor"], started=started.get(worker["actor"], {}))
    return {"agents": cards, "nodes": portfolio.pipeline_nodes(digest)}


def elapsed(seconds) -> str:
    """'45s', '12m', '1h05m'; '?' for what is not a number."""
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
        return "?"
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"


def sort_agents(cards: list[dict]) -> list[dict]:
    """STUCK first, then EARLY, then the rest; longest running first within each."""
    rank = {"STUCK": 0, "EARLY": 1}
    return sorted(cards, key=lambda c: (rank.get(c.get("flag"), 2), -(c.get("elapsed_s") or 0),
                                        str(c.get("label")), str(c.get("name")),
                                        str(c.get("task"))))


def _natural(text: str) -> list:
    """T-2 before T-10."""
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", str(text))]


def pipeline_tree(nodes: list[dict], show_done: bool = False) -> tuple[list[dict], int]:
    """(rows, hidden) from PipelineNodes. A row is {id, depth, node, missing, cycle};
    node is None for a dependency that is no task. Each task sits once, under the
    first of its dependencies reached; the rest show in its Needs. Roots: tasks
    with no dependency and every missing one. Tasks only a cycle leads to are
    roots too, cycle members first. Hidden: fully done subtrees (a missing
    dependency of only done tasks goes with them), left out unless `show_done`. Never raises on a cycle or a dangling dependency."""
    by_id = {str(n["id"]): n for n in nodes if n.get("id") is not None}
    needs = {i: [str(d) for d in (n.get("deps") or []) if d is not None]
             for i, n in by_id.items()}
    kids: dict[str, list[str]] = {}
    for i in sorted(by_id, key=_natural):
        for d in dict.fromkeys(needs[i]):
            kids.setdefault(d, []).append(i)

    def on_cycle(start: str) -> bool:  # can `start` reach itself through its dependencies?
        seen, todo = set(), list(needs[start])
        while todo:
            d = todo.pop()
            if d == start:
                return True
            if d in by_id and d not in seen:
                seen.add(d)
                todo.extend(needs[d])
        return False

    cyclic = {i for i in by_id if on_cycle(i)}
    missing = {d for ds in needs.values() for d in ds if d not in by_id}
    rows: list[dict] = []
    placed: set[str] = set()

    def walk(root: str) -> None:
        stack = [(root, 0)]
        while stack:
            ident, depth = stack.pop()
            if ident in placed:
                continue
            placed.add(ident)
            rows.append({"id": ident, "depth": depth, "node": by_id.get(ident),
                         "missing": ident not in by_id, "cycle": ident in cyclic})
            stack.extend((k, depth + 1) for k in reversed(kids.get(ident, [])))

    for ident in sorted(missing | {i for i in by_id if not needs[i]}, key=_natural):
        walk(ident)
    for ident in sorted((i for i in by_id if i not in placed),
                        key=lambda i: (i not in cyclic, _natural(i))):
        walk(ident)  # only a cycle leads here
    if show_done:
        return rows, 0
    live = [False] * len(rows)  # a row stays if it, or anything under it, is not done
    above: list[int] = []
    for n, row in enumerate(rows):
        while above and rows[above[-1]]["depth"] >= row["depth"]:
            above.pop()
        if row["cycle"] or (row["node"] or {}).get("status") not in (*DONE_STATES, None):
            live[n] = True
            for a in above:
                live[a] = True
        above.append(n)
    shown = [r for r, keep in zip(rows, live) if keep]
    return shown, sum(1 for r, keep in zip(rows, live) if not keep and r["node"] is not None)


def node_gates(node: dict) -> str:
    """'R✓ Q○ S○' for a PipelineNode, through status's own gate_cell."""
    gates = node.get("gates") or {}
    return gate_cell({"gates": list(gates), "evidence": {g: bool(ok) for g, ok in gates.items()}})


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
             "inbox": "Enter details · r resolve in its repo · R refresh · Tab [ ] tabs",
             "agents": "Enter details (read-only) · R refresh · Tab [ ] tabs",
             "pipeline": (f"Enter details · d show/hide done · n N other repo · R refresh · "
                          f"Tab [ ] tabs · gates R/Q/S: {MARKS['passed']} passed "
                          f"{MARKS['pending']} not yet")}
    BINDINGS = [Binding("tab", "tab(1)", "Tab", show=False),
                Binding("shift+tab", "tab(-1)", show=False),
                Binding("right_square_bracket", "tab(1)", show=False, key_display="]"),
                Binding("left_square_bracket", "tab(-1)", show=False, key_display="["),
                Binding("R", "force_refresh", "Refresh"),
                Binding("r", "resolve", "Resolve"),
                Binding("d", "toggle_done", "Show/hide done"),
                Binding("n", "repo(1)", "Next repo"),
                Binding("N", "repo(-1)", "Previous repo")]

    def __init__(self, backend, **kwargs):
        super().__init__(backend, **kwargs)
        self.tab = "board"
        self.repos: dict[str, dict] = {}  # path -> what is known of that repo
        self.progress = (0, 0)  # repos read of repos to read, in the pass under way
        self.checked_at: str | None = None  # when the last complete pass finished
        self._resolving: str | None = None
        self._inbox: dict[str, dict] = {}  # row key -> InboxItem, as drawn
        self._agents: dict[str, dict] = {}  # row key -> AgentCard, as drawn
        self._tree: dict[str, dict] = {}  # row key -> pipeline row, as drawn
        self.show_done = False
        self.pipeline_repo: str | None = None  # path; None: the app's repo
        self._hidden = 0  # done tasks the pipeline leaves out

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
                    read, error = await asyncio.to_thread(self._read_one, entry), None
                except Exception as exc:  # one repo must never blank the board
                    read, error = None, problem(exc)
            self._land(entry, read, error)
            self.progress = (self.progress[0] + 1, self.progress[1])
            self.draw()

        await asyncio.gather(*(one(e) for e in entries))
        self.checked_at = datetime.now().strftime("%H:%M:%S")

    def _read_one(self, entry: dict) -> dict:
        """The backend's read of a repo, with its agents and pipeline when the
        backend does not bring them (the real one does not: portfolio.py does)."""
        read = self.backend.read_repo(entry)
        if "agents" in read or (read.get("summary") or {}).get("error"):
            return read
        return {**read, **read_views(entry)}

    def _adopt(self, entries: list[dict]) -> None:
        """Rows for the registry as it is now, at once, before any read lands;
        what is known of a repo that is still listed is kept."""
        repos = {}
        for entry in entries:
            rec = self.repos.get(entry["path"]) or {"good": None, "good_at": None,
                                                    "escalations": [], "agents": [],
                                                    "nodes": [], "error": None}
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
                       agents=list(read.get("agents") or []), nodes=list(read.get("nodes") or []),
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

    def _failed(self, only: str | None = None) -> list[tuple[str, str]]:
        """[(label, why)] for each repo (or just `only`) that could not be read now."""
        names = self._names()
        return [(names[path], rec["error"]) for path, rec in self.repos.items()
                if rec["error"] and self._kind(rec) in ("stale", "unreadable")
                and only in (None, path)]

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
            if self.data is not None and key in ("inbox", "agents"):
                label += f" ({len(self._items() if key == 'inbox' else self._cards())})"
            bar.append(f"[{label}]" if key == self.tab else f" {label} ",
                       style="bold" if key == self.tab else "")
        self.query_one(".tabs", Static).update(bar)
        self.query_one(".hint", Static).update(self.HINTS[self.tab])

    def draw(self) -> None:
        if not self.is_mounted:
            return
        self._draw_tabs()
        failed = (self._failed() if self.tab in ("inbox", "agents") else
                  self._failed(self._pipeline_path()) if self.tab == "pipeline" else [])
        banner = self.query_one(".problems", Static)
        banner.display = bool(failed)
        shown = failed[:3]
        banner.update(clean("\n".join(
            [f"{label} unreadable: {why}" for label, why in shown]
            + ([f"…and {len(failed) - 3} more repos unreadable"] if len(failed) > 3 else []))))
        super().draw()

    def columns_and_rows(self):
        return {"board": self._board, "inbox": self._inbox_rows, "agents": self._agent_rows,
                "pipeline": self._pipeline_rows}[self.tab]()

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

    # --- agents ---------------------------------------------------------------

    def _cards(self) -> list[dict]:
        """Every repo's AgentCards, labelled with their repo, in display order."""
        names = self._names()
        return sort_agents([{**card, "repo": path, "label": names[path]}
                            for path, rec in self.repos.items() for card in rec["agents"]])

    def _agent_rows(self):
        narrow = self.size.width < NARROW  # still one line each; the $ column goes first
        self._agents = {}
        records = []
        for card in self._cards():
            key = f"{card['repo']}::{card.get('name')}::{card.get('task')}"
            while key in self._agents:
                key += "'"
            self._agents[key] = card
            flag = card.get("flag") or ""
            records.append((key, FLAG_STYLE.get(flag, ""), flag,
                            f"{line(card.get('name'))} · {line(card.get('role'))}",
                            cut(line(card["label"]), 16), line(card.get("task")),
                            line(card.get("phase")), elapsed(card.get("elapsed_s")),
                            "$ —" if card.get("usd") is None else f"${card['usd']:.2f}",
                            line(card.get("task_title"))))
        # Columns before the title: the Flag one only if some agent has a flag,
        # the $ one (always "$ —" while running) not on a narrow terminal.
        keep = [any(r[2] for r in records), True, True, True, True, True, not narrow]
        headers = [h for h, k in zip(["Flag", "Agent", "Repo", "Task", "Phase", "Elapsed", "$"],
                                     keep) if k]
        width = self.flex_width([[c for c, k in zip(r[2:9], keep) if k] for r in records],
                                headers, 12)
        rows = []
        for key, style, *cells, title in records:
            shown = [c for c, k in zip(cells, keep) if k]
            marked = 2 if keep[0] else 1  # the flag and agent cells take the flag's colour
            rows.append((key, [(text, style if i < marked else "") for i, text in enumerate(shown)]
                         + [(cut(title, width), "")]))
        return [*headers, "Title"], rows

    def _agents_summary(self, shown: int) -> str:
        cards = self._cards()
        flags = [c.get("flag") for c in cards]
        loading = (f" · reading {self.progress[0]}/{self.progress[1]} repos"
                   if self._loading() and self.progress[1] else "")
        return (f"{shown} agent{'' if shown == 1 else 's'} · {flags.count('STUCK')} stuck · "
                f"{flags.count('EARLY')} early{loading}")

    def _agents_empty(self) -> str:
        if self._loading():
            return "Reading repos…"
        names = self._names()
        idle = [names[p] for p, rec in self.repos.items() if self._kind(rec) in ("ok", "stale")]
        text = "No agents running."
        if idle:
            text += " Idle repos: " + ", ".join(idle[:6]) + (
                f" …and {len(idle) - 6} more" if len(idle) > 6 else "")
        failed = self._failed()
        if failed:
            text += f" · {len(failed)} repos could not be read, see above."
        return text

    def _agent_detail(self, card: dict) -> None:
        started = card.get("started") or {}
        phase = "derived (no phase is recorded): " + line(card.get("phase"))
        lines = [f"repo: {clean(card['repo'])}",
                 f"task: {line(card.get('task'))} {line(card.get('task_title'))}",
                 f"phase: {phase}", f"elapsed: {elapsed(card.get('elapsed_s'))}",
                 "spend: $ — (a worker's cost arrives when it exits)",
                 f"flag: {line(card.get('flag')) if card.get('flag') else '-'}",
                 f"branch: {line(started.get('branch'))}",
                 f"worktree: {line(started.get('worktree'))}", "",
                 "WORKER_STARTED data:", *(fields(started) if started else ["  -"])]
        self.app.push_screen(DetailScreen(
            clean(f"{card.get('name')} · {card.get('role')}"), "\n".join(lines),
            "Esc close · ↑↓ scroll · q quit · read-only"))

    # --- pipeline -------------------------------------------------------------

    def _pipeline_order(self) -> list[str]:
        return [p for p, rec in self.repos.items() if rec["entry"]["onboarded"]]

    def _pipeline_path(self) -> str | None:
        """The repo the pipeline shows: the one picked (the Board's selection, or
        n / N), else the app's, else the first onboarded one."""
        order = self._pipeline_order()
        if self.pipeline_repo in order:
            return self.pipeline_repo
        here = getattr(self.backend, "cwd", None)
        for path in order:
            if here is not None and Path(path).resolve() == Path(here).resolve():
                return path
        return order[0] if order else None

    def _pipeline_rows(self):
        narrow = self.size.width < NARROW
        path = self._pipeline_path()
        rows_, self._hidden = pipeline_tree(self.repos[path]["nodes"] if path else [],
                                            self.show_done)
        self._tree = {}
        records = []
        for row in rows_:
            node, ident = row["node"], row["id"]
            key = f"?{ident}" if row["missing"] else ident
            self._tree[key] = row
            mark = "? " if row["missing"] else "↺ " if row["cycle"] else ""
            note = " (missing)" if row["missing"] else " (cycle)" if row["cycle"] else ""
            status = "-" if node is None else line(node.get("status"))
            style = ("bold red" if row["cycle"] or status in ("BLOCKED", "FAILED", "ESCALATED")
                     else "yellow" if row["missing"] else DIM if status in DONE_STATES else "")
            records.append((key, style, "  " * row["depth"] + mark + line(ident) + note,
                            status if not narrow else SHORT_STATUS.get(status, status),
                            "-" if node is None else node_gates(node),
                            ", ".join(line(d) for d in (node or {}).get("deps") or []) or "-",
                            line((node or {}).get("title"))))
        headers = ["Task", "Status", "Gates"] + ([] if narrow else ["Needs"])
        fixed = [[r[2], r[3], r[4]] + ([] if narrow else [r[5]]) for r in records]
        width = self.flex_width(fixed, headers, 12)
        return [*headers, "Title"], [
            (key, [(task, style), (status, style), (gates, "red" if MARKS["failed"] in gates else ""),
                   *([] if narrow else [(needs, DIM)]), (cut(title, width), "")])
            for key, style, task, status, gates, needs, title in records]

    def _pipeline_summary(self, shown: int) -> str:
        path = self._pipeline_path()
        if path is None:
            return "No onboarded repo"
        order = self._pipeline_order()
        total = len(self.repos[path]["nodes"])
        text = f"{self._names()[path]} ({order.index(path) + 1}/{len(order)}) · {total} tasks"
        if self._hidden:
            text += f" · {self._hidden} done hidden (d shows)"
        elif self.show_done and total:
            text += " · done shown (d hides)"
        return text

    def _pipeline_empty(self) -> str:
        path = self._pipeline_path()
        if path is None:
            return "No onboarded repo. Open the app inside one."
        rec, name = self.repos[path], self._names()[path]
        kind = self._kind(rec)
        if kind == "loading":
            return f"Reading {name}…"
        if kind == "unreadable":
            return f"Cannot read {name}: {line(rec['error'])}"
        if not rec["nodes"]:
            return "No tasks yet."
        return f"All {len(rec['nodes'])} tasks in {name} are done. d shows them."

    def _pipeline_detail(self, row: dict) -> None:
        node, ident = row["node"], row["id"]
        if node is None:
            needed_by = [r["id"] for r in self._tree.values()
                         if ident in ((r["node"] or {}).get("deps") or [])]
            body = (f"{clean(ident)} is named as a dependency but is no task of this repo.\n"
                    f"Needed by: {', '.join(clean(t) for t in needed_by) or '-'}")
            title = f"? {clean(ident)} (missing)"
        else:
            gates = [f"  {clean(g)}: {'satisfied' if ok else 'not yet'}"
                     for g, ok in (node.get("gates") or {}).items()]
            body = "\n".join([
                f"title: {line(node.get('title'))}", f"status: {line(node.get('status'))}",
                f"depends on: {', '.join(clean(d) for d in node.get('deps') or []) or '-'}",
                *(["in a dependency cycle: it can never become ready"] if row["cycle"] else []),
                *(["gates (as recorded; `company gates` verifies signatures):", *gates]
                  if gates else [])])
            title = f"Task {clean(ident)}"
        self.app.push_screen(DetailScreen(title, body))

    def summary(self, shown: int) -> str:
        if self.tab == "agents":
            return self._agents_summary(shown)
        if self.tab == "pipeline":
            return self._pipeline_summary(shown)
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
        if self.tab == "agents":
            return self._agents_empty()
        if self.tab == "pipeline":
            return self._pipeline_empty()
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
        if self.tab == "board" and self.selected_key() in self.repos:
            self.pipeline_repo = self.selected_key()  # the pipeline follows the board's pick
        self.tab = keys[(keys.index(self.tab) + step) % len(keys)]
        self.query_one(".outcome").display = False
        self._drawn = None
        self.draw()

    def action_force_refresh(self) -> None:
        self.refresh_data(changed=True)

    def action_toggle_done(self) -> None:
        self.show_done = not self.show_done
        self._drawn = None
        self.draw()

    def action_repo(self, step: int) -> None:
        order = self._pipeline_order()
        path = self._pipeline_path()
        if path is not None:
            self.pipeline_repo = order[(order.index(path) + step) % len(order)]
            self._drawn = None
            self.draw()

    def check_action(self, action: str, parameters) -> bool:
        wanted = {"resolve": "inbox", "toggle_done": "pipeline", "repo": "pipeline"}
        return wanted.get(action, self.tab) == self.tab

    # --- open ---------------------------------------------------------------------

    def open_row(self, key: str) -> None:
        if self.tab == "board":
            self._switch(key)
        elif self.tab == "agents":
            if key in self._agents:
                self._agent_detail(self._agents[key])
        elif self.tab == "pipeline":
            if key in self._tree:
                self._pipeline_detail(self._tree[key])
        else:
            self._open_item(key)

    def _open_item(self, key: str) -> None:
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


SCREEN = {"key": "command_center", "title": "Command", "factory": CommandCenterView}
