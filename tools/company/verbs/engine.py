"""`company engine status|check`: whether the engine the PM would run in can
launch, what guards it, and where its prompts go. No model call, no login, and
no credential is ever echoed (a key is reported as set yes/no).

The engine is --engine, else the machine's (machine.yaml), else the plugin
harness.yaml's default. It reports the PM's view, so like `company pm` it reads
the plugin's harness.yaml and the machine's providers.yaml, never the repo's:
no binary a repo names is run. Only eligibility is about the repo. The
protection facts are the ones docs/terminal-app/ENGINES.md states.
"""

from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "install"))

from cliutil import company_root, die, emit
from eventlog import EventLog
import engines
from engines import opencode as opencode_engine
import gatesig
import harnesses
import machine
import providers
import sandboxrun
import services
import staffing
import worker

PLUGIN_ROOT = staffing.PLUGIN_CONFIG.parent
PM_ROLE = "company-pm"


def plugin_harnesses() -> dict:
    """The plugin's own harness.yaml: a repo's copy is not read."""
    return staffing.load_config(PLUGIN_ROOT, "harness.yaml")


def plugin_harness(name: str) -> dict:
    return {**(plugin_harnesses().get("harnesses") or {}).get(name, {}), "_name": name}


def pm_provider() -> dict:
    """The provider the PM talks to: routed by the machine's providers.yaml,
    else the plugin's, so a repo can't route or redirect it."""
    return opencode_engine.machine_provider(PLUGIN_ROOT, machine.home())


def pick_engine(explicit) -> str:
    """--engine, else the machine's engine, else the plugin harness.yaml's default."""
    try:
        name = explicit or machine.load().get("engine") or plugin_harnesses().get("default")
    except machine.MachineError as exc:
        die(str(exc), 2)
    if name not in engines.ENGINES:
        die(f"engine {name!r} is not one of {', '.join(engines.ENGINES)}", 2)
    return name


def _consent_date(root: Path, name: str) -> str | None:
    events = gatesig.trusted_events(EventLog(root).read(), gatesig.load_key(root))
    mine = [ev for ev in events if ev.get("event") == "FREE_TIER_CONSENT"
            and (ev.get("data") or {}).get("provider") == name]
    return str(mine[-1].get("ts") or "")[:10] if mine else None


def _eligibility(spec: dict, root: Path | None) -> str:
    if spec["_name"] == providers.NATIVE:
        return "native login: no provider eligibility check"
    if root is None:
        return "no company repo here: eligibility is checked per repo"
    if spec.get("free_tier"):
        try:
            providers.check_eligibility(spec, root)
        except providers.ProviderIneligible:
            return "free-tier consent for this repo: not given: run `company consent free-tier`"
        return f"free-tier consent for this repo: given {_consent_date(root, spec['_name'])}"
    try:
        classification = providers.project_classification(root)
    except providers.ProviderError as exc:
        return f"{exc}: the PM will refuse to launch"
    ceiling = spec["max_classification"]
    verdict = ("ok" if providers.LEVELS.index(classification) <= providers.LEVELS.index(ceiling)
               else "ABOVE the ceiling: the PM will refuse to launch")
    return f"classification {classification} versus provider ceiling {ceiling}: {verdict}"


def _gateway(cfg_machine: dict) -> dict | None:
    url = (cfg_machine.get("freellmapi") or {}).get("url")
    if not url:
        return None
    import freellmapi
    try:
        key = machine.credentials().get(freellmapi.KEY_NAME, "")
    except machine.MachineError as exc:
        return {"url": url, "ok": False, "error": str(exc)}
    health = services.health(url, key)
    return {"url": url, "ok": health["ok"], "error": health["error"],
            "models": len(health["models"])}


