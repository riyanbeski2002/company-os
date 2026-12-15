"""The one setup command (`./install.sh`) for macOS, Linux and WSL2.

  1 choose an engine      4 free / byok: set up the model provider
  2 system packages (one  5 PATH      6 wire the engine    7 record it
    command, asked once),  8 self-check
    prerequisites, Node    9 how to start
    if the engine needs it,
    and the private venv
  3 offer to install its
    CLI

Nothing is written before the prerequisites pass and the terms are accepted,
except system packages (one command, run only after a y at a terminal: sudo
asks for your password; --yes-sudo answers that y), Node (downloaded after one
y, only when the engine needs it and none in range is found) and the private
venv (PyYAML and Textual, installed after one y), which setup then re-runs
itself under: it has to, to import PyYAML. Re-running compares each dependency
setup installed with its pin, upgrades it when older and says what it did.
Every prompt has a flag. A provider key is read with getpass, or from an env
var named by --key-env (never from the command line), and is stored only in the
machine's credentials.env. --dry-run prints each change and writes nothing.

Only the stdlib is imported at the top: the modules that need PyYAML are
imported after the private venv has been made.
"""

from __future__ import annotations

import argparse
import datetime
import getpass
import hashlib
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "install"))
sys.path.insert(0, str(ROOT / "tools" / "company"))

import deps  # noqa: E402
import engines  # noqa: E402
import nodecheck  # noqa: E402
import nodeinstall  # noqa: E402
import prereqs  # noqa: E402
import pyvenv  # noqa: E402
import services  # noqa: E402
import sysdeps  # noqa: E402

LICENSE_PATH = ROOT / "LICENSE"
TERMS_PATH = ROOT / "tools" / "company" / "notices" / "terms.txt"
# The commercial-licence contact is not decided yet (ESC-031). LICENSE carries
# this in its place, and no release may be built while it does: replace it
# there, on the line starting _CONTACT_LINE.
CONTACT_PLACEHOLDER = "COMMERCIAL_CONTACT_PLACEHOLDER"
_CONTACT_LINE = "Commercial licence: available on request from "
RELEASE_ENV = "RELEASE_BUILD"  # =1: the self-check refuses what can't be released

# choice -> (menu label, the engine it runs in)
CHOICES = {
    "free": ("Free models (OpenCode + FreeLLMAPI)", "opencode"),
    "byok": ("Your own API key (OpenCode)", "opencode"),
    "claude": ("Claude Code", "claude"),
    "codex": ("Codex", "codex"),
    "agy": ("Gemini (agy)", "agy"),
}
# --provider -> (base URL, key name, trust when that URL is used)
BYOK = {
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY", "first_party"),
    "anthropic": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "first_party"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "third_party"),
    "other": (None, "COMPANY_BYOK_API_KEY", "third_party"),
}
LEVELS = ("PUBLIC", "INTERNAL", "CONFIDENTIAL", "SECRET")  # providers.LEVELS
# byok's default model id for each opencode tier. `other` has none, so it is
# asked. `auto` is FreeLLMAPI's: none of these vendors has a model of that name.
BYOK_MODELS = {
    "openai": {"opus": "gpt-5.1", "sonnet": "gpt-5.1", "haiku": "gpt-5-mini"},
    "anthropic": {"opus": "claude-opus-4-8", "sonnet": "claude-sonnet-5-5",
                  "haiku": "claude-haiku-4-5"},
    "openrouter": {"opus": "anthropic/claude-opus-4.5",
                   "sonnet": "anthropic/claude-sonnet-4.5",
                   "haiku": "anthropic/claude-haiku-4.5"},
}
TIERS = ("opus", "sonnet", "haiku")  # opencode_config.TIERS
FREE_TIER_LIMITS = (
    "Free tiers differ. Groq's cannot run OpenCode (about 20k tokens a request, over\n"
    "its 7-8k a minute limit). Gemini's allows about 20 requests a day per model.")
NPM_CLI = deps.NPM_CLI
DEFAULT_PORT = 3001
KEYS_PAGE = "https://freellmapi.co/models"
HEALTH_TRIES = 10


NODE_ROW = "node and npm"  # prereqs.py's row name


class SetupError(Exception):
    pass


def license_name() -> str:
    """The licence's name: LICENSE's first line, without its '# '. The only
    place the name is read from."""
    try:
        first = LICENSE_PATH.read_text(encoding="utf-8").split("\n", 1)[0].rstrip()
    except OSError as exc:
        raise SetupError(f"cannot read {LICENSE_PATH}: {type(exc).__name__}") from None
    if not first.startswith("# ") or not first[2:].strip():
        raise SetupError(f"{LICENSE_PATH}: the first line must be '# <licence name>'")
    return first[2:].strip()


def licence_contact() -> str | None:
    for line in LICENSE_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith(_CONTACT_LINE):
            return line[len(_CONTACT_LINE):].strip() or None
    return None


def release_problems() -> list[str]:
    """Why this checkout may not be released. Empty means it may."""
    contact = licence_contact()
    if contact is None:
        return [f"{LICENSE_PATH} names no commercial-licence contact"]
    if CONTACT_PLACEHOLDER in LICENSE_PATH.read_text(encoding="utf-8"):
        return [f"{LICENSE_PATH} still holds {CONTACT_PLACEHOLDER}: the commercial-licence "
                f"contact is not decided"]
    return []


def terms_text() -> str:
    name = license_name()
    return TERMS_PATH.read_text(encoding="utf-8").format(
        license_name=name, contact=licence_contact() or "see LICENSE")


