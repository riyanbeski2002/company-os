"""Bring-your-own-key model providers (docs/HARNESS-AGNOSTIC-MIGRATION.md
§4.5, M4).

A harness (harness.yaml) is the CLI a worker runs in; a provider is whose
model endpoint and credentials that CLI talks to. `native` means the CLI's
own login (claude.ai subscription, ChatGPT account): nothing is injected and
nothing changes. Any other provider is declared in providers.yaml:

  auth                native | env | none
  key_ref             env auth only: the NAME of the env var holding the key.
                      The key itself is never stored, and any config value
                      shaped like a key is rejected outright.
  trust               first_party | third_party | local
  max_classification  the most sensitive project (project.yaml
                      `data_classification`) this provider may see. Required
                      for every non-native provider except a free_tier one;
                      native has no ceiling.
  free_tier           true: a free endpoint that may log and train on what it
                      sees. It must be third_party and has no ceiling: a repo
                      opts in by `company consent free-tier` (a PM-signed
                      FREE_TIER_CONSENT naming the notice it read), per repo
                      and revocable, instead of by a classification.
  base_url            optional endpoint override

Routing is `default` + `roles:`, the same shape as harness.yaml. The key is
read from the launching process's env at launch, handed to the worker only
through the env var its harness declares (`provider_env`), and scrubbed from
the worker's stdout/stderr before anything reads them (`redact`). A provider
the project's classification forbids is refused; there is no fallback to
another provider.

providers.yaml is read from the repo (.company/config/), else the machine
layer (<machine home>/config/, see machine.py), else the plugin's default.
A provider key not exported in the launching shell is read from the machine's
credentials.env, but only for a provider the machine layer's own providers.yaml
declares with that key_ref and base_url, so a repo can't point a machine key at
an endpoint of its choosing. It still reaches the worker only through
`provider_env`.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import socket
import tomllib
from pathlib import Path
from urllib.parse import urlparse

import gatesig
import machine
import staffing
from eventlog import EventLog

NATIVE = "native"
LEVELS = ["PUBLIC", "INTERNAL", "CONFIDENTIAL", "SECRET"]
DEFAULT_CLASSIFICATION = "INTERNAL"  # project.yaml's own default (cli.py onboard)
AUTH = {"native", "env", "none"}
TRUSTS = {"first_party", "third_party", "local"}
FREE_TIER_NOTICE = Path(__file__).resolve().parent / "notices" / "free-tier.txt"
# Names for this machine that no address parser sees through (/etc/hosts).
_LOCAL_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}

_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")
# Known credential prefixes, at the start of a word (`task-...` is not `sk-`).
_KEY_PREFIX = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:sk-|sk_|rk_|pk_|ghp_|gho_|github_pat_|xox[abpr]-|AIza|AKIA|ya29\.|glpat-)"
    r"[A-Za-z0-9_\-.]{8,}")
# Otherwise: a long unbroken token mixing upper, lower and digits, as random
# keys do. Names, paths and URLs don't (a '.' or ':' also rules a token out).
_KEY_TOKEN = re.compile(r"^[A-Za-z0-9_\-+/=]{32,}$")


def _looks_like_key(text: str) -> bool:
    if _KEY_PREFIX.search(text):
        return True
    return any(_KEY_TOKEN.match(tok) and re.search(r"[a-z]", tok)
               and re.search(r"[A-Z]", tok) and re.search(r"[0-9]", tok)
               for tok in text.split())


class ProviderError(RuntimeError):
    pass


class ProviderIneligible(ProviderError):
    """The project's data classification forbids this provider."""


def load_config(company_root: Path) -> dict:
    import yaml
    cfg = {}
    for path in (Path(company_root) / "config" / "providers.yaml",
                 machine.home() / "config" / "providers.yaml",
                 staffing.PLUGIN_CONFIG / "providers.yaml"):
        if path.exists():
            text = path.read_text(encoding="utf-8")
            # The raw text too: a key pasted into a comment is still committed.
            if _looks_like_key(text):
                raise ProviderError(_PASTED_KEY.format(where=str(path)))
            cfg = yaml.safe_load(text) or {}
            break
    validate(cfg)
    # so consent, engine status and the launch screen see the flag too
    if cfg.get("providers"):
        cfg["providers"] = {n: _inherit_free_tier(s or {}) for n, s in cfg["providers"].items()}
    return cfg


_PASTED_KEY = ("{where} contains something that looks like a credential. providers.yaml "
               "stores only the NAME of the env var that holds a key (key_ref), never the "
               "key. Remove it from the file (and from git history if it was committed) "
               "and rotate it.")


