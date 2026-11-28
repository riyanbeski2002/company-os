"""The TUI's only door to Company OS: it runs the `company` CLI. Reads parse a
verb's JSON, action builders return {argv, confirm_text} and run nothing, and
execute() runs an argv the user confirmed. Stdlib only, no textual."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "cli.py"


class CLIError(Exception):
    """A read verb failed: its exit code and the last line it put on stderr."""

    def __init__(self, exit_code: int, message: str):
        self.exit_code = exit_code
        self.message = message
        super().__init__(f"company exited {exit_code}: {message}")


class CompanyCLI:
    def __init__(self, cwd, *, timeout=30, run=subprocess.run):
        self.cwd = cwd
        self.timeout = timeout
        self._run = run

    def _call(self, argv: list[str], timeout):
        # No stdin: a verb that prompts must not compete with the TUI for keys.
        return self._run([sys.executable, str(CLI), *argv], cwd=self.cwd,
                         capture_output=True, text=True, errors="replace",
                         stdin=subprocess.DEVNULL, timeout=timeout)

    # --- reads --------------------------------------------------------------

    def _read(self, *argv: str) -> dict:
        try:
            result = self._call(list(argv), self.timeout)
        except subprocess.TimeoutExpired:
            raise CLIError(124, f"`company {' '.join(argv)}` timed out "
                                f"after {self.timeout}s") from None
        except OSError as exc:
            raise CLIError(1, str(exc)) from None
        if result.returncode != 0:
            lines = result.stderr.strip().splitlines()
            raise CLIError(result.returncode, lines[-1] if lines else "")
        try:
            return json.loads(result.stdout)
        except ValueError:
            raise CLIError(result.returncode,
                           f"`company {' '.join(argv)}` did not print JSON") from None

    def status(self) -> dict:
        return self._read("status", "--json")

    def escalations(self, which: str = "open") -> dict:
        return self._read("escalate", "--list", which)

    def harnesses(self) -> dict:
        return self._read("harnesses")

    def engine(self) -> dict:
        return self._read("engine", "status", "--json")

    def costs(self) -> dict:
        return self._read("costs")

    def metrics(self) -> dict:
        return self._read("metrics", "--json")

    # --- actions ------------------------------------------------------------

    def _refusal(self) -> dict | None:
        """{refusal, holder} when another session holds the orchestrator lock.
        The CLI skips its own check for a caller with no session id (a plain
        terminal), so any holder counts as another session there."""
        holder = self._read("session", "list").get("orchestrator")
        if not holder or holder["actor"] == os.environ.get("CLAUDE_CODE_SESSION_ID"):
            return None
        return {"holder": holder["actor"],
                "refusal": f"not launching: {holder['actor']!r} is orchestrating this "
                           f"checkout from {holder.get('host', '?')}, last active "
                           f"{holder.get('age_s', '?')}s ago"}

    def resolve(self, esc_id: str, resolution: str) -> dict:
        return {"argv": ["resolve", esc_id, "--resolution", resolution],
                "confirm_text": f"Resolve {esc_id} with: {resolution}"}

    def run_task(self, task_id: str, role: str, why: str) -> dict:
        return self._refusal() or {
            "argv": ["run", task_id, "--role", role, "--detach", "--why", why],
            "confirm_text": f"Launch a detached {role} worker on {task_id} "
                            f"(spends tokens). Why: {why}"}

    def gate_group(self, group: str, role: str, why: str) -> dict:
        return self._refusal() or {
            "argv": ["gate-group", group, "--role", role, "--detach", "--why", why],
            "confirm_text": f"Launch a detached {role} gate on group {group} "
                            f"(spends tokens). Why: {why}"}

    def onboard(self) -> dict:
        return {"argv": ["onboard"],
                "confirm_text": f"Onboard {self.cwd}: init, detect, baseline (runs the "
                                "test suite) and doctor"}

    def execute(self, argv: list[str]) -> dict:
        """Run one action. No timeout: killing a verb halfway through a change
        is worse than waiting, and `onboard` runs the repo's whole test suite."""
        result = self._call(argv, None)
        return {"exit_code": result.returncode, "stdout": result.stdout,
                "stderr": result.stderr}
