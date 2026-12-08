"""Setup screen: `company engine status` with a fix for each failing item, and
`company onboard --keep-engine` for this repo after a confirmation (the same as
`install.sh --onboard`). It installs nothing,
edits no config and never grants consent: those are commands it shows, to be
run in a terminal.

Also holds what the Launch screen shares: reading an engine payload that may
lack keys, reading an eligibility line, the yes/no dialog and the report of a
finished command.

Neither screen may take the app down, so every backend read and what is built
from it is caught and shown inline. Much of what is shown is written by workers
or by the repo: all of it goes through status.line() or status.clean()."""

from __future__ import annotations

import asyncio
import re
import shlex
import sys
from pathlib import Path

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from tui.backend import CLIError
from tui.screens.status import clean, line

PLUGIN_ROOT = Path(__file__).resolve().parents[4]
# The installer's --engine choices that end up on each engine.
CHOICES = {"opencode": ("free", "byok"), "claude": ("claude",), "codex": ("codex",),
           "agy": ("agy",)}
ALL_CHOICES = ("free", "byok", "claude", "codex", "agy")
CONSENT_COMMAND = "company consent free-tier"
OUTPUT_LINES = 15
UNKNOWN = "unknown"


def install_command(choice: str, platform: str = sys.platform) -> str:
    if platform == "win32":
        return f'& "{PLUGIN_ROOT / "install.ps1"}" --engine {choice}'
    return shlex.join([str(PLUGIN_ROOT / "install.sh"), "--engine", choice])


def mapping(value) -> dict:
    """`value` if it is an object, else an empty one to .get() from."""
    return value if isinstance(value, dict) else {}


def field(row: dict, key: str) -> str:
    """One value of a payload as one clean line; 'unknown' when it has none."""
    value = row.get(key)
    return UNKNOWN if value in (None, "") else line(value)


def yes_no(row: dict, key: str) -> str:
    """yes | no, n/a for an explicit null, unknown when the key is missing."""
    value = row.get(key, UNKNOWN)
    if value is None:
        return "n/a"
    return "yes" if value is True else "no" if value is False else UNKNOWN


def problem(exc: Exception) -> str:
    """A caught error as text. A CLIError speaks for itself; anything else is
    named, or a KeyError would read as a bare word."""
    return str(exc) if isinstance(exc, CLIError) else f"{type(exc).__name__}: {exc}"


def eligible(said: str) -> bool:
    """Whether `engine status`'s eligibility line lets this repo launch. Only
    the three passing forms count: anything unrecognised is a refusal."""
    return (said.startswith("native login")
            or said.startswith("free-tier consent for this repo: given")
            or (said.startswith("classification ") and said.endswith(": ok")))


def ceiling(engine: dict) -> str:
    said = field(engine, "eligibility")
    if mapping(engine.get("provider")).get("name") == "native":
        return "none (native login)"
    if said.startswith("free-tier"):
        return "none (free tier: per-repo consent instead)"
    found = re.search(r"provider ceiling (\w+)", said)
    if found:
        return found.group(1)
    return UNKNOWN if said == UNKNOWN else "not reported"


def _eligibility_fix(said: str) -> str:
    if said.startswith("free-tier"):
        return (f"run in a terminal, not here: {CONSENT_COMMAND}  (consent is never "
                "granted from the TUI)")
    if said.startswith("no company repo"):
        return "press o to onboard this repo"
    return ("route the role to an eligible provider in providers.yaml, or reclassify the "
            "project in project.yaml only if its classification is wrong")