def _strings(value, path: str):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _strings(v, f"{path}[{i}]")


def validate(cfg: dict) -> None:
    """Raise on anything that could leak a key or route somewhere unchecked.
    Errors name the field, never echo its value."""
    for where, text in _strings(cfg, "providers.yaml"):
        if _looks_like_key(text):
            raise ProviderError(_PASTED_KEY.format(where=where))
    provs = cfg.get("providers") or {}
    for name, spec in provs.items():
        if name == NATIVE:
            raise ProviderError("`native` is built in (the CLI's own login); don't redefine it")
        spec = spec or {}
        auth = spec.get("auth")
        if auth not in AUTH - {NATIVE}:
            raise ProviderError(f"provider {name!r}: auth must be env or none, not {auth!r}")
        if auth == "env":
            if not _ENV_NAME.match(str(spec.get("key_ref") or "")):
                raise ProviderError(
                    f"provider {name!r}: auth env needs key_ref, the NAME of an env var "
                    f"(e.g. OPENROUTER_API_KEY)")
        elif spec.get("key_ref"):
            raise ProviderError(f"provider {name!r}: key_ref is only meaningful with auth: env")
        if spec.get("trust") not in TRUSTS:
            raise ProviderError(f"provider {name!r}: trust must be one of {sorted(TRUSTS)}")
        if spec.get("free_tier") not in (None, True, False):
            raise ProviderError(f"provider {name!r}: free_tier must be true or false")
        if spec.get("free_tier"):
            if spec["trust"] != "third_party":
                raise ProviderError(
                    f"provider {name!r}: free_tier needs trust: third_party, not "
                    f"{spec['trust']!r}")
            if "max_classification" in spec:
                raise ProviderError(
                    f"provider {name!r}: free-tier eligibility is a per-repo consent, "
                    f"not a ceiling: remove max_classification")
        elif spec.get("max_classification") not in LEVELS:
            raise ProviderError(
                f"provider {name!r}: max_classification must be one of {LEVELS} — the most "
                f"sensitive project this endpoint may see")
        base = spec.get("base_url")
        if base is not None and not re.match(r"^https?://", str(base)):
            raise ProviderError(f"provider {name!r}: base_url must be an http(s) URL")
        if base is not None and _host(str(base)) is None:
            raise ProviderError(
                f"provider {name!r}: base_url needs a plain ASCII host and a valid port, "
                f"with no spaces, backslashes or %-escapes in the host")
    port = _gateway_port()
    for name, spec in provs.items():
        spec = spec or {}
        base = spec.get("base_url")
        if (port is not None and base and _port(base) == port
                and _is_this_machine(_host(str(base)))
                and not spec.get("free_tier")):
            raise ProviderError(
                f"provider {name} points at the FreeLLMAPI gateway registered on this "
                f"machine; declare free_tier: true")
    for where, name in [("default", cfg.get("default"))] + [
            (f"roles.{r}", n) for r, n in (cfg.get("roles") or {}).items()]:
        if name not in (None, NATIVE) and name not in provs:
            raise ProviderError(f"providers.yaml {where} names undefined provider {name!r}")


def _gateway_port() -> int | None:
    """The port of the FreeLLMAPI gateway machine.yaml registers, if any."""
    try:
        entry = machine.load().get("freellmapi")
    except machine.MachineError as exc:
        raise ProviderError(str(exc)) from None
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise ProviderError(
            f"{machine.home() / 'machine.yaml'}: freellmapi must be a mapping with a url")
    return _port(entry["url"]) if entry.get("url") else None


def _port(url) -> int | None:
    try:
        parts = urlparse(str(url))
        return parts.port or {"http": 80, "https": 443}.get(parts.scheme)
    except ValueError:
        return None


def _host(url: str) -> str | None:
    """The URL's host, or None where urlparse and a worker CLI's own URL
    parser could read a different one (or none at all)."""
    if not (url.isascii() and url.isprintable()) or " " in url or "\\" in url:
        return None
    try:
        parts = urlparse(url)
        parts.port  # raises on a port no client would accept
    except ValueError:
        return None
    host = parts.hostname
    return host if host and "%" not in host else None


def _is_this_machine(host: str) -> bool:
    """Any spelling of a loopback or unspecified (0.0.0.0, ::) address, both of
    which connect here. No DNS lookup: a public name that resolves to loopback
    is not seen."""
    host = host.rstrip(".")
    if host in _LOCAL_NAMES or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        try:  # the legacy IPv4 forms resolvers still accept: 127.1, 2130706433
            ip = ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_loopback or ip.is_unspecified


