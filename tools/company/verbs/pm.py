"""`company pm [--engine E] [--dry-run]`: open the PM session in an engine.

Refused inside a worker. The PM runs unsandboxed, so nothing in the repo
shapes its launch: the harness spec (env names, strip_env, hook layer) and the
model come from the plugin's config, the provider from the machine's
providers.yaml (else the plugin's). Before anything is exec'd, a PM that would
talk to a non-native provider has to be eligible for this repo (the free-tier
consent or the classification ceiling, providers.check_eligibility) and the
engine's own login must not have been redirected (providers.native_problems).
Each refusal is the check's own message; there is no fallback to another engine
or provider.

--dry-run prints the argv and the NAMES of the env vars set, never values.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from cliutil import company_root, die, refuse_inside_worker
from verbs import engine as engine_verb
import harness
import providers
import staffing

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "install"))

from engines import opencode as opencode_engine  # noqa: E402
import machine  # noqa: E402

PLUGIN_ROOT = engine_verb.PLUGIN_ROOT
ROLE = engine_verb.PM_ROLE
# The user's own Anthropic credentials: never in the env of a PM that talks to
# another provider, whichever engine it runs in.
FIRST_PARTY_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
# An argv element longer than this is shortened in the dry-run print only.
_SHOWN = 120


def _pm_model() -> str:
    """The plugin's staffing policy pm_session.model."""
    cfg = staffing.load_config(PLUGIN_ROOT, "staffing.yaml")
    model = ((cfg.get("policy") or {}).get("pm_session") or {}).get("model")
    if not model:
        die("staffing.yaml policy.pm_session.model is not set", 2)
    return model


def _codex_hook_layer(spec: dict) -> str:
    """The hooks.PreToolUse `-c` value harness.yaml gives codex workers."""
    for tok in spec.get("command") or []:
        if tok.startswith("hooks.PreToolUse="):
            return tok.replace("{plugin_root}", str(PLUGIN_ROOT))
    die("harness.yaml's codex entry has no hooks.PreToolUse layer to guard the PM with", 2)


def _native_problems(harness_spec: dict, environ, repo: Path) -> list[str]:
    """providers.native_problems for every directory an engine started here may
    read project settings from: the cwd and its parents up to the repo root."""
    cwd = Path.cwd()
    dirs = dict.fromkeys([cwd, *(d for d in cwd.parents if d == repo or repo in d.parents),
                          repo])
    return list(dict.fromkeys(
        problem for d in dirs
        for problem in providers.native_problems(harness_spec, environ, d, Path.home())))


def build(engine: str, root: Path, environ=None) -> tuple[list[str], dict, list[str]]:
    """(argv, env vars to set, env vars to remove) for the PM in `engine`,
    after every refusal check. Dies with the check's message on a refusal.
    `root` is only what eligibility is checked against."""
    environ = os.environ if environ is None else environ
    if engine == "agy":
        die("agy cannot run the PM: its PM launch is unverified and its workers are "
            "parked (no shell sandbox). See docs/terminal-app/ENGINES.md.", 1)
    try:
        harness_spec = engine_verb.plugin_harness(engine)
        spec = engine_verb.pm_provider()
        native = spec["_name"] == providers.NATIVE
        if engine == "opencode" and native:
            die("opencode has no login of its own: route company-pm to a provider in the "
                "machine's providers.yaml (or register FreeLLMAPI), then run the installer.", 1)
        # `native_trust: none` only says the engine has no login of its own,
        # which a PM routed to a provider never uses.
        if native or harness_spec.get("native_trust") != "none":
            problems = _native_problems(harness_spec, environ, root.parent)
            if problems:
                die("; ".join(problems), 1)
        providers.check_eligibility(spec, root)
        env, remove = providers.worker_env(spec, harness_spec, environ)
    except (providers.ProviderError, machine.MachineError) as exc:
        die(str(exc), 1)
    if not native:
        # Removed before the provider's own vars are set, as for a worker.
        remove = list(dict.fromkeys(
            [*(harness_spec.get("strip_env") or []), *FIRST_PARTY_KEYS, *remove]))

    if engine == "claude":
        argv = ["claude", "--agent", ROLE, "--model", _pm_model()]
    elif engine == "opencode":
        pm_json = opencode_engine.pm_json_path(machine.home())
        if not pm_json.exists():
            die(f"{pm_json} does not exist: run the installer's engine wiring first.", 1)
        # Only `mini` takes --agent. Without --standalone opencode attaches to the
        # shared background service, which never sees this launch's env.
        argv = ["opencode", "mini", "--standalone", "--agent", ROLE]
        # opencode resolves its project from PWD, not cwd.
        env = {**env, **opencode_engine.PM_ENV, "OPENCODE_CONFIG": str(pm_json),
               "PWD": os.getcwd()}
    else:  # codex
        argv = ["codex", "-c", _codex_hook_layer(harness_spec),
                harness.load_persona(PLUGIN_ROOT, ROLE)]
    return argv, env, remove


def _shown(argv: list[str]) -> list[str]:
    return [a if len(a) <= _SHOWN else f"{a[:_SHOWN]}…[{len(a)} chars]" for a in argv]


def cmd_pm(args):
    refuse_inside_worker("pm", group="", why="the PM session is opened by a person, not by "
                                              "work it would supervise")
    root = company_root(args)
    name = engine_verb.pick_engine(args.engine)
    ignored = [f for f in ("harness.yaml", "providers.yaml", "staffing.yaml")
               if (root / "config" / f).exists()]
    if ignored:
        print(f"note: the PM launch does not read this repo's .company/config "
              f"({', '.join(ignored)}): it uses the plugin's and the machine's.",
              file=sys.stderr)
    argv, env, remove = build(name, root)
    if args.dry_run:
        print(json.dumps({"engine": name, "argv": _shown(argv), "env_set": sorted(env),
                          "env_removed": sorted(remove)}, indent=2))
        return
    child = {k: v for k, v in os.environ.items() if k not in remove}
    child.update(env)
    try:
        os.execvpe(argv[0], argv, child)
    except FileNotFoundError:
        die(f"{argv[0]} is not on PATH: install it (see `company engine status`).", 1)


def register(subparsers):
    pm = subparsers.add_parser("pm", help="open the PM session in the machine's agent engine")
    pm.add_argument("--engine", choices=("claude", "opencode", "codex", "agy"),
                    help="default: the machine's engine, else the plugin's default")
    pm.add_argument("--dry-run", action="store_true",
                    help="print the argv and the names of the env vars set; run nothing")
    pm.add_argument("--root")
    pm.set_defaults(fn=cmd_pm)
