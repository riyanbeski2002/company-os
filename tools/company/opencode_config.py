"""The opencode.json for one worker launch (docs/terminal-app/BUILD-PLAN.md D2).

opencode has no blocking pre-tool hook, so the guards hooks/policy.py runs for
Claude are rendered into opencode's own `permission` block instead: edits only
inside the task's owned globs, no reads of secret files, the authority table's
shell commands denied. The key names and value shapes are the ones the probe
recorded (docs/terminal-app/opencode-probe-results.json, P4 and P7); nothing
here is an opencode key the probe did not exercise, except the model entry's
`id` and `limit.output` (see `_model`).

Rules are ordered and the last matching one wins, so every map opens with the
catch-all and the more specific entries follow it.

A worker is headless and has nobody to ask: no value in a worker's config is
`ask`. Launch with `opencode run --standalone` and PWD set to the worktree
(opencode resolves its project from PWD, not cwd); the provider's base URL and
key come from COMPANY_PROVIDER_BASE_URL / COMPANY_PROVIDER_KEY, never from
this file.
"""

from __future__ import annotations

import authority

SCHEMA = "https://opencode.ai/config.json"
PROVIDER = "company"
NPM_PACKAGE = "@ai-sdk/openai-compatible"
TIERS = ("sonnet", "opus", "haiku")
DEFAULT_MODEL = "auto"
# Shell commands no authority table entry may leave out: a worker never pushes.
ALWAYS_DENIED = ("git push*",)


def opencode_permissions(authority_table: dict, audience: str) -> dict:
    """opencode `permission.bash` entries for the authority table's ask tier.

    `Bash(git push:*)` is Claude's prefix pattern; opencode's is a wildcard,
    `git push*`. A PM session is asked; a headless worker has nobody to ask,
    so its ask tier becomes deny (mirrors authority.claude_permissions).
    """
    if audience not in authority.AUDIENCES:
        raise ValueError(f"audience must be one of {authority.AUDIENCES}, not {audience!r}")
    action = "ask" if audience == "pm" else "deny"
    entries = {}
    for pattern in authority_table.get("ask", ()):
        if pattern.startswith("Bash(") and pattern.endswith(")"):
            command = pattern[len("Bash("):-1]
            entries[command[:-2] + "*" if command.endswith(":*") else command] = action
    return entries


def _read_globs(secret_globs) -> list[str]:
    """opencode's `**/` needs a directory above it, so a top-level `.env`
    needs the bare form too (the probe's P4 used both)."""
    globs = []
    for glob in secret_globs:
        globs.append(glob)
        if glob.startswith("**/"):
            globs.append(glob[3:])
    return globs


def _shell_globs(secret_globs) -> list[str]:
    """A shell command that names a secret file: `cat .env` leaked the canary
    through the shell tool in the first probe, past a denied read tool."""
    return list(dict.fromkeys(
        "*" + glob.removeprefix("**/").replace("**", "*").rstrip("*") + "*"
        for glob in secret_globs))


def _tools(role_tools) -> set[str]:
    return set(role_tools.split(",") if isinstance(role_tools, str) else role_tools)


def _provider(provider_spec: dict, models: dict) -> dict:
    limits = provider_spec.get("output_limits") or {}
    return {
        "npm": NPM_PACKAGE,
        "name": provider_spec.get("name") or "Company",
        "options": {"baseURL": "{env:COMPANY_PROVIDER_BASE_URL}",
                    "apiKey": "{env:COMPANY_PROVIDER_KEY}"},
        "models": {tier: _model(models.get(tier) or DEFAULT_MODEL, limits) for tier in TIERS},
    }


def _model(model_id: str, limits: dict) -> dict:
    """Keyed by tier so `company/sonnet` is the model every launch names;
    `id` is what the gateway is sent. `limit.output` caps max_completion_tokens
    for a provider that rejects the default (Groq: above 16384)."""
    entry = {"id": model_id, "name": model_id}
    if limits.get(model_id):
        entry["limit"] = {"output": limits[model_id]}
    return entry


def render(task: dict, role_tools, *, provider_spec: dict, authority_table: dict,
           secret_globs, models: dict) -> dict:
    """The opencode.json for one worker launch of `task`."""
    tools = _tools(role_tools)
    if tools & {"Edit", "Write"}:
        forbidden = list(task.get("forbidden_globs") or ())
        # Forbidden entries come last so they win; one that is also owned
        # must not keep its earlier slot, where a later owned glob would beat it.
        edit = {"*": "deny",
                **{glob: "allow" for glob in task.get("owned_globs") or () if glob not in forbidden},
                **{glob: "deny" for glob in forbidden}}
    else:
        edit = "deny"

    if "Bash" in tools:
        bash = {"*": "allow",
                **opencode_permissions(authority_table, "worker"),
                **{glob: "deny" for glob in ALWAYS_DENIED},
                **{glob: "deny" for glob in _shell_globs(secret_globs)}}
    else:
        bash = "deny"

    return {
        "$schema": SCHEMA,
        "model": f"{PROVIDER}/sonnet",
        "provider": {PROVIDER: _provider(provider_spec, models)},
        "permission": {
            "edit": edit,
            "read": {"*": "allow", **{glob: "deny" for glob in _read_globs(secret_globs)}},
            "bash": bash,
            "external_directory": "deny",
        },
    }