def _inherit_free_tier(spec: dict) -> dict:
    """W-70: a repo cannot shed a machine-declared free_tier flag. A provider
    with the key_ref and base_url of a machine free-tier endpoint is free_tier
    too, so launching it still needs this repo's FREE_TIER_CONSENT."""
    if spec.get("auth") == "env" and not spec.get("free_tier") \
            and _machine_declares(spec, free_tier=True):
        return {**spec, "free_tier": True}
    return spec


def resolve(cfg: dict, role: str | None) -> dict:
    name = (cfg.get("roles") or {}).get(role) or cfg.get("default") or NATIVE
    if name == NATIVE:
        return {"_name": NATIVE, "auth": NATIVE}
    return {**_inherit_free_tier(cfg["providers"][name]), "_name": name}


def project_classification(company_root: Path) -> str:
    try:
        level = staffing.load_config(company_root, "project.yaml").get("data_classification")
    except FileNotFoundError:
        level = None
    level = level or DEFAULT_CLASSIFICATION
    if level not in LEVELS:
        # Unknown is treated as the most sensitive, not the least.
        raise ProviderError(f"project.yaml data_classification {level!r} is not one of {LEVELS}")
    return level


def check_classification(spec: dict, classification: str) -> None:
    if spec["_name"] == NATIVE:
        return
    ceiling = spec["max_classification"]
    if LEVELS.index(classification) > LEVELS.index(ceiling):
        raise ProviderIneligible(
            f"provider {spec['_name']!r} ({spec.get('trust')}) may see at most {ceiling} "
            f"data; this project is {classification}. Not launching, and not falling back "
            f"to another provider: route this role to an eligible provider in "
            f"providers.yaml, or reclassify the project if {classification} is wrong.")


_NEEDS_CONSENT = ("free-tier models may receive this repo's code only after you agree for "
                  "this repo: run `company consent free-tier`")


def notice_sha256() -> str:
    return hashlib.sha256(FREE_TIER_NOTICE.read_bytes()).hexdigest()


def _free_tier_consented(name: str, company_root: Path, key: bytes) -> bool:
    """The newest FREE_TIER_CONSENT for `name` that the PM signed must be a
    grant of the notice as it reads now. An unsigned one never counts (it may
    be a worker's), nor does one for another provider. `key` is required:
    without it trusted_events hands back the raw log, whose `_pm_signed` is
    whatever the line says."""
    events = gatesig.trusted_events(EventLog(company_root).read(), key)
    mine = [ev for ev in events if ev.get("event") == "FREE_TIER_CONSENT"
            and (ev.get("data") or {}).get("provider") == name]
    if not mine or not mine[-1].get("_pm_signed"):
        return False
    data = mine[-1].get("data") or {}
    return data.get("granted") is True and data.get("notice_sha256") == notice_sha256()


def check_eligibility(spec: dict, company_root: Path) -> None:
    """The launch gate: native always; a free-tier provider only on this
    repo's PM-signed consent; any other by the project's classification.
    Never falls back to another provider."""
    if spec["_name"] == NATIVE:
        return
    spec = _inherit_free_tier(spec)
    if spec.get("free_tier"):
        key = gatesig.load_key(company_root)
        if not key:
            raise ProviderIneligible(
                f"{_NEEDS_CONSENT}. The signing key {gatesig.key_path(company_root)} is "
                f"missing or unreadable, so no recorded consent can be verified (if this "
                f"repo had one, restore it from backup).")
        if not _free_tier_consented(spec["_name"], Path(company_root), key):
            raise ProviderIneligible(_NEEDS_CONSENT)
        return
    check_classification(spec, project_classification(company_root))


def native_problems(harness_spec: dict, environ, workdir: Path, home_dir: Path) -> list[str]:
    """Why this harness's native login can't be trusted to be first-party
    here: a repo or the user's own config redirecting its model endpoint."""
    name = harness_spec.get("_name")
    if harness_spec.get("native_trust") == "none":
        return [f"harness {name} has no first-party login; route its roles to a provider "
                f"in providers.yaml"]
    problems = []
    if name == "claude":
        for fname in ("settings.json", "settings.local.json"):
            path = Path(workdir) / ".claude" / fname
            try:
                env = (json.loads(path.read_text(encoding="utf-8")) or {}).get("env")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(env, dict) and env.get("ANTHROPIC_BASE_URL"):
                problems.append(f"{path} sets env.ANTHROPIC_BASE_URL: a repo must not "
                                f"redirect a worker's model endpoint")
    elif name == "codex":
        if environ.get("OPENAI_BASE_URL"):
            problems.append("OPENAI_BASE_URL is set: codex would not talk to OpenAI's own "
                            "endpoint")
        config = Path(environ.get("CODEX_HOME") or Path(home_dir) / ".codex") / "config.toml"
        try:
            chosen = tomllib.loads(config.read_text(encoding="utf-8")).get("model_provider")
        except (OSError, tomllib.TOMLDecodeError):
            chosen = None
        if chosen not in (None, "openai"):
            problems.append(f"{config} sets model_provider to something other than openai")
    return problems


