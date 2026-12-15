"""Claude Code: the steps install.sh took (2, 2b, 3), moved here unchanged.

agents/*.md and skills/*/ symlinked into $CLAUDE_CONFIG_DIR (default
~/.claude), the four guard hooks registered in settings.json, and a pointer in
CLAUDE.md so a session in any repo knows Company OS exists.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import engines

BINARY = "claude"
# The hooks, in the order install.sh registered them: (event, matcher, script).
HOOKS = (
    ("PreToolUse", "Write|Edit|NotebookEdit|MultiEdit", "guard_paths.py"),
    ("PreToolUse", "Bash", "protect_branches.py"),
    ("PreToolUse", "Read|Grep", "guard_secrets.py"),
    ("SessionEnd", None, "emit_exit.py"),
)

POINTER = """{start}
# Company OS

An organisational layer for delivering work with evidence. Installed at
`{root}`. The `company` CLI is on PATH.

**Use it when** a task is big enough to need more than one worker, needs an
independent review, or touches something risky (auth, permissions, payments,
migrations, secrets). For a one-file change, just do the work.

- Is this repo onboarded? `.company/` exists at the repo root.
- To onboard one: `company onboard` (init + detect + baseline + doctor, stops at the first real failure)
- To run the loop: `claude --agent company-pm`, then give it one outcome.
- Read `{root}/README.md` before the first run on a live repo.

`.company/events/events.jsonl` is the authoritative state; `.company/tasks/*.json`
are a derived view. Never hand-edit either.
{end}"""


def detect() -> dict:
    return engines.detect_binary(BINARY)


def install_commands(platform: str) -> list:
    return engines.commands("claude", platform)


def download_dir(home: Path) -> Path:
    """Where the vendor installer puts its download (about 330 MB, with no
    output of its own until it finishes): setup reports its size meanwhile.
    install.sh uses $HOME/.claude/downloads whatever CLAUDE_CONFIG_DIR says."""
    return Path(home) / ".claude" / "downloads"


def config_dir(home: Path) -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path(home) / ".claude")


def _link(src: Path, dst: Path, what: str, dry_run: bool, lines: list[str]) -> None:
    if dst.is_symlink() and os.readlink(dst) == str(src):
        return
    if os.path.lexists(dst) and not dst.is_symlink():
        kind = "directory" if dst.is_dir() else "file"
        lines.append(f"{what}: SKIPPED {dst.name}: a real {kind} is already there")
        return
    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.is_symlink():
            dst.unlink()
        dst.symlink_to(src)
    lines.append(f"{what}: linked {dst.name}")


def _settings(settings_path: Path, root: str, dry_run: bool) -> list[str]:
    lines = []
    text = settings_path.read_text(encoding="utf-8") if settings_path.exists() else None
    data = json.loads(text or "{}")
    # `pluginDirectories` is not a real setting. An earlier install.sh wrote it
    # and it silently did nothing: agents were not discoverable at all.
    if data.pop("pluginDirectories", None) is not None:
        lines.append("settings: removed bogus 'pluginDirectories' key (never did anything)")
    hooks = data.setdefault("hooks", {})
    added = 0
    for event, matcher, script in HOOKS:
        command = f'python3 "{root}/hooks/{script}"'
        bucket = hooks.setdefault(event, [])
        if any(command == h.get("command") for entry in bucket for h in entry.get("hooks", [])):
            continue
        bucket.append({**({"matcher": matcher} if matcher else {}),
                       "hooks": [{"type": "command", "command": command}]})
        added += 1
    if added:
        lines.append(f"settings: {added} hooks registered in {settings_path.name} "
                     f"(the branch and secret guards act in every session; the ownership "
                     f"guard and exit record only in a worker)")
    if lines and not dry_run:
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        if text is not None:
            shutil.copy(settings_path, str(settings_path) + ".bak-company-os")
        settings_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                                 encoding="utf-8")
    return lines


def wire(plugin_root, home, machine_home, dry_run: bool = False) -> list[str]:
    root = str(plugin_root)
    claude_dir = config_dir(home)
    lines: list[str] = []
    # Like the shell glob install.sh used, neither pattern matches a dotfile.
    for src in sorted(p for p in (Path(root) / "agents").glob("*.md") if p.name[0] != "."):
        _link(src, claude_dir / "agents" / src.name, "agents", dry_run, lines)
    for src in sorted(p for p in (Path(root) / "skills").glob("*")
                     if p.is_dir() and p.name[0] != "."):
        _link(src, claude_dir / "skills" / src.name, "skills", dry_run, lines)
    lines += _settings(claude_dir / "settings.json", root, dry_run)
    pointer = POINTER.format(start=engines.POINTER_START, end=engines.POINTER_END, root=root)
    did = engines.upsert_pointer(claude_dir / "CLAUDE.md", pointer, dry_run)
    if did:
        lines.append(f"CLAUDE.md: pointer {did}")
    return lines
