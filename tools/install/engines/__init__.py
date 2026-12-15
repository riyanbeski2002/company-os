"""Per-engine wiring for the installer and `company pm` / `company engine`.

An engine is the agent CLI the PM (and, where it can be guarded, workers) run
in. Each module here (claude, opencode, codex, agy) exposes:

  detect()                  {installed, path, version}: `<cli> --version`, nothing else
  install_commands(platform)  [(description, argv, source_url)] from INSTALL_COMMANDS
  wire(plugin_root, home, machine_home, dry_run=False) -> list[str]
                            the change lines; idempotent, so a second run is []
                            (a refused overwrite is reported every run)

Homebrew is never required: its commands are offered only when `brew` is on PATH.
Nothing in INSTALL_COMMANDS is run from here: the caller shows the command and
its vendor URL and the operator approves it. An empty argv means the vendor
offers no scriptable install; the URL is the instruction.

What each engine does and does not protect is docs/terminal-app/ENGINES.md.
"""

from __future__ import annotations

import importlib
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "company"))

import services  # noqa: E402

ENGINES = ["claude", "opencode", "codex", "agy"]
PLATFORMS = ("macos", "linux", "wsl2")

POINTER_START = "<!-- company-os:start -->"
POINTER_END = "<!-- company-os:end -->"

_CLAUDE_DOCS = "https://docs.claude.com/en/docs/claude-code/setup"
_OPENCODE_DOCS = "https://opencode.ai/docs/"
_CODEX_DOCS = "https://github.com/openai/codex#installing-and-running-codex-cli"
_AGY_PAGE = "https://antigravity.google/download"

_CLAUDE = ("Claude Code, vendor installer (downloads about 330 MB: minutes on a slow link)",
           ["sh", "-c", "curl -fsSL https://claude.ai/install.sh | bash"],
           _CLAUDE_DOCS)
_OPENCODE = ("opencode, vendor installer", ["sh", "-c", "curl -fsSL https://opencode.ai/install | bash"],
             _OPENCODE_DOCS)
_OPENCODE_NPM = ("opencode, via npm", ["npm", "install", "-g", "opencode-ai"], _OPENCODE_DOCS)
_CODEX_NPM = ("Codex CLI, via npm", ["npm", "install", "-g", "@openai/codex"], _CODEX_DOCS)
_CODEX_BREW = ("Codex CLI, via Homebrew", ["brew", "install", "--cask", "codex"], _CODEX_DOCS)
_AGY = ("agy has no scriptable install; install it from the vendor page", [], _AGY_PAGE)

INSTALL_COMMANDS = {
    "claude": {"macos": [_CLAUDE], "linux": [_CLAUDE], "wsl2": [_CLAUDE]},
    "opencode": {"macos": [_OPENCODE, _OPENCODE_NPM], "linux": [_OPENCODE, _OPENCODE_NPM],
                 "wsl2": [_OPENCODE, _OPENCODE_NPM]},
    # npm with Company OS's Node is the way; Homebrew only as an alternative, and
    # only where it is already installed (commands() drops it otherwise).
    "codex": {"macos": [_CODEX_NPM, _CODEX_BREW], "linux": [_CODEX_NPM], "wsl2": [_CODEX_NPM]},
    "agy": {"macos": [_AGY], "linux": [_AGY], "wsl2": [_AGY]},
}

# Whether the engine's own OS sandbox keeps a worker off the network, by
# platform. Not derived at runtime: each value is what ENGINES.md claims and the
# probe or harness.yaml supports. opencode has none; company-os wraps it, so
# `company engine status` asks sandboxrun.describe() instead.
NETWORK_CONFINED = {
    "claude": {"macos": True, "linux": True, "wsl2": True},
    "codex": {"macos": True, "linux": True, "wsl2": True},
    "agy": {"macos": False, "linux": False, "wsl2": False},
}


def platform_name() -> str:
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "wsl2" if services.is_wsl2() else "linux"
    raise RuntimeError(f"no engine support for platform {sys.platform!r}")


def module(engine: str):
    if engine not in ENGINES:
        raise ValueError(f"engine must be one of {ENGINES}, not {engine!r}")
    return importlib.import_module(f"engines.{engine}")


def commands(engine: str, platform: str) -> list:
    if platform not in PLATFORMS:
        raise ValueError(f"platform must be one of {PLATFORMS}, not {platform!r}")
    return [(description, list(argv), url)
            for description, argv, url in INSTALL_COMMANDS[engine][platform]
            if not argv or argv[0] != "brew" or shutil.which("brew")]


def detect_binary(name: str, binary_paths=()) -> dict:
    import harnesses
    found = harnesses.detect({"binary": name, "binary_paths": list(binary_paths)})
    return {"installed": bool(found["path"]), **found}


def upsert_pointer(path: Path, block: str, dry_run: bool) -> str | None:
    """Put `block` (which carries its own start/end markers) in `path`: replaced
    in place between the markers if they are there, else appended. Returns
    'added', 'updated' or None when the file already says exactly this."""
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    if POINTER_START in existing:
        head, _, rest = existing.partition(POINTER_START)
        _, _, tail = rest.partition(POINTER_END)
        text, verb = head + block + tail, "updated"
    else:
        text = (existing.rstrip() + "\n\n" if existing else "") + block + "\n"
        verb = "added"
    if text == existing:
        return None
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return verb
