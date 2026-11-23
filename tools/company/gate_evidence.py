"""What a gate PASS must cite (ESC-022).

A pass is an assertion of fact, and the launcher signs whatever the gate's
structured output says. A pass that cites nothing a reader could re-check is
not a verdict: record_verdicts turns it into GATE_NO_VERDICT, never a *_FAILED
(that would lock the commit against its own re-review).
"""

import re

CITATION = re.compile(r"[\w./-]+\.\w+:\d+")               # tools/x.py:12
EXIT_CODE = re.compile(r"\bexit(?: code)?\s*[:=]?\s*\d+")  # "exit 0", "exit code: 1"


def _cites(findings, *patterns) -> bool:
    return any(isinstance(f, str) and any(p.search(f) for p in patterns) for f in findings)


def pass_problem(role: str, verdict: dict) -> str | None:
    """Why this verdict's pass lacks evidence, or None when it has enough.
    `verdict` is {verdict, findings, criteria_met} as gatesig.structured_verdicts
    returns it. A fail never needs evidence."""
    if verdict.get("verdict") != "pass":
        return None
    findings = verdict.get("findings") or []
    if role in ("code-reviewer", "security-reviewer"):
        if not _cites(findings, CITATION):
            return "no finding cites a path:line"
    elif role == "qa-engineer":
        if not verdict.get("criteria_met"):
            return "no criteria_met listed"
        if not _cites(findings, CITATION, EXIT_CODE):
            return "no finding cites a path:line or a command with its exit code"
    return None