def report(engine: dict) -> str:
    """The engine status as text. Every state is spelled out, never colour. A
    value the payload lacks shows as 'unknown' and is never marked ok."""
    sandbox = mapping(engine.get("sandbox"))
    provider = mapping(engine.get("provider"))
    name = field(engine, "engine")
    reinstall = "run outside the TUI: " + "  or  ".join(
        install_command(c) for c in CHOICES.get(name, ALL_CHOICES))
    manual = "run `company engine status` in a terminal"
    lines = []

    def item(ok, text, fix=None):
        mark = {True: "[ok]  ", False: "[FAIL]", None: "[note]"}[ok]
        lines.append(f"{mark} {text}")
        if fix and ok is not True:
            lines.append(f"       fix: {fix}")

    def present(row, key):
        """False for an empty value, None (a note) for a missing key."""
        return bool(row[key]) if key in row else None

    item(None if name == UNKNOWN else True, f"engine: {name}", manual)

    found = present(engine, "binary")
    binary = (UNKNOWN if found is None else
              line(engine["binary"]) if found else "binary not found")
    item(found, f"version: {field(engine, 'version')} "
                f"({'binary unknown' if found is None else binary})", reinstall)

    if "launchable" not in engine:
        item(None, f"launchable: {UNKNOWN}", manual)
    elif engine["launchable"] is True:
        item(True, "launchable: yes")
    else:
        reasons = engine.get("reasons")
        reasons = reasons if isinstance(reasons, list) else [UNKNOWN]
        item(False, "launchable: no" + "".join(f"\n       - {line(r)}" for r in reasons),
             f"{reinstall}  (`company harnesses` shows the detail)")

    guarded = present(engine, "guards")
    guards = (UNKNOWN if guarded is None else
              line(engine["guards"]) if guarded else "none")
    item(guarded, f"guards: {guards}", reinstall)

    mode = field(sandbox, "mode")
    sandbox_fix = {
        "none": ("native Windows has no company-os worker sandbox; use WSL2"
                 if sys.platform == "win32" else
                 f"install bubblewrap (Linux, WSL2), then {reinstall}"),
        "outer": "this TUI is itself inside a sandbox: start `company tui` from a plain "
                 "terminal",
        UNKNOWN: manual,
    }.get(mode)
    item(None if mode == UNKNOWN else sandbox_fix is None, f"sandbox: {mode}", sandbox_fix)
    confined = yes_no(sandbox, "network_confined")
    item(True if confined in ("yes", "n/a") else None,
         f"network confined: {confined}",
         "nothing to run: see docs/terminal-app/ENGINES.md for what this engine protects")

    who, trust = field(provider, "name"), field(provider, "trust")
    item(None if UNKNOWN in (who, trust) else True,
         f"provider: {who}, trust: {trust}, ceiling: {ceiling(engine)}", manual)
    key_set = yes_no(provider, "key_set")
    item({"yes": True, "n/a": True, "no": False}.get(key_set), f"key set: {key_set}",
         manual if key_set == UNKNOWN else
         "export the key variable named by key_ref in providers.yaml in the shell that "
         f"starts `company tui`, or {reinstall}")

    gateway = engine.get("freellmapi", UNKNOWN)
    if gateway:  # null: this machine has no FreeLLMAPI configured
        gateway = mapping(gateway)
        ok = gateway.get("ok")
        ok = ok if isinstance(ok, bool) else None
        health = (f"healthy, {line(gateway.get('models', UNKNOWN))} models" if ok else
                  f"DOWN: {field(gateway, 'error')}" if ok is False else "health unknown")
        service = ("launchctl kickstart -k gui/$(id -u)/com.company-os.freellmapi"
                   if sys.platform == "darwin" else
                   "systemctl --user restart company-os-freellmapi")
        url = f"{field(gateway, 'url')} " if gateway else ""
        item(ok, f"FreeLLMAPI: {url}{health}",
             f"start the service ({service}), or run outside the TUI: "
             f"{install_command('free')}")

    said = field(engine, "eligibility")
    if said == UNKNOWN:
        item(None, f"eligibility: {said}", manual)
    else:
        item(eligible(said), f"eligibility: {said}", _eligibility_fix(said))

    lines += ["", "To change engine, run one of these outside the TUI (setup installs what it can for "
                  "you alone; a system package may ask for your password):"]
    lines += [f"  {install_command(c)}" for c in ALL_CHOICES]
    lines += ["", "o: onboard this repo    p: start the PM    ctrl+r: refresh"]
    return clean("\n".join(lines))


def command_line(argv: list[str]) -> str:
    """The command as shown, on one line. What runs is `argv` itself."""
    return line(f"company {shlex.join(argv)}")


def outcome(argv: list[str], result: dict) -> str:
    """What a finished command did: its exit code and the end of its output."""
    streams = (str(result.get(name) or "").strip() for name in ("stdout", "stderr"))
    output = clean("\n".join(s for s in streams if s))
    return "\n".join([f"`{command_line(argv)}` exited "
                      f"{line(result.get('exit_code', UNKNOWN))}",
                      *output.split("\n")[-OUTPUT_LINES:]])


async def run_confirmed(backend, argv: list[str]) -> str:
    """Execute a confirmed action off the UI thread and describe how it went."""
    try:
        return outcome(argv, await asyncio.to_thread(backend.execute, argv))
    except Exception as exc:  # CLIError, or anything else: never fatal
        return clean(f"`{command_line(argv)}` gave no result: {problem(exc)}\n"
                     "Check `company status` before trying again.")


