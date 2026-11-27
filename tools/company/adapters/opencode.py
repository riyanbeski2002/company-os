"""`opencode run --standalone --format json`: newline-delimited JSON events on stdout.

Event shapes are the ones docs/terminal-app/opencode-probe-results.json
recorded live on opencode 2.2.2 (P4, P5): `step_start`, `text`, `tool_use`,
`step_finish` (per-step `tokens`) and `error`. The `error` shape is the one
tools/probes/opencode_probe.py reads: `error` is a string, or an object with
`name` and `data.message`.

Beyond the normalized result (adapters/__init__.py) this adds two fields:

  denials   one {tool, target, message} per tool call a permission rule
            refused, so the launcher can audit what config/opencode_config.py
            blocked (opencode's denials never pass through hooks/policy.py)
  error     the provider's own words from the first error event, or None

A provider or rate-limit failure is the gateway's, not the task's: it sets
`terminal_reason` to `provider_error` (provider.no-route, provider.quota,
HTTP 503 "high demand") or `rate_limit` (HTTP 429) so the caller can retry
or fall back instead of marking the task failed.
"""

from __future__ import annotations

import json
import re

PROVIDER_ERROR = "provider_error"
RATE_LIMIT = "rate_limit"

_RATE_LIMIT = re.compile(r"\b429\b|rate.?limit|too many requests", re.IGNORECASE)
_PROVIDER = re.compile(r"provider\.no-route|provider\.quota|\b503\b|high demand|"
                       r"overloaded|service unavailable", re.IGNORECASE)
_TARGET_KEYS = ("path", "filePath", "file_path", "command", "pattern", "url")


def _error_message(event: dict) -> str:
    err = event.get("error")
    if isinstance(err, dict):
        data = err.get("data") if isinstance(err.get("data"), dict) else {}
        message = data.get("message") or err.get("message")
        err = f"{err['name']}: {message}" if err.get("name") and message else message or err.get("name")
    err = err or event.get("message")
    return err if isinstance(err, str) else json.dumps(event)[:300]


def _classify(text: str) -> str | None:
    if _RATE_LIMIT.search(text):
        return RATE_LIMIT
    if _PROVIDER.search(text):
        return PROVIDER_ERROR
    return None


def _denial(part: dict) -> dict | None:
    state = part.get("state") or {}
    message = state.get("error")
    if state.get("status") != "error" or not str(message).startswith("Permission denied"):
        return None
    given = state.get("input") or {}
    target = next((given[k] for k in _TARGET_KEYS if given.get(k)), None)
    return {"tool": part.get("tool"), "target": target, "message": message}


def _structured(text: str) -> dict | None:
    """The reply's JSON object from its first `{` on. raw_decode, not loads:
    a fenced reply leaves a closing fence after the object."""
    start = text.find("{")
    if start == -1:
        return None
    try:
        parsed, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def parse(raw: str, exit_code: int | None) -> dict:
    session_id = None
    texts: list[str] = []
    denials: list[dict] = []
    errors: list[str] = []
    usage = {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0}

    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue  # a non-JSON stray line is not fatal to the rest
        if not isinstance(event, dict):
            continue

        session_id = session_id or event.get("sessionID")
        part = event.get("part") or {}
        etype = event.get("type")
        if etype == "text":
            texts.append(part.get("text") or "")
        elif etype == "tool_use":
            denial = _denial(part)
            if denial:
                denials.append(denial)
        elif etype == "step_finish":
            tokens = part.get("tokens") or {}
            cache = tokens.get("cache") or {}
            # opencode's input already excludes its cache reads, as Claude's does.
            usage["input"] += tokens.get("input") or 0
            usage["output"] += (tokens.get("output") or 0) + (tokens.get("reasoning") or 0)
            usage["cache_read"] += cache.get("read") or 0
            usage["cache_creation"] += cache.get("write") or 0
        elif etype == "error":
            errors.append(_error_message(event))

    is_error = exit_code not in (0, None) or bool(errors)
    message = errors[0] if errors else None
    terminal_reason = None
    if is_error:
        # A run that failed without an error event may still say why in its output.
        terminal_reason = _classify(message or raw[-2000:]) or ("error" if errors else None)

    agent_text = "".join(texts)
    return {
        "session_id": session_id,
        "is_error": is_error,
        "terminal_reason": terminal_reason,
        "structured_output": _structured(agent_text) or (_structured(texts[-1]) if texts else None),
        "text": agent_text or None,
        "cost_usd": None,  # opencode's own `cost` is 0 on a gateway; never a billing figure
        "num_turns": None,
        "usage": {
            "input_tokens": usage["input"],
            "output_tokens": usage["output"],
            "cache_read_input_tokens": usage["cache_read"],
            "cache_creation_input_tokens": usage["cache_creation"],
        },
        "denials": denials,
        "error": message,
    }
