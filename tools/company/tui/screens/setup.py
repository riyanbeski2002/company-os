"""Setup screen: `company engine status` with a fix for each failing item, and
`company onboard` for this repo after a confirmation. It installs nothing,
edits no config and never grants consent: those are commands it shows, to be
run in a terminal.

Also holds what the Launch screen shares: reading an eligibility line, the
yes/no dialog and the report of a finished command."""

from __future__ import annotations

import asyncio
import re
import shlex
import subprocess
import sys
from pathlib import Path

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from tui.backend import CLIError

PLUGIN_ROOT = Path(__file__).resolve().parents[4]
# The installer's --engine choices that end up on each engine.
CHOICES = {"opencode": ("free", "byok"), "claude": ("claude",), "codex": ("codex",),
           "agy": ("agy",)}
ALL_CHOICES = ("free", "byok", "claude", "codex", "agy")
CONSENT_COMMAND = "company consent free-tier"
OUTPUT_LINES = 15


def install_command(choice: str, platform: str = sys.platform) -> str:
    if platform == "win32":
        return f'& "{PLUGIN_ROOT / "install.ps1"}" --engine {choice}'
    return shlex.join([str(PLUGIN_ROOT / "install.sh"), "--engine", choice])


def eligible(line: str) -> bool:
    """Whether `engine status`'s eligibility line lets this repo launch. Only
    the three passing forms count: anything unrecognised is a refusal."""
    return (line.startswith("native login")
            or line.startswith("free-tier consent for this repo: given")
            or (line.startswith("classification ") and line.endswith(": ok")))


def ceiling(engine: dict) -> str:
    line = engine["eligibility"]
    if engine["provider"]["name"] == "native":
        return "none (native login)"
    if line.startswith("free-tier"):
        return "none (free tier: per-repo consent instead)"
    found = re.search(r"provider ceiling (\w+)", line)
    return found.group(1) if found else "not reported"


def _eligibility_fix(line: str) -> str:
    if line.startswith("free-tier"):
        return (f"run in a terminal, not here: {CONSENT_COMMAND}  (consent is never "
                "granted from the TUI)")
    if line.startswith("no company repo"):
        return "press o to onboard this repo"
    return ("route the role to an eligible provider in providers.yaml, or reclassify the "
            "project in project.yaml only if its classification is wrong")


def report(engine: dict, key_ref: str | None = None) -> str:
    """The engine status as text. Every state is spelled out, never colour."""
    sandbox, provider = engine["sandbox"], engine["provider"]
    name = engine["engine"]
    reinstall = "run outside the TUI: " + "  or  ".join(
        install_command(c) for c in CHOICES.get(name, ALL_CHOICES))
    lines = []

    def item(ok, text, fix=None):
        mark = {True: "[ok]  ", False: "[FAIL]", None: "[note]"}[ok]
        lines.append(f"{mark} {text}")
        if fix and ok is not True:
            lines.append(f"       fix: {fix}")

    item(True, f"engine: {name}")
    item(bool(engine["binary"]),
         f"version: {engine['version'] or 'unknown'} ({engine['binary'] or 'binary not found'})",
         reinstall)
    if engine["launchable"]:
        item(True, "launchable: yes")
    else:
        item(False, "launchable: no" + "".join(f"\n       - {r}" for r in engine["reasons"]),
             f"{reinstall}  (`company harnesses` shows the detail)")
    item(bool(engine["guards"]), f"guards: {engine['guards'] or 'none'}", reinstall)

    mode = sandbox["mode"]
    confined = {True: "yes", False: "no", None: "n/a"}[sandbox["network_confined"]]
    sandbox_fix = {
        "none": ("native Windows has no company-os worker sandbox; use WSL2"
                 if sys.platform == "win32" else
                 f"install bubblewrap (Linux, WSL2), then {reinstall}"),
        "outer": "this TUI is itself inside a sandbox: start `company tui` from a plain "
                 "terminal",
    }.get(mode)
    item(sandbox_fix is None, f"sandbox: {mode}", sandbox_fix)
    item(True if sandbox["network_confined"] else None,
         f"network confined: {confined}",
         "nothing to run: see docs/terminal-app/ENGINES.md for what this engine protects")

    item(True, f"provider: {provider['name']}, trust: {provider['trust']}, "
               f"ceiling: {ceiling(engine)}")
    key_set = provider["key_set"]
    item(key_set is not False,
         f"key set: {'n/a' if key_set is None else 'yes' if key_set else 'no'}",
         f"export {key_ref or 'the key variable named by key_ref in providers.yaml'} in the "
         f"shell that starts `company tui`, or {reinstall}")

    gateway = engine["freellmapi"]
    if gateway:
        health = (f"healthy, {gateway.get('models', 0)} models" if gateway["ok"]
                  else f"DOWN: {gateway['error']}")
        service = ("launchctl kickstart -k gui/$(id -u)/com.company-os.freellmapi"
                   if sys.platform == "darwin" else
                   "systemctl --user restart company-os-freellmapi")
        item(gateway["ok"], f"FreeLLMAPI: {gateway['url']} {health}",
             f"start the service ({service}), or run outside the TUI: "
             f"{install_command('free')}")

    line = engine["eligibility"]
    item(eligible(line), f"eligibility: {line}", _eligibility_fix(line))

    lines += ["", "To change engine, run one of these outside the TUI (installers need sudo "
                  "and vendor steps):"]
    lines += [f"  {install_command(c)}" for c in ALL_CHOICES]
    lines += ["", "o: onboard this repo    ctrl+r: refresh"]
    return "\n".join(lines)