class Setup:
    def __init__(self, args, input_fn, getpass_fn, run, interactive, info,
                 argv=(), execv=os.execv):
        self.args, self.input_fn, self.getpass_fn = args, input_fn, getpass_fn
        self.run, self.interactive, self.info = run, interactive, info
        self.argv, self.execv = list(argv), execv
        self.dry = args.dry_run

    def ask(self, prompt: str) -> str:
        try:
            return self.input_fn(prompt)
        except EOFError:
            raise SetupError("input ended before setup finished") from None

    def confirm(self, prompt: str) -> bool:
        """--yes, else a typed y at a terminal; anything else is No."""
        if self.args.yes:
            return True
        return self.interactive and self.ask(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")

    def pick(self, prompt: str, options: list[str], default: str) -> str:
        for number, option in enumerate(options, 1):
            label = CHOICES[option][0] if option in CHOICES else option
            print(f"  {number} {label}" + ("  (default)" if option == default else ""))
        while True:
            answer = self.ask(f"{prompt} [{options.index(default) + 1}]: ").strip().lower()
            if not answer:
                return default
            if answer in options:
                return answer
            if answer.isdigit() and 1 <= int(answer) <= len(options):
                return options[int(answer) - 1]
            print(f"  type a number from 1 to {len(options)}")

    # --- 1, 2: choose, then check ---------------------------------------------

    def choose(self) -> str:
        if self.args.engine:
            return self.args.engine
        if not self.interactive:
            return "free"
        print("\nWhich engine should Company OS run in?")
        return self.pick("engine", list(CHOICES), "free")

    def check_prereqs(self, choice: str) -> None:
        print("\nPrerequisites")
        rows = prereqs.check(choice, self.info)
        for row in rows:
            state = "MISSING" if not row["ok"] else "WARNING" if row["fix"] else "ok"
            print(f"  {state:8} {row['name']}: {row['found']}")
            if row["fix"]:
                print(f"    fix: {row['fix']}")
        # The node rows are listed with their fixes, but node_step decides them:
        # setup can install Node itself.
        if not all(row["ok"] or row["name"] == NODE_ROW for row in rows):
            raise SetupError("prerequisites are missing: run the fixes above, then re-run. "
                             "Nothing was changed.")

    # --- 2: system packages: one command, asked once --------------------------

    def facts(self, choice: str) -> dict:
        return self.info if self.info is not None else prereqs.gather(choice, self.run)

    def approved(self, argv: list[str], prompt: str) -> bool:
        """May `argv` run now? Without sudo: --yes, or a typed y at a terminal.
        With sudo: only at a terminal (it asks for the password there), and a
        typed y, or --yes-sudo. --yes alone never authorises sudo."""
        if argv[0] != "sudo":
            return self.confirm(prompt)
        if not self.interactive:
            return False
        return self.args.yes_sudo or self.ask(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")

    def system_packages(self, choice: str) -> None:
        """Every missing system dependency the choice needs, installed by one
        command for this machine's package manager. Declining stops setup when
        something required is missing; tmux alone is optional."""
        info = self.facts(choice)
        if info["platform"] == "macos":
            self.macos_tools(choice, info)
            return
        plan = sysdeps.plan(info, choice, root=os.geteuid() == 0)
        if plan["required"] or plan["optional"]:
            self.install_system(choice, plan)
        self.apparmor(choice)

    def install_system(self, choice: str, plan: dict) -> None:
        names = plan["required"] + [f"{n} (optional)" for n in plan["optional"]]
        print(f"\nSystem packages missing: {', '.join(names)}")
        if plan["argv"] is None:
            if plan["required"]:
                raise SetupError(
                    f"no supported package manager here (apt, dnf, pacman or zypper). Install "
                    f"{' '.join(plan['packages'])} with yours, then re-run. Nothing was changed.")
            print("  tmux is optional: without it the gallery is unavailable")
            return
        print(f"  One command installs them:\n    {shlex.join(plan['argv'])}")
        if self.dry:
            print("  would ask before running it (y/N)")
            return
        self.need_terms_flag()  # still nothing written
        if not self.approved(plan["argv"], "  Run it?"):
            if plan["required"]:
                raise SetupError("not run: run that command yourself, then re-run setup (it "
                                 "asks for sudo only at a terminal, and only on a y or "
                                 "--yes-sudo; --yes does not authorise it). Nothing was changed.")
            print("  not run: tmux is optional, the gallery stays unavailable")
            return
        self.must_run(plan["argv"], "the system package install")
        left = sysdeps.plan(self.facts(choice), choice)["required"]
        if left:
            raise SetupError(f"{', '.join(left)} still not found after that command: check "
                             f"its output, then re-run")

    def apparmor(self, choice: str) -> None:
        """bubblewrap is installed and still cannot sandbox (Ubuntu 24.04's
        AppArmor): offer the fix the same way, as one command."""
        info = self.facts(choice)
        if (info["platform"] not in deps.LINUX or choice not in deps.SANDBOXED
                or not info["tools"].get("bwrap") or info["sandbox"] == "bwrap"):
            return
        argv = sysdeps.apparmor_argv()
        print("\nbubblewrap is installed but cannot create a sandbox (AppArmor, on Ubuntu "
              f"24.04). One command allows it:\n    {argv[-1]}")
        if self.dry:
            print("  would ask before running it (y/N)")
            return
        self.need_terms_flag()
        if self.approved(["sudo"], "  Run it?"):
            self.must_run(argv, "the AppArmor profile")

    def macos_tools(self, choice: str, info: dict) -> None:
        """git comes with the Xcode Command Line Tools (no sudo); tmux is
        optional, and brew is offered for it only if it is already here."""
        tools = info["tools"]
        if not tools.get("git"):
            print("\ngit is missing. macOS installs it with the Xcode Command Line Tools "
                  f"(no sudo):\n    {shlex.join(sysdeps.XCODE_SELECT)}")
            if self.dry:
                print("  would ask before running it (y/N)")
                return
            self.need_terms_flag()
            if not self.confirm("  Run it?"):
                raise SetupError("git is needed: run `xcode-select --install`, then re-run "
                                 "setup. Nothing was changed.")
            self.must_run(sysdeps.XCODE_SELECT, "xcode-select --install")
            raise SetupError("xcode-select opened its installer: re-run setup after it "
                             "finishes. Nothing else was changed.")
        if not tools.get("tmux"):
            print("\ntmux is not installed: the gallery is unavailable (that is not an error).")
            if shutil.which("brew"):
                print("  Homebrew is here, so `brew install tmux` would add it.")
                if self.dry:
                    print("  would ask before running it (y/N)")
                elif self.confirm("  Run it?"):
                    self.must_run(["brew", "install", "tmux"], "brew install tmux")

    # --- 2a: Node, when the engine's install or build needs npm ---------------

    def needs_node(self, choice: str) -> bool:
        return choice == "free" or (choice in NPM_CLI and not shutil.which(NPM_CLI[choice]))

    def node_step(self, choice: str) -> None:
        """No Node in range where the engine needs one: ask once to install
        Node 22 for Company OS alone (nodeinstall.py). Either way the Node that
        will be used goes first on PATH for everything setup runs after this.
        Declining stops setup when the engine cannot go on without Node (free);
        for the rest it only drops the npm install options."""
        if not self.needs_node(choice):
            return
        info = self.info or {}
        problems = info["node_problems"] if info.get("node_problems") is not None \
            else nodecheck.check_node(self.run)
        if not problems:
            if nodecheck.managed_in_use(self.run):
                self.upgrade_managed_node()
                self.use_managed_node(announce=not self.args.resumed)
            return
        name = nodeinstall.archive_name()
        managed = nodecheck.managed_dir()
        print("\nNode.js: none in range (>=20.18 <25, npm 10+) was found.")
        print(f"  Setup can install Node {nodeinstall.NODE_VERSION} (LTS) for Company OS alone, "
              f"in {managed}.\n  It is the official build from nodejs.org: no admin rights, "
              f"nothing system-wide, no shell profile or PATH edited. It will:")
        for step in nodeinstall.steps(name):
            print(f"    {step}")
        if self.dry:
            print("  would ask before downloading (y/N)")
            return
        self.need_terms_flag()  # still nothing written
        if not self.confirm("  Install it?"):
            self.node_unavailable(choice, "not installed")
            return
        try:
            nodeinstall.install()
        except nodeinstall.NodeInstallError as exc:
            raise SetupError(f"Node install failed: {exc}\n{self.node_manual()}\n"
                             f"Nothing else was changed; downloads go in "
                             f"{nodeinstall.downloads_dir()}.") from None
        if nodecheck.managed_in_use(self.run):
            print(f"  installed Node {nodeinstall.NODE_VERSION}: {managed}")
            self.use_managed_node(announce=False)
        else:
            raise SetupError(f"Node was unpacked into {managed} but does not run here: remove "
                             f"it and install Node 22 by hand.\n{self.node_manual()}")

    def upgrade_managed_node(self) -> None:
        """Company OS's own Node, in use, older than the pin: replace it in
        place (after the same y as the first install). Else say it is current."""
        have, pin = nodecheck.managed_version(self.run), nodeinstall.NODE_VERSION
        if self.args.resumed or not deps.older(have, pin):
            if not self.args.resumed:
                print(f"\nnode ok ({have})")
            return
        print(f"\nNode.js: Company OS's own is {have}; the pin is {pin}. Setup will replace it "
              f"in {nodecheck.managed_dir()}:")
        for step in nodeinstall.steps(nodeinstall.archive_name()):
            print(f"    {step}")
        if self.dry:
            print("  would ask before downloading (y/N)")
            return
        self.need_terms_flag()
        if not self.confirm("  Upgrade it?"):
            print(f"  kept node {have}: re-run and answer y (or pass --yes) to upgrade")
            return
        try:
            nodeinstall.install()
        except nodeinstall.NodeInstallError as exc:
            raise SetupError(f"Node upgrade failed: {exc}\nNode {have} is still in place; "
                             f"downloads go in {nodeinstall.downloads_dir()}.") from None
        print(f"  upgraded node {have} -> {pin}")

    def node_unavailable(self, choice: str, why: str) -> None:
        if choice == "free":
            raise SetupError(f"{why}: free models need Node to build FreeLLMAPI.\n"
                             f"{self.node_manual()}\nThen re-run. Nothing was changed.")
        print(f"  {why}. Without Node, the npm install options below are not offered.\n"
              f"{self.node_manual()}")

    def node_manual(self) -> str:
        return "Install Node 22 yourself with one of:\n" + "\n".join(
            f"  - {option}" for option in nodecheck.manual_options())

    def use_managed_node(self, announce: bool) -> None:
        """Company OS's own Node first on this process's PATH: setup's
        subprocesses (npm ci, npm install -g, the FreeLLMAPI service's `node`)
        inherit it. The shell's PATH and profiles are not touched."""
        os.environ.update(nodecheck.path_with(nodecheck.managed_bin()))
        if announce:
            print(f"\nNode.js: using Company OS's own, {nodecheck.managed_dir()}")

    # --- 2b: the private venv, then setup again under its python --------------

    def need_terms_flag(self) -> None:
        if not self.dry and not self.interactive and not self.args.accept_terms:
            raise SetupError("a non-interactive run needs --accept-terms. Nothing was written.")

    def private_venv(self, choice: str) -> bool:
        """Make the venv after one y (--yes skips the question), then re-run
        setup under its python, the only one that has PyYAML. Returns True when
        the rest of setup cannot run in this process: it was handed over (or a
        dry run has no PyYAML to go on with)."""
        venv = pyvenv.venv_dir()
        state = pyvenv.status(self.run, venv)["state"]
        if state == "ok" and not self.args.resumed:
            print("\nPrivate Python environment: " + str(venv))
            for line in pyvenv.changes(pyvenv.installed(self.run, venv)):
                print(f"  {line}")
        if state != "ok":
            print(f"\nPrivate Python environment: {venv}")
            print("  Company OS keeps the Python packages it needs in this one folder and "
                  "installs nothing\n  into your system Python. Packages and versions: "
                  f"{pyvenv.REQUIREMENTS}\n  Source: {pyvenv.SOURCE}. It will run:")
            for argv in pyvenv.commands(state, venv):
                print(f"    {shlex.join(argv)}")
            if self.dry:
                print("  would ask before running them (y/N)")
            else:
                self.need_terms_flag()  # still nothing written
                if not self.confirm("  Install them?"):
                    raise SetupError("not installed: Company OS needs these packages. Re-run "
                                     "and answer y (or pass --yes). Nothing was changed.")
                for line in pyvenv.install(self.run, venv):
                    print(f"  {line}")
                print(f"  installed: {venv}")
        if pyvenv.running_in(venv):
            return False
        if self.dry and state != "ok":
            return importlib.util.find_spec("yaml") is None  # no venv to re-run under yet
        if self.args.resumed:
            raise SetupError(f"setup was re-run under {pyvenv.python_path(venv)} but is not "
                             f"inside {venv}: remove it and re-run")
        python = str(pyvenv.python_path(venv))
        argv = [python, str(Path(__file__).resolve()), *self.argv, "--engine", choice, "--resumed"]
        sys.stdout.flush()
        self.execv(python, argv)
        return True

    # --- everything that must be known before the first write -----------------

    def preflight(self, choice: str) -> None:
        """A non-interactive run that would stop for a missing answer stops
        here, before it has written anything."""
        if self.dry:
            return
        self.need_terms_flag()
        if choice in ("free", "byok"):
            self.key_from_env()  # a --key-env naming nothing
        if choice == "byok" and self.args.model:
            _check_model(self.args.provider, self.args.model)
        if self.interactive:
            return
        if choice == "byok":
            if not self.args.provider:
                raise SetupError("byok without a terminal needs --provider")
            if self.args.provider == "other" and not self.args.base_url:
                raise SetupError("--provider other needs --base-url")
            if not self.key_from_env() and not self.stored_key(BYOK[self.args.provider][1]):
                raise SetupError("byok without a terminal needs --key-env NAME")
            if (self.args.provider == "other" and not self.args.model
                    and not _stored_models("other", self.args.base_url)):
                raise SetupError("--provider other needs --model: its API's id for the model")
        if choice == "free":
            import freellmapi
            if not self.key_from_env() and not self.stored_key(freellmapi.KEY_NAME):
                raise SetupError(
                    "free without a terminal needs the gateway's unified key (--key-env NAME). "
                    "For a first install, run setup in a terminal.")

    def key_from_env(self) -> str | None:
        if not self.args.key_env:
            return None
        value = os.environ.get(self.args.key_env, "").strip()
        if not value:
            raise SetupError(f"--key-env: ${self.args.key_env} is not set")
        return value

    def stored_key(self, name: str) -> str | None:
        import machine
        return machine.credentials().get(name) or None

    def read_key(self, prompt: str) -> str:
        if not self.interactive:
            raise SetupError("no key: pass --key-env NAME")
        with warnings.catch_warnings():
            # getpass falls back to echoing input when it can't hide it.
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                key = self.getpass_fn(f"{prompt} (not shown as you type): ").strip()
            except (EOFError, getpass.GetPassWarning):
                raise SetupError("cannot read a key without showing it: pass --key-env "
                                 "NAME") from None
        if not key:
            raise SetupError("no key entered")
        return key

    # --- terms ----------------------------------------------------------------

    def accept_terms(self) -> None:
        text = terms_text()
        print("\n" + text)
        if self.dry:
            print("would require a typed `yes` and record terms_ack")
            return
        if not self.args.accept_terms:
            if self.ask("Type `yes` to accept these terms: ") != "yes":
                raise SetupError("terms not accepted: only an exact `yes` counts. Nothing "
                                 "was written.")
        import machine
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if (machine.load().get("terms_ack") or {}).get("text_sha256") != digest:
            machine.update(terms_ack={"date": datetime.date.today().isoformat(),
                                      "license_name": license_name(), "text_sha256": digest})

    # --- 3: the engine's CLI --------------------------------------------------

    def install_cli(self, engine: str) -> None:
        module = engines.module(engine)
        if self.dry:
            # Not detect(): `opencode --version` writes into HOME.
            import harness
            path = harness.find_binary({"binary": module.BINARY,
                                        "binary_paths": getattr(module, "BINARY_PATHS", ())})
            if path:
                print(f"\n{engine}: found {path}")
                return
        else:
            found = module.detect()
            if found["installed"]:
                print(f"\n{engine}: found {found['path']} "
                      f"({found['version'] or 'unknown version'})")
                return
        print(f"\n{engine} is not installed. Ways to install it (any one):")
        for description, argv, url in module.install_commands(self.info_platform()):
            print(f"  {description}\n    source: {url}")
            if not argv:
                continue
            print(f"    command: {shlex.join(argv)}")
            if self.dry:
                print("    would ask before running it")
            elif not shutil.which(argv[0]):
                print(f"    not offered: {argv[0]} is not on PATH")
            elif self.confirm("    Run this command?"):
                with download_progress(getattr(module, "download_dir", lambda _h: None)(
                        Path.home())):
                    self.must_run(argv, description)
                found = module.detect()
                if not found["installed"]:
                    print(f"  {engine} is not on this shell's PATH yet: open a new shell")
                elif Path(found["path"]).is_relative_to(nodecheck.managed_dir()):
                    print(f"  {engine} is in {found['path']}, inside Company OS's own Node "
                          f"folder, which is not on your shell's PATH")
                return
        if not self.dry:
            print(f"  continuing without it: install {engine} before `company pm`")

    def info_platform(self) -> str:
        return (self.info or {}).get("platform") or engines.platform_name()

    def must_run(self, argv: list[str], what: str, **kwargs) -> None:
        try:
            self.run(argv, check=True, **kwargs)
        except (OSError, subprocess.CalledProcessError) as exc:
            raise SetupError(f"{what} failed: {exc}") from None

    # --- 4: the model provider ------------------------------------------------

    def setup_free(self) -> None:
        import freellmapi
        import machine
        import providers
        print("\n" + providers.FREE_TIER_NOTICE.read_text(encoding="utf-8"))
        print("(For information: consent is asked per repo, by `company consent free-tier`.)")
        dest = machine.home() / "freellmapi"
        port = self.args.port or _env_port(dest / freellmapi.ENV_FILE) or DEFAULT_PORT
        url = f"http://127.0.0.1:{port}/v1"
        if self.dry:
            print(f"\nwould clone, pin ({freellmapi.PINNED_COMMIT[:12]}) and build FreeLLMAPI "
                  f"in {dest}, and write {dest / freellmapi.ENV_FILE} if absent")
            self.start_service(freellmapi.service(dest, port), running=False)
            print(f"would ask for the unified key, store it in {machine.credentials_path()}, "
                  f"and register {url} as provider freellmapi (default) in "
                  f"{machine.home() / 'config' / 'providers.yaml'}")
            return
        self.install_freellmapi(freellmapi, dest, port)
        key = self.key_from_env()
        old = self.stored_key(freellmapi.KEY_NAME)
        running = bool(old) and services.health(url, old)["ok"]
        self.start_service(freellmapi.service(dest, port), running)
        if not key and running:
            print("  keeping the unified key already stored: the gateway accepts it")
            key = old
        if not key and self.interactive:
            print(f"\nNow, in a browser:\n  1. open http://127.0.0.1:{port}\n"
                  f"  2. add your provider keys on the Keys page (free providers: {KEYS_PAGE})\n"
                  f"  3. copy the unified key it shows")
            print(FREE_TIER_LIMITS)
            key = self.read_key("Paste the unified key")
        key = key or old
        freellmapi.register(url, key)
        _set_default("freellmapi")  # register() leaves an earlier default in place
        for attempt in range(HEALTH_TRIES):
            health = services.health(url, key)
            # Only a gateway that isn't listening yet is worth waiting for.
            if health["ok"] or not str(health["error"]).startswith("cannot connect"):
                break
            if attempt < HEALTH_TRIES - 1:
                time.sleep(1)
        if not health["ok"]:
            raise SetupError(f"FreeLLMAPI at {url} is not healthy: {health['error']}. Check "
                             f"that it is running and the key is right, then re-run.")
        print(f"  FreeLLMAPI healthy, {len(health['models'])} models")

    def install_freellmapi(self, freellmapi, dest: Path, port: int) -> None:
        """Clone, pin and build it, unless the checkout already is at the pin and
        built: then nothing runs. Says which: 'ok', 'installed' or 'upgraded'."""
        pin = freellmapi.PINNED_COMMIT
        have = prereqs.freellmapi_commit(self.run, dest) if (dest / ".git").exists() else None
        env = dest / freellmapi.ENV_FILE
        if (have == pin and (dest / "server" / "dist" / "index.js").exists() and env.exists()
                and freellmapi._env_host(env) in freellmapi._LOCAL_HOSTS):
            print(f"\nFreeLLMAPI ok ({pin[:12]})")
            return
        print(f"\nInstalling FreeLLMAPI in {dest} (clone, pinned commit, npm build) ...")
        try:
            freellmapi.install(dest, port=port, run=self.run)
        except (freellmapi.InstallError, OSError, subprocess.CalledProcessError) as exc:
            raise SetupError(f"FreeLLMAPI install failed: {exc}") from None
        print(f"  upgraded FreeLLMAPI {have[:12]} -> {pin[:12]}" if have
              else f"  installed FreeLLMAPI {pin[:12]}")

    def start_service(self, service: dict, running: bool) -> None:
        files = {path: body if isinstance(body, bytes) else body.encode("utf-8")
                 for path, body in service["files"].items()}
        if running and all(p.exists() and p.read_bytes() == b for p, b in files.items()):
            print("  FreeLLMAPI service: already in place and answering")
            return
        if service["kind"] == "foreground":
            print("\nNo service manager here (WSL2 without systemd). Start FreeLLMAPI in "
                  f"another terminal and leave it running:\n  {service['activation']}")
            return
        for path, body in files.items():
            print(f"\nService file {path}:\n{body.decode('utf-8')}")
        print(f"Activation command:\n  {service['activation']}")
        if self.dry:
            print("would ask before writing the file and running the command")
            return
        if not self.confirm("Write the service file and run that command?"):
            print("  not started: re-run setup and answer y, or write the file above and run "
                  "the command yourself")
            return
        import machine
        (machine.home() / "logs").mkdir(parents=True, exist_ok=True)
        for path, body in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        try:
            self.run(["sh", "-c", service["activation"]], check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            # launchd refuses to load a loaded service; the health check decides.
            print(f"  the activation command failed ({exc}); checking the gateway anyway")

    def setup_byok(self) -> None:
        import machine
        name = self.args.provider
        if not name and self.dry:
            print("\nwould ask for the provider, its key and max_classification")
            return
        if not name:
            print("\nWhich provider is your API key for?")
            name = self.pick("provider", list(BYOK), "openai")
        default_url, key_name, trust = BYOK[name]
        base_url = self.args.base_url
        if name == "other" and not base_url:
            if self.dry:
                base_url = "<base URL>"
            else:
                base_url = self.ask("Base URL of its OpenAI-compatible API: ").strip()
                if not base_url:
                    raise SetupError("--provider other needs a base URL")
        if base_url and base_url != default_url:
            trust = "third_party"  # first_party means the vendor's own endpoint
        level = self.args.max_classification
        if not level and self.interactive and not self.dry:
            print("\nThe most sensitive project this provider may see:")
            level = self.pick("max_classification", [v.lower() for v in LEVELS], "internal")
        base_url = base_url or default_url
        spec = {"auth": "env", "key_ref": key_name, "trust": trust,
                "max_classification": (level or "INTERNAL").upper(),
                "base_url": base_url, "models": self.byok_models(name, base_url)}
        models = ", ".join(f"{tier} {spec['models'][tier]}" for tier in TIERS)
        path = machine.home() / "config" / "providers.yaml"
        if self.dry:
            print(f"\nwould store ${key_name} in {machine.credentials_path()} and set provider "
                  f"{name} ({trust}, up to {spec['max_classification']}) as default in {path}, "
                  f"with models: {models}")
            return
        key = self.key_from_env()
        if not key and self.interactive:
            key = self.read_key(f"API key for {name}")
        _write_provider(name, spec)  # validates first: a bad URL stores nothing
        if key:
            machine.set_credential(key_name, key)
        print(f"\nprovider {name} ({trust}, up to {spec['max_classification']}) written to "
              f"{path}; its key is in {machine.credentials_path()}")
        print(f"  models: {models}")
        self.check_models(base_url, key or self.stored_key(key_name), spec["models"])

    def byok_models(self, name: str, base_url: str) -> dict:
        """The model id for each tier: --model or a typed one (all tiers), else
        what this machine already uses for the provider, else its defaults."""
        default = _stored_models(name, base_url) or BYOK_MODELS.get(name)
        model = self.args.model
        if not model and self.interactive and not self.dry:
            if default:
                print("\nModel ids: " + ", ".join(f"{t} {default[t]}" for t in TIERS))
                model = self.ask("Press Enter to use them, or type one id for all three: ")
            else:
                model = self.ask("\nModel id, as this API names it: ")
            model = model.strip()
        if model:
            _check_model(name, model)
            return dict.fromkeys(TIERS, model)
        if default:
            return dict(default)
        if self.dry:
            return dict.fromkeys(TIERS, "<model id>")
        raise SetupError("--provider other needs a model id")

    def check_models(self, base_url: str, key: str | None, models: dict) -> None:
        """Warns, never refuses: not every API lists its models to a bearer key."""
        if not key:
            return
        listed = services.health(base_url, key)
        if not listed["ok"] or not listed["models"]:
            print(f"  could not check the model ids against {base_url}/models "
                  f"({listed['error'] or 'empty list'})")
            return
        missing = sorted(set(models.values()) - set(listed["models"]))
        if missing:
            print(f"  WARNING: {base_url}/models does not list {', '.join(missing)}: "
                  f"re-run with --model <id>")
        else:
            print("  model ids: listed by the provider")

    def use_native_login(self) -> None:
        """claude, codex and agy run on their own login: a default provider left
        by an earlier free or byok setup must not capture them."""
        path, cfg = _providers_file()
        current = cfg.get("default")
        if current in (None, "native"):
            return
        if self.dry:
            print(f"would change the default provider in {path} from {current} to native")
            return
        _set_default("native")
        print(f"\ndefault provider in {path} changed from {current} to native")

    # --- 5: PATH --------------------------------------------------------------

    def add_to_path(self) -> None:
        shell = os.environ.get("SHELL", "")
        rc = next((Path.home() / name for suffix, name in
                   (("zsh", ".zshrc"), ("bash", ".bashrc")) if shell.endswith(suffix)), None)
        line = f'export PATH="{ROOT}/bin:$PATH"  # company-os'
        if rc is None:
            print(f"\nPATH      unknown shell: add this line yourself:\n  {line}")
            return
        text = rc.read_bytes() if rc.exists() else b""
        if b"# company-os" in text:
            print(f"\nPATH      already configured in {rc}")
        elif self.dry:
            print(f"\nPATH      would add to {rc}: {line}")
        else:
            with rc.open("ab") as fh:
                fh.write(f"\n{line}\n".encode("utf-8"))
            print(f"\nPATH      added to {rc} (open a new shell, or: source {rc})")

    # --- 6, 7 -----------------------------------------------------------------

    def wire(self, engine: str) -> None:
        import machine
        module = engines.module(engine)
        if self.dry and engine == "opencode":
            # wire() reads the provider this run has not written.
            print(f"would write {module.pm_json_path(machine.home())}")
        else:
            pm = module.pm_json_path(machine.home()) if engine == "opencode" else None
            try:
                before = pm.read_bytes() if pm and pm.exists() else None
                changes = module.wire(ROOT, Path.home(), machine.home(), dry_run=self.dry)
                if pm and not self.dry:
                    _set_pm_models(module)
                    if before is not None and pm.read_bytes() == before:
                        changes = []
            except (OSError, ValueError, RuntimeError) as exc:
                raise SetupError(f"wiring {engine} failed: {exc}") from None
            for change in changes or ["already wired"]:
                print(f"{'would: ' if self.dry else '  '}{change}")
        if self.dry:
            print(f"would record engine {engine} in {machine.home() / 'machine.yaml'}")
        else:
            machine.update(engine=engine)

    # --- 8, 9 -----------------------------------------------------------------

    def self_check(self) -> str:
        """Returns `company engine status`'s output."""
        company = str(ROOT / "bin" / "company")
        if self.dry:
            print("\nwould self-check: company --help, company engine status"
                  + ("" if self.args.skip_self_test else ", the smoke tests"))
            return ""
        print("\nSelf-check")
        problems = release_problems()
        if problems and os.environ.get(RELEASE_ENV) == "1":
            raise SetupError("release build refused: " + "; ".join(problems))
        for problem in problems:
            print(f"  release   NOT releasable: {problem}")
        status = ""
        for label, argv in (("cli", [company, "--help"]),
                            ("engine", [company, "engine", "status"])):
            result = self.captured(argv)
            if result.returncode != 0:
                raise SetupError(f"`{shlex.join(argv)}` failed:\n{result.stderr or result.stdout}")
            print(f"  {label:9} responds")
            status = result.stdout
        print(status, end="")
        if self.args.skip_self_test:
            print("  tests     skipped (--skip-self-test)")
            return status
        print("  tests     running the full suite (6-10 minutes) ..." if self.args.full_self_test
              else "  tests     running the smoke set (about 30 seconds) ...", flush=True)
        result = self.run_suite()
        output = (result.stderr or "") + (result.stdout or "")
        if result.returncode != 0:
            wanted = ("FAIL:", "ERROR:", "Ran ", "FAILED")
            raise SetupError("tests FAILED: do not use this install until they pass:\n"
                             + "\n".join(ln for ln in output.splitlines()
                                         if ln.startswith(wanted)))
        print("  tests     pass")
        return status

    def run_suite(self):
        """Under an empty HOME. The tests must not read the machine layer this
        run has just written: its provider would refuse their fake workers."""
        with tempfile.TemporaryDirectory() as home:
            env = {k: v for k, v in os.environ.items()
                   if k not in ("CLAUDE_CONFIG_DIR", "CODEX_HOME")}
            env.update(HOME=home)
            if pyvenv.python_path().exists():
                # test.sh's `python3` is the venv's: the suite runs where the CLI does.
                env["PATH"] = os.pathsep.join([str(pyvenv.python_path().parent),
                                               env.get("PATH", "")])
            argv = ["sh", str(ROOT / "tools" / "test.sh")]
            return self.captured(argv if self.args.full_self_test else argv + ["--smoke"],
                                 env=env)

    def captured(self, argv: list[str], **kwargs):
        try:
            return self.run(argv, capture_output=True, text=True, **kwargs)
        except OSError as exc:
            raise SetupError(f"cannot run {argv[0]}: {exc}") from None

    def finish(self, choice: str, engine: str, status: str) -> None:
        if self.dry:
            print("\nDry run: nothing was written.")
            return
        from verbs.onboard import MACHINE_CHOICE_FILES
        print("\nDone. Open a new shell, then:\n  cd /path/to/your/repo\n"
              "  company          opens the app: press o to set this repo up, p to start the PM\n"
              "Or without the app:\n"
              f"  {shlex.quote(str(ROOT / 'install.sh'))} --onboard\n  company pm\n"
              "(o and --onboard run `company onboard --keep-engine`: it onboards, then removes\n"
              f"the default copies of {' and '.join(MACHINE_CHOICE_FILES)} that init puts in\n"
              ".company/config/: they would override the engine you chose here. Run it again\n"
              "after any `company init`.)")
        if choice == "free":
            print("\nEach repo needs its own consent before free models may receive its code:\n"
                  "  company consent free-tier      (you type `yes`; it is recorded)")
        lines, keep = [], False
        for line in status.splitlines():
            keep = line.startswith("launchable:") or (keep and line.startswith("  - "))
            if keep:
                lines.append(line)
        print("\nCan workers launch yet? (`company engine status`)")
        print("\n".join(lines) or "  unknown: run `company engine status`")
        if any(line.split() == ["launchable:", "no"] for line in lines):
            print("Workers cannot launch on this engine yet. A guarded engine launches only "
                  "after its guard smoke test passes and guards_verified is recorded.")

    def main(self) -> None:
        print(f"Company OS setup ({ROOT})" + ("  [dry run]" if self.dry else ""))
        choice = self.choose()
        engine = CHOICES[choice][1]
        if not self.args.resumed:  # the run that handed over has done this
            self.system_packages(choice)
            self.check_prereqs(choice)
        self.node_step(choice)  # also after the hand-over: it puts Node on this PATH
        if self.private_venv(choice):
            if self.dry:
                print("\nDry run: nothing was written. The steps after the venv need PyYAML: "
                      "run this again once it exists.")
            return
        license_name()  # a LICENSE with no name stops setup before any question
        self.preflight(choice)
        self.accept_terms()
        self.install_cli(engine)
        if choice == "free":
            self.setup_free()
        elif choice == "byok":
            self.setup_byok()
        else:
            self.use_native_login()
        self.add_to_path()
        self.wire(engine)
        self.finish(choice, engine, self.self_check())


class download_progress:
    """While a vendor installer that prints nothing downloads into `folder`, say
    every `every` seconds how much has arrived, so a slow download does not look
    like a hang. No folder: does nothing."""

    def __init__(self, folder: Path | None, every: float = 15.0, out=print):
        self.folder, self.every, self.out = folder, every, out
        self.stop = threading.Event()
        self.thread = None

    def size(self) -> int:
        try:
            return sum(f.stat().st_size for f in self.folder.iterdir() if f.is_file())
        except OSError:
            return 0

    def tick(self, start: float) -> None:
        while not self.stop.wait(self.every):
            mb = self.size() / 1e6
            if mb:
                self.out(f"    downloading: {mb:.0f} MB so far ({time.monotonic() - start:.0f}s)",
                         flush=True)

    def __enter__(self):
        if self.folder is not None:
            self.thread = threading.Thread(target=self.tick, args=(time.monotonic(),),
                                           daemon=True)
            self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        if self.thread is not None:
            self.thread.join()
        return False


def onboard(run, dry: bool) -> int:
    """`company onboard --keep-engine` in this repo (it drops the unchanged
    default copies that would override this machine's engine and provider; see
    verbs/onboard.py, which the terminal app's onboard key runs too). Returns
    onboard's exit code."""
    import cliutil
    from verbs.onboard import MACHINE_CHOICE_FILES
    repo = cliutil.find_repo_root()
    if dry:
        print(f"would run `company onboard --keep-engine` in {repo}, which removes unchanged "
              f"default copies of {', '.join(MACHINE_CHOICE_FILES)} from "
              f"{repo / '.company' / 'config'}")
        return 0
    try:
        return run([str(ROOT / "bin" / "company"), "onboard", "--keep-engine"],
                   cwd=repo).returncode
    except OSError as exc:
        raise SetupError(f"cannot run company onboard: {exc}") from None


def _check_model(provider: str | None, model: str) -> None:
    if model == "auto" and provider in BYOK_MODELS:
        raise SetupError(f"{provider} has no model called `auto`: give a real model id")


def _stored_models(name: str, base_url: str) -> dict | None:
    """The tier models this machine's providers.yaml already holds for `name`
    at the same endpoint."""
    spec = (_providers_file()[1].get("providers") or {}).get(name) or {}
    models = spec.get("models")
    if spec.get("base_url") == base_url and models and all(models.get(t) for t in TIERS):
        return models
    return None


def _set_pm_models(opencode) -> None:
    """Give the PM the provider's model ids, as workers get them: wire()
    renders pm.json without them, which asks the provider for `auto`."""
    import machine
    import opencode_config
    spec = opencode.machine_provider(ROOT, machine.home())
    if not spec.get("models"):
        return
    path = opencode.pm_json_path(machine.home())
    config = json.loads(path.read_text(encoding="utf-8"))
    config["provider"] = opencode_config.render(
        {}, "", provider_spec=spec, authority_table={}, secret_globs=(),
        models=spec["models"])["provider"]
    path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _env_port(env: Path) -> int | None:
    """PORT from an existing FreeLLMAPI env file, which install() never rewrites."""
    try:
        for line in env.read_text(encoding="utf-8").splitlines():
            name, _, value = line.strip().partition("=")
            if name.strip() == "PORT":
                return int(value.strip().strip("\"'"))
    except (OSError, ValueError):
        pass
    return None


def _providers_file() -> tuple[Path, dict]:
    import machine
    import yaml
    path = machine.home() / "config" / "providers.yaml"
    try:
        cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        cfg = {}
    except (OSError, yaml.YAMLError) as exc:
        raise SetupError(f"cannot read {path}: {type(exc).__name__}") from None
    return path, cfg


def _save_providers(path: Path, cfg: dict) -> None:
    import providers
    import yaml
    providers.validate(cfg)
    text = yaml.safe_dump(cfg, sort_keys=False)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _set_default(name: str) -> None:
    path, cfg = _providers_file()
    _save_providers(path, {**cfg, "default": name})


def _write_provider(name: str, spec: dict) -> None:
    path, cfg = _providers_file()
    _save_providers(path, {**cfg, "providers": {**(cfg.get("providers") or {}), name: spec},
                           "default": name})


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="install.sh", description="Set up Company OS. Asks what it needs; every "
                                       "question also has a flag.")
    p.add_argument("--engine", choices=list(CHOICES),
                   help="free (default), byok, claude, codex or agy (Gemini)")
    p.add_argument("--accept-terms", action="store_true",
                   help="accept the terms of use without being asked")
    p.add_argument("--yes", action="store_true",
                   help="install the private venv's packages, and run the engine install and "
                        "service activation commands, without asking (not sudo: --yes-sudo)")
    p.add_argument("--yes-sudo", action="store_true",
                   help="also answer yes to the one system package command, which runs sudo "
                        "(--yes alone never does; neither runs sudo without a terminal)")
    p.add_argument("--check", action="store_true",
                   help="only print every dependency, who needs it, what is found and what "
                        "setup would do about it")
    p.add_argument("--non-interactive", action="store_true",
                   help="never prompt (the default when stdin is not a terminal)")
    p.add_argument("--provider", choices=list(BYOK), help="byok: whose key")
    p.add_argument("--base-url", help="byok: API base URL (required for --provider other)")
    p.add_argument("--model", metavar="ID", type=str.strip,
                   help="byok: one model id for every tier (default: the provider's usual "
                        "models; required for --provider other)")
    p.add_argument("--max-classification", type=str.upper, choices=LEVELS,
                   help="byok: the most sensitive project it may see (default INTERNAL)")
    p.add_argument("--key-env", metavar="NAME",
                   help="free/byok: read the key from this env var instead of asking")
    p.add_argument("--port", type=int,
                   help=f"free: FreeLLMAPI's port (default {DEFAULT_PORT})")
    p.add_argument("--skip-self-test", action="store_true",
                   help="don't run the test suite in the self-check")
    p.add_argument("--full-self-test", action="store_true",
                   help="run the full test suite (6-10 minutes), not the smoke set")
    p.add_argument("--resumed", action="store_true", help=argparse.SUPPRESS)  # set by setup
    p.add_argument("--dry-run", action="store_true", help="print every change; write nothing")
    p.add_argument("--release-check", action="store_true",
                   help="only report whether this checkout may be released")
    p.add_argument("--onboard", action="store_true",
                   help="only onboard the repo you are in, keeping this computer's engine "
                        "and provider choice")
    return p


def main(argv=None, *, input_fn=input, getpass_fn=getpass.getpass, run=subprocess.run,
         interactive=None, info=None, execv=os.execv) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args = parser().parse_args(argv)
    try:
        if args.release_check:
            problems = release_problems()
            print("\n".join(problems) or "releasable")
            return 1 if problems else 0
        if args.check:
            print(prereqs.format_table(prereqs.report(args.engine or "free", info, run)))
            return 0
        if args.onboard:
            return onboard(run, args.dry_run)
        if interactive is None:
            interactive = sys.stdin is not None and sys.stdin.isatty()
        Setup(args, input_fn, getpass_fn, run, interactive and not args.non_interactive,
              info, argv, execv).main()
    except KeyboardInterrupt:
        print("\nsetup interrupted", file=sys.stderr)
        return 130
    except (SetupError, RuntimeError) as exc:
        # Includes machine, provider and FreeLLMAPI errors, which name paths
        # and variables, never a value.
        print(f"\nsetup: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
