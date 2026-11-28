"""opencode: the PM's own config, kept under the machine home.

Writes pm.json under the machine home's opencode directory and nothing else;
~/.config/opencode is the user's and is never touched. `company pm` points
OPENCODE_CONFIG at it. The provider's base URL and key are not in it: they are
the {env:COMPANY_PROVIDER_*} placeholders opencode_config renders, filled from
the launch env.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

import authority
import engines
import harness
import opencode_config
import providers

BINARY = "opencode"
AGENT = "company-pm"
# The PM runs unsandboxed in the repo, and project config loads over
# OPENCODE_CONFIG: a repo's opencode.json or .opencode plugin would run code or
# redirect the key. So it is off, under both names (CONFIG_PROJECT_DISABLE is
# read first, as worker._OPENCODE_ENV notes). The inherited OPENCODE_* names
# that would layer over pm.json go with the harness's strip_env.
PM_ENV = {"OPENCODE_DISABLE_PROJECT_CONFIG": "1", "OPENCODE_CONFIG_PROJECT_DISABLE": "1"}
# Denied, not asked: consent is a person's own, never a model's. These match
# command text, and the verb's own check is only that stdin is a terminal:
# neither stops a same-user shell that sets out to forge consent.
PM_DENIED = ("*company consent*", "*company -*consent*", "*cli.py*consent*")


def detect() -> dict:
    return engines.detect_binary(BINARY)


def install_commands(platform: str) -> list:
    return engines.commands("opencode", platform)


def pm_json_path(machine_home) -> Path:
    return Path(machine_home) / "opencode" / "pm.json"


def machine_provider(plugin_root, machine_home) -> dict:
    """The provider the PM would talk to, from the machine's providers.yaml
    (else the plugin's): the one routed to company-pm, else the default.
    No repo is involved, so no repo override applies."""
    for path in (Path(machine_home) / "config" / "providers.yaml",
                 Path(plugin_root) / "config" / "providers.yaml"):
        if path.exists():
            cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            break
    else:
        cfg = {}
    providers.validate(cfg)
    return providers.resolve(cfg, AGENT)


def render_pm(plugin_root, spec: dict) -> dict:
    """The pm.json content. The models are the provider's configured ids (`auto`
    only when it names none; a tier it leaves out takes its sonnet, else its
    first, id). permission.bash is the authority table's ask tier
    as opencode's wildcard patterns, asked (a human is at this session), and
    `company consent` denied. Last match wins, so the denials come last."""
    table = authority.load(Path(plugin_root))  # the plugin table: pm.json is machine-wide, so no repo additions
    asked = opencode_config.opencode_permissions(table, "pm")
    models = spec.get("models") or {}
    if models:
        fallback = models.get("sonnet") or next(iter(models.values()))
        models = {tier: models.get(tier) or fallback for tier in opencode_config.TIERS}
    config = opencode_config.render({}, "", provider_spec=spec, authority_table=table,
                                    secret_globs=(), models=models)
    return {
        "$schema": config["$schema"],
        "model": config["model"],
        "provider": config["provider"],
        "agent": {AGENT: {
            "description": "Company OS PM",
            "mode": "primary",
            "prompt": harness.load_persona(Path(plugin_root), AGENT),
            "permission": {"bash": {"*": "allow", **asked,
                                    **{glob: "deny" for glob in PM_DENIED}}},
        }},
    }


def wire(plugin_root, home, machine_home, dry_run: bool = False) -> list[str]:
    path = pm_json_path(machine_home)
    spec = machine_provider(plugin_root, machine_home)
    if spec["_name"] == providers.NATIVE:
        return ["opencode: no non-native provider configured on this machine; "
                f"{path} not written (register FreeLLMAPI or add a provider to providers.yaml)"]
    text = json.dumps(render_pm(plugin_root, spec), indent=2, ensure_ascii=False) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return []
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return [f"opencode: wrote {path} (provider {spec['_name']})"]
