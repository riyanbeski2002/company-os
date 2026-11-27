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
# How a provider reaches opencode (opencode_config's {env:...} placeholders).
PROVIDER_ENV = {"key": "COMPANY_PROVIDER_KEY", "base_url": "COMPANY_PROVIDER_BASE_URL"}
# The PM runs unsandboxed in the repo, and project config loads over
# OPENCODE_CONFIG: a repo's opencode.json or .opencode plugin would run code or
# redirect the key. So it is off, and the inherited names that would turn it
# back on (CONFIG_PROJECT_DISABLE outranks it) or layer over pm.json are dropped.
PM_ENV = {"OPENCODE_DISABLE_PROJECT_CONFIG": "1"}
PM_STRIP_ENV = ("OPENCODE_CONFIG_PROJECT_DISABLE", "OPENCODE_CONFIG_CONTENT",
                "OPENCODE_CONFIG_DIR")
# Denied, not asked: consent is a person's own, never a model's. Command
# patterns, so a second layer; the verb's own TTY check is the boundary.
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
    """The pm.json content. permission.bash is the authority table's ask tier
    as opencode's wildcard patterns, asked (a human is at this session), and
    `company consent` denied. Last match wins, so the denials come last."""
    table = authority.load(Path(plugin_root))  # the plugin table: pm.json is machine-wide, so no repo additions
    asked = opencode_config.opencode_permissions(table, "pm")
    config = opencode_config.render({}, "", provider_spec=spec, authority_table=table,
                                    secret_globs=(), models={})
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