def outcome(argv: list[str], result: dict) -> str:
    """What a finished command did: its exit code and the end of its output."""
    output = "\n".join(s.strip() for s in (result["stdout"], result["stderr"]) if s.strip())
    return "\n".join([f"`company {shlex.join(argv)}` exited {result['exit_code']}",
                      *output.splitlines()[-OUTPUT_LINES:]])


async def run_confirmed(backend, argv: list[str]) -> str:
    """Execute a confirmed action off the UI thread and describe how it went."""
    try:
        result = await asyncio.to_thread(backend.execute, argv)
    except (CLIError, OSError, subprocess.SubprocessError) as exc:
        return f"`company {shlex.join(argv)}` could not run: {exc}"
    return outcome(argv, result)


class ConfirmScreen(ModalScreen[bool]):
    """Shows the exact command; only the Confirm button answers yes. Cancel has
    the focus, so a stray Enter runs nothing."""

    BINDINGS = [("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ConfirmScreen { align: center middle; }
    ConfirmScreen > Vertical { width: 90%; max-width: 90; height: auto; max-height: 100%;
        padding: 1 2; background: $surface; border: thick $primary; }
    ConfirmScreen Horizontal { height: auto; margin-top: 1; }
    ConfirmScreen Button { margin-right: 2; }
    """

    def __init__(self, action: dict):
        super().__init__()
        self.action = action

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(f"{self.action['confirm_text']}\n\n"
                         f"company {shlex.join(self.action['argv'])}",
                         id="confirm-text", markup=False)
            with Horizontal():
                yield Button("Cancel", id="cancel")
                yield Button("Confirm", id="confirm", variant="warning")

    def on_mount(self):
        self.query_one("#cancel", Button).focus()

    def on_button_pressed(self, event: Button.Pressed):
        self.dismiss(event.button.id == "confirm")

    def action_cancel(self):
        self.dismiss(False)


class Reloading:
    """The app's screen protocol: load on mount, then refresh_data() whenever the
    app asks. A call during a load is dropped, not restarted: the app's interval
    can be shorter than one read, which would then never finish."""

    _ready = False  # mounted, so the children a load writes to exist
    _reading = False

    def on_mount(self):
        self._ready = True
        self.refresh_data()

    def action_reload(self):
        self.refresh_data()

    def refresh_data(self):
        if self._ready and not self._reading:
            self._reading = True
            self.run_worker(self._load_once(), group="load")

    async def _load_once(self):
        try:
            await self._load()
        finally:
            self._reading = False


class SetupView(Reloading, VerticalScroll, can_focus=True):
    BINDINGS = [("o", "onboard", "Onboard repo"), ("ctrl+r", "reload", "Refresh")]

    def __init__(self, backend, **kwargs):
        super().__init__(**kwargs)
        self.backend = backend
        self._busy = False

    def compose(self) -> ComposeResult:
        yield Static("", id="setup-result", markup=False)
        yield Static("Reading engine status...", id="setup-report", markup=False)

    def on_show(self):
        self.focus()  # the keys below only work with the focus here

    async def _load(self):
        try:
            engine = await asyncio.to_thread(self.backend.engine)
        except CLIError as exc:
            text = (f"[FAIL] engine status: {exc}\n"
                    "       fix: run `company engine status` in a terminal\n\n"
                    "o: onboard this repo    ctrl+r: refresh")
        else:
            key_ref = None
            if engine["provider"]["key_set"] is False:
                try:  # only to name the variable; fails outside a company repo
                    routing = await asyncio.to_thread(self.backend.harnesses)
                    rows = (routing.get("providers") or {}).get("providers") or {}
                    key_ref = (rows.get(engine["provider"]["name"]) or {}).get("key_ref")
                except CLIError:
                    pass
            text = report(engine, key_ref)
        self.query_one("#setup-report", Static).update(text)

    def action_onboard(self):
        if self._busy:
            return
        self._busy = True
        action = self.backend.onboard()

        def answered(confirmed):
            if confirmed:
                self.run_worker(self._onboard(action["argv"]), group="setup-onboard")
            else:
                self._busy = False
                self._say("Onboarding cancelled: nothing was run.")

        self.app.push_screen(ConfirmScreen(action), answered)

    def _say(self, text: str):
        self.query_one("#setup-result", Static).update(text + "\n")
        self.scroll_home(animate=False)

    async def _onboard(self, argv: list[str]):
        self._say("Onboarding: this runs the repo's test suite and can take a while...")
        try:
            self._say(await run_confirmed(self.backend, argv))
        finally:
            self._busy = False
        self.refresh_data()


SCREEN = {"key": "setup", "title": "Setup", "factory": SetupView}
