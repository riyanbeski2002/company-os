"""Codex: a pointer block in ($CODEX_HOME or ~/.codex)/AGENTS.md.

Codex has no `--agent`; AGENTS.md is the file it reads in every session, so the
pointer is what makes a session aware Company OS exists. The PM persona itself
goes in as `company pm`'s initial prompt.
"""

from __future__ import annotations

import os
from pathlib import Path

import engines

BINARY = "codex"

POINTER = """{start}
# Company OS

An organisational layer for delivering work with evidence. Installed at
`{root}`. The `company` CLI is on PATH.

- Is this repo onboarded? `.company/` exists at the repo root.
- To run the loop: `company pm --engine codex`, then give it one outcome.
- Read `{root}/README.md` before the first run on a live repo.

`.company/events/events.jsonl` is the authoritative state; `.company/tasks/*.json`
are a derived view. Never hand-edit either.
{end}"""


def detect() -> dict:
    return engines.detect_binary(BINARY)


def install_commands(platform: str) -> list:
    return engines.commands("codex", platform)


def codex_dir(home: Path) -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path(home) / ".codex")


def wire(plugin_root, home, machine_home, dry_run: bool = False) -> list[str]:
    path = codex_dir(home) / "AGENTS.md"
    pointer = POINTER.format(start=engines.POINTER_START, end=engines.POINTER_END,
                             root=str(plugin_root))
    did = engines.upsert_pointer(path, pointer, dry_run)
    return [f"codex: AGENTS.md pointer {did} in {path}"] if did else []