def _network_confined(name: str, harness_spec: dict, spec: dict, platform) -> bool | None:
    """Whether a worker's sandbox keeps it off the network: what company-os's
    own wrapper really enforces for this provider where it wraps the engine
    (`outer_sandbox`), else the engine's own sandbox as ENGINES.md states it."""
    if harness_spec.get("outer_sandbox"):
        network, ports = worker._provider_network(spec.get("base_url"))
        policy = sandboxrun.Policy(writable=(), deny_write=(), deny_read=(), network=network,
                                   loopback_ports=ports)
        return sandboxrun.describe(policy)["network_confined"]
    return engines.NETWORK_CONFINED[name].get(platform) if platform else None


def gather(args) -> dict:
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            root = company_root(args)
    except SystemExit:
        root = None  # not in a repo: the machine-level facts still hold
    name = pick_engine(getattr(args, "engine", None))
    try:
        row = harnesses.report(plugin_harnesses())["harnesses"].get(name) or {}
        mach = machine.load()
        spec = pm_provider()
        key_set = bool(providers.secrets(spec)) if spec.get("auth") == "env" else None
    except (machine.MachineError, providers.ProviderError) as exc:
        die(str(exc), 2)
    try:
        platform = engines.platform_name()
    except RuntimeError:
        platform = None
    ack = mach.get("terms_ack") or {}
    return {
        "engine": name,
        "binary": row.get("binary"),
        "version": row.get("version"),
        "launchable": bool(row.get("launchable")),
        "reasons": row.get("reasons") or ["not in harness.yaml"],
        "guards": row.get("guards"),
        "sandbox": {"mode": sandboxrun.mode(), "platform": platform,
                    "network_confined": _network_confined(
                        name, plugin_harness(name), spec, platform)},
        "provider": {"name": spec["_name"], "trust": spec.get("trust") or "first_party",
                     "key_set": key_set},
        "terms_ack": {"date": ack.get("date"), "license_name": ack.get("license_name")},
        "freellmapi": _gateway(mach),
        "eligibility": _eligibility(spec, root),
    }


def _yes_no(value) -> str:
    return "n/a" if value is None else "yes" if value else "no"


def render(status: dict) -> str:
    sb, prov, ack, gw = (status[k] for k in ("sandbox", "provider", "terms_ack", "freellmapi"))
    lines = [
        f"engine:      {status['engine']}",
        f"binary:      {status['binary'] or 'not found'}"
        + (f" ({status['version']})" if status["version"] else ""),
        f"launchable:  {_yes_no(status['launchable'])}"
        + "".join(f"\n  - {r}" for r in status["reasons"] if not status["launchable"]),
        f"guards:      {status['guards'] or 'none'}",
        f"sandbox:     {sb['mode']}, network confined: {_yes_no(sb['network_confined'])}",
        f"provider:    {prov['name']} ({prov['trust']}), key set: {_yes_no(prov['key_set'])}",
        f"terms:       " + (f"acknowledged {ack['date']} ({ack['license_name']})"
                            if ack["date"] else "not acknowledged"),
    ]
    if gw:
        lines.append(f"FreeLLMAPI:  {gw['url']} "
                     + (f"healthy, {gw['models']} models" if gw["ok"] else f"DOWN: {gw['error']}"))
    lines.append(f"eligibility: {status['eligibility']}")
    return "\n".join(lines) + "\n"


def cmd_engine_status(args):
    status = gather(args)
    if args.json:
        emit(status)
    sys.stdout.write(render(status))


def cmd_engine_check(args):
    status = gather(args)
    sys.stdout.write(render(status))
    raise SystemExit(0 if status["launchable"] else 1)


def register(subparsers):
    engine = subparsers.add_parser(
        "engine", help="which agent engine the PM runs in and what protects it")
    sub = engine.add_subparsers(dest="engine_cmd", required=True)
    for name, fn, extra in (
            ("status", cmd_engine_status, "report; exit 0"),
            ("check", cmd_engine_check, "the same report; exit 1 if the engine cannot launch a worker")):
        p = sub.add_parser(name, help=extra)
        p.add_argument("--engine", choices=engines.ENGINES,
                       help="default: the machine's engine, else the plugin's default")
        if name == "status":
            p.add_argument("--json", action="store_true")
        p.set_defaults(fn=fn)
