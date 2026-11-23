"""The authority table (D-9) rendered into Claude Code permissions.

config/authority.yaml is the one table. A project's own
<company_root>/config/authority.yaml may add `ask` patterns, never remove
one, so loosening authority is a plugin change and not a project setting.
The `never_without_human` tier is enforced by hooks/policy.py DB_RULES
instead; the table carries no entries for it.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from staffing import PLUGIN_CONFIG

NAME = "authority.yaml"
AUDIENCES = ("pm", "worker")


def _read(path: Path) -> list[str]:
    """The `ask` patterns in one file; [] if it is absent or empty."""
    if not path.exists():
        return []
    tiers = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("tiers") or {}
    return [str(p) for p in tiers.get("ask") or []]


def load(company_root: Path) -> dict:
    """Plugin table plus the project's additions, in order, without duplicates."""
    base = _read(PLUGIN_CONFIG / NAME)
    extra = _read(Path(company_root) / "config" / NAME)
    return {"ask": list(dict.fromkeys(base + extra))}


def claude_permissions(table: dict, audience: str) -> dict:
    """Claude Code `permissions` block: a PM session is asked, a headless
    worker has nobody to ask, so its ask tier becomes deny."""
    if audience not in AUDIENCES:
        raise ValueError(f"audience must be one of {AUDIENCES}, not {audience!r}")
    ask = list(table.get("ask", ()))
    return {"ask": ask, "deny": []} if audience == "pm" else {"ask": [], "deny": ask}