class Dialog(ModalScreen[bool]):
    """A yes/no screen that answers once; Esc answers no. Keys already queued
    behind the answer (key repeat, a batching terminal) still reach the screen,
    and dismissing it a second time would take the app down."""

    BINDINGS = [("escape", "cancel", "Cancel")]
    _answered = False

    def answer(self, confirmed: bool):
        if not self._answered:
            self._answered = True
            self.dismiss(confirmed)

    def action_cancel(self):
        self.answer(False)


class ConfirmScreen(Dialog):
    """Shows the exact command; only the Confirm button answers yes. Cancel has
    the focus, so a stray Enter runs nothing."""

    DEFAULT_CSS = """
    ConfirmScreen { align: center middle; }
    ConfirmScreen > Vertical { width: 90%; max-width: 90; height: auto; max-height: 100%;
        padding: 1 2; background: $surface; border: thick $primary; }
    ConfirmScreen Horizontal { height: auto; margin-top: 1; }
    ConfirmScreen Button { margin-right: 2; }
    """

    def __init__(self, action: dict):
        super().__init__()
        self.text = (f"{clean(action['confirm_text'])}\n\n"
                     f"{command_line(action['argv'])}")

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self.text, id="confirm-text", markup=False)
            with Horizontal():
                yield Button("Cancel", id="cancel")
                yield Button("Confirm", id="confirm", variant="warning")

    def on_mount(self):
        self.query_one("#cancel", Button).focus()

    def on_button_pressed(self, event: Button.Pressed):
        self.answer(event.button.id == "confirm")


class NoticeScreen(Dialog):
    """Text and an OK button, for what the app has to say outside a screen."""

    DEFAULT_CSS = """
    NoticeScreen { align: center middle; }
    NoticeScreen > Vertical { width: 90%; max-width: 90; height: auto; max-height: 100%;
        padding: 1 2; background: $surface; border: thick $primary; }
    NoticeScreen Button { margin-top: 1; }
    """

    def __init__(self, text: str):
        super().__init__()
        self.text = clean(text)

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self.text, id="notice-text", markup=False)
            yield Button("OK", id="ok")

    def on_button_pressed(self, event: Button.Pressed):
        self.answer(True)


class Reloading:
    """The app's screen protocol: refresh_data() whenever the app asks, and one
    load on first show for a host that never asks. Nothing is read on mount: the
    app mounts every screen, and only the one on show may read. A call during a
    load is dropped, not restarted: the app's interval can be shorter than one
    read, which would then never finish.

    Textual runs the on_mount and on_show here as well as a subclass's own."""

    _ready = False  # mounted, so the children a load writes to exist
    _reading = False
    _started = False  # a first load has been started

    def on_mount(self):
        self._ready = True

    def on_show(self):
        if not self._started:  # the app may have asked already
            self.refresh_data()

    def action_reload(self):
        self.refresh_data()

    def refresh_data(self):
        if self._ready and not self._reading:
            self._reading = self._started = True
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
            engine = mapping(await asyncio.to_thread(self.backend.engine))
            text = report(engine)
        except Exception as exc:  # CLIError, or anything else: never fatal
            text = clean(f"[FAIL] engine status: {problem(exc)}\n"
                         "       fix: run `company engine status` in a terminal\n\n"
                         "o: onboard this repo    p: start the PM    ctrl+r: refresh")
        self.query_one("#setup-report", Static).update(text)

    def action_onboard(self):
        if self._busy:
            return
        try:
            action = self.backend.onboard()
            argv, dialog = action["argv"], ConfirmScreen(action)
        except Exception as exc:
            self._say(f"[error] onboarding is not available: {problem(exc)}")
            return
        self._busy = True

        def answered(confirmed):
            if confirmed:
                self.run_worker(self._onboard(argv), group="setup-onboard")
            else:
                self._busy = False
                self._say("Onboarding cancelled: nothing was run.")

        self.app.push_screen(dialog, answered)

    def _say(self, text: str):
        self.query_one("#setup-result", Static).update(clean(text) + "\n")
        self.scroll_home(animate=False)

    async def _onboard(self, argv: list[str]):
        self._say("Onboarding: this runs the repo's test suite and can take a while...")
        try:
            self._say(await run_confirmed(self.backend, argv))
        finally:
            self._busy = False
        self.refresh_data()


SCREEN = {"key": "setup", "title": "Setup", "factory": SetupView}