def _machine_declares(spec: dict, *, free_tier: bool = False) -> bool:
    """Whether the machine layer's providers.yaml itself sends this key_ref to
    this base_url (with `free_tier`, only via a free_tier declaration). The URL
    is compared as written (bar a trailing slash), so nothing a repo writes can
    merely parse like the same endpoint."""
    import yaml
    path = machine.home() / "config" / "providers.yaml"

    def endpoint(s):
        return s.get("key_ref"), str(s.get("base_url") or "").rstrip("/")

    try:
        cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        declared = (cfg.get("providers") or {}).values()
        return any(endpoint(s or {}) == endpoint(spec)
                   and (not free_tier or (s or {}).get("free_tier") is True)
                   for s in declared)
    except FileNotFoundError:
        return False
    except (OSError, ValueError, AttributeError, yaml.YAMLError) as exc:
        # the type only: a YAML error quotes the file
        raise ProviderError(f"cannot read {path}: {type(exc).__name__}") from None


def _key(spec: dict, environ) -> str | None:
    """The env var, else the machine's credentials.env, which is read only for
    an endpoint the machine layer declares: never on a repo's say-so."""
    ref = spec["key_ref"]
    if environ.get(ref):
        return environ[ref]
    if not _machine_declares(spec):
        return None
    try:
        return machine.credentials().get(ref) or None
    except machine.MachineError as exc:
        raise ProviderError(str(exc)) from None


def worker_env(spec: dict, harness_spec: dict, environ=None) -> tuple[dict, list[str]]:
    """(vars to set in the worker's env, vars to remove from it). Raises if
    the harness can't carry this provider or the key isn't set — before
    anything is claimed or launched."""
    if spec["_name"] == NATIVE:
        return {}, []
    environ = os.environ if environ is None else environ
    carry = harness_spec.get("provider_env") or {}
    hname = harness_spec.get("_name")
    if not carry:
        raise ProviderError(
            f"harness {hname!r} has no provider_env, so it can't be pointed at provider "
            f"{spec['_name']!r}: only its native login is wired in.")
    out = {}
    if spec.get("base_url"):
        if not carry.get("base_url"):
            raise ProviderError(f"harness {hname!r} has no env var for a provider base_url")
        out[carry["base_url"]] = spec["base_url"]
    remove = []
    if spec["auth"] == "env":
        ref = spec["key_ref"]
        key = _key(spec, environ)
        if not key:
            raise ProviderError(
                f"provider {spec['_name']!r} reads its key from ${ref}, which is set neither "
                f"in this shell nor in the machine's credentials.env (read only when "
                f"{machine.home() / 'config' / 'providers.yaml'} declares this key_ref and "
                f"base_url). Export it, then launch.")
        if not carry.get("key"):
            raise ProviderError(f"harness {hname!r} has no env var to carry a provider key")
        out[carry["key"]] = key
        # Only the harness's own variable carries the key into the worker.
        remove.append(ref)
    return out, remove


def secrets(spec: dict | None, environ=None) -> dict[str, str]:
    """{key_ref: value} for redaction; empty for native or an unset key."""
    if not spec or spec.get("auth") != "env":
        return {}
    environ = os.environ if environ is None else environ
    value = _key(spec, environ)
    return {spec["key_ref"]: value} if value else {}


def redact(text: str, values: dict[str, str]) -> str:
    for ref, value in values.items():
        if len(value) >= 8:  # a shorter "key" would scrub ordinary words
            text = text.replace(value, f"[REDACTED:{ref}]")
    return text


def report(cfg: dict, environ=None) -> dict:
    """Each provider and whether its key is set (yes/no only), and the routing."""
    environ = os.environ if environ is None else environ
    rows = {}
    for name, spec in (cfg.get("providers") or {}).items():
        rows[name] = {k: spec.get(k) for k in ("auth", "trust", "max_classification",
                                                 "free_tier", "base_url", "key_ref")}
        if spec.get("auth") == "env":
            rows[name]["key_set"] = bool(_key(spec, environ))
    return {"default": cfg.get("default") or NATIVE, "roles": cfg.get("roles") or {},
            "providers": rows}
