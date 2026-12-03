"""The TUI's only door to Company OS: it runs the `company` CLI. Reads parse a
verb's JSON, action builders return {argv, confirm_text} and run nothing, and
execute() runs an argv the user confirmed. Stdlib only, no textual."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tui import recent

CLI = Path(__file__).resolve().parents[1] / "cli.py"


class CLIError(Exception):
    """A read verb failed: its exit code and the last line it put on stderr."""

    def __init__(self, exit_code: int, message: str):
        self.exit_code = exit_code
        self.message = message
        super().__init__(f"company exited {exit_code}: {message}")


class CompanyCLI:
    def __init__(self, cwd, *, timeout=30, run=subprocess.run, recents=None):
        self.cwd = cwd
        self.timeout = timeout
        self._run = run
        self.recents = recents or recent.Recents()
        self._env: dict = {}  # {"env": ...} for run() once a repo is chosen

    def use(self, path) -> None:
        """Switch every later child process to another repo: its folder as cwd
        and its .company/ as COMPANY_ROOT. The path is resolved and must be a
        directory; nothing changes otherwise."""
        folder = Path(path).resolve()
        if not folder.is_dir():
            raise NotADirectoryError(f"{folder} is not a directory")
        self.cwd = folder
        self._env = {"env": {**os.environ, "COMPANY_ROOT": str(folder / ".company")}}

    def _call(self, argv: list[str], timeout):
        # No stdin: a verb that prompts must not compete with the TUI for keys.
        return self._run([sys.executable, str(CLI), *argv], cwd=self.cwd,
                         **self._env, capture_output=True, text=True, errors="replace",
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
        return {"argv": ["onboard", "--keep-engine"],
                "confirm_text": f"Onboard {self.cwd}: init, detect, baseline (runs the "
                                "test suite) and doctor, the same as `install.sh --onboard`. "
                                "Then the unedited default providers.yaml and harness.yaml "
                                "that init copies are removed from .company/config/, so the "
                                "engine you chose at setup still applies; an edited copy is "
                                "kept."}

    def repo_root(self) -> Path | None:
        """The folder holding the initialised .company/ at the cwd or above."""
        return recent.repo_root(self.cwd)

    def start_pm(self) -> dict:
        """{argv, confirm_text} for `company pm` in the foreground, or {refusal}.
        The PM runs unsandboxed, so the argv is the CLI's own verb and nothing
        else: which engine, model and provider it uses is for `company pm` to
        decide from the plugin's and the machine's config, never from this repo.
        `pm --dry-run` first, so a refusal (no engine, not eligible, Gemini
        detect-only) is read here and shown, instead of going by on a terminal
        the app has given up."""
        if self.repo_root() is None:
            return {"refusal": f"{self.cwd} is not onboarded: press o first, then p."}
        engine = self.engine().get("engine") or "unknown"
        try:
            check = self._call(["pm", "--dry-run"], self.timeout)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return {"refusal": f"`company pm` cannot start: {exc or 'timed out'}"}
        if check.returncode != 0:
            lines = check.stderr.strip().splitlines()
            return {"refusal": f"`company pm` refused (exit {check.returncode}): "
                               f"{lines[-1] if lines else 'no reason given'}"}
        return {"argv": ["pm"],
                "confirm_text": f"Start the PM for {self.cwd} on engine {engine}. It takes over "
                                "this terminal until you exit it; the app then comes back and "
                                "refreshes (spends tokens)."}

    def attach(self, argv: list[str]) -> int:
        """Run a confirmed verb with the user's own terminal (stdin, stdout and
        stderr inherited), wait for it, and return its exit code. For a verb the
        user talks to; the app must be suspended around it."""
        return self._run([sys.executable, str(CLI), *argv], cwd=self.cwd,
                         **self._env).returncode

    def execute(self, argv: list[str]) -> dict:
        """Run one action. No timeout: killing a verb halfway through a change
        is worse than waiting, and `onboard` runs the repo's whole test suite."""
        result = self._call(argv, None)
        return {"exit_code": result.returncode, "stdout": result.stdout,
                "stderr": result.stderr}
