"""The TUI's only door to Company OS: it runs the `company` CLI. Reads parse a
verb's JSON, action builders return {argv, confirm_text} and run nothing, and
execute() runs an argv the user confirmed. Stdlib only, no textual.

One exception, and only a read: the Command Center's per-repo portfolio read
(read_repo) folds each repo's event log in this process through portfolio.py,
the same code `company portfolio` runs, because its cache (keyed by the log's
mtime and size) only pays off in a process that lives between refreshes."""

from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from tui import recent

CLI = Path(__file__).resolve().parents[1] / "cli.py"
_ESC_ID = re.compile(r"ESC-\d+")  # escalations.py's ids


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

    def _where(self, repo=None) -> dict:
        """cwd= and env= for a child process: the app's repo, or `repo`, which is
        then its folder as cwd and its .company/ as COMPANY_ROOT. Raises, so that
        nothing runs in the wrong repo, when `repo` has no .company/ to point at."""
        if repo is None:
            return {"cwd": self.cwd, **self._env}
        folder = Path(repo).resolve()
        if not (folder / ".company").is_dir():
            raise NotADirectoryError(f"{folder} has no .company/ to use as COMPANY_ROOT")
        return {"cwd": folder,
                "env": {**os.environ, "COMPANY_ROOT": str(folder / ".company")}}

    def _call(self, argv: list[str], timeout, repo=None):
        # No stdin: a verb that prompts must not compete with the TUI for keys.
        return self._run([sys.executable, str(CLI), *argv], **self._where(repo),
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

    # --- the portfolio (Command Center) ---------------------------------------

    def portfolio_entries(self) -> list[dict]:
        """The registry's repos as tui.recent.describe() entries, most recent
        first, each real folder once (a symlink or a second spelling of a path
        already listed is dropped)."""
        seen, entries = set(), []
        for entry in self.recents.entries():
            key = str(Path(entry["path"]).resolve())
            if key not in seen:
                seen.add(key)
                entries.append(entry)
        return entries

    def read_repo(self, entry: dict) -> dict:
        """{entry, summary, escalations} for one registry entry: portfolio.py's
        RepoSummary and the repo's open escalations. Read-only; never raises for
        a repo it cannot read (the summary's `error` says why), only for a
        portfolio module it cannot import."""
        # By name, here and not at the top: the callers that only run verbs never
        # load it, and the module is the data layer's (portfolio.py), a sibling.
        portfolio = importlib.import_module("portfolio")

        summary = portfolio.repo_summary(entry)
        escalations = []
        if summary["error"] is None:
            try:
                escalations = list(portfolio.digest(Path(entry["path"]) / ".company")
                                   ["escalations"])
            except (OSError, ValueError, KeyError, TypeError) as exc:
                summary = {**summary, "error": f"cannot read the event log: {exc}"}
        return {"entry": entry, "summary": summary, "escalations": escalations}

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

    def resolve(self, esc_id: str, resolution: str, repo=None) -> dict:
        """With `repo` (the Command Center's inbox, which spans repos) the action
        carries it: execute(argv, repo=action["repo"]) then runs in that repo
        instead of the app's. {refusal} when that repo cannot be addressed, or when
        `esc_id` is not an ESC-<n> id (one starting with '-' would parse as an
        option)."""
        if not _ESC_ID.fullmatch(esc_id):
            return {"refusal": f"not resolving {esc_id!r}: not an ESC-<n> escalation id"}
        action = {"argv": ["resolve", esc_id, "--resolution", resolution],
                  "confirm_text": f"Resolve {esc_id} with: {resolution}"}
        if repo is None:
            return action
        try:
            where = self._where(repo)
        except OSError as exc:
            return {"refusal": f"not resolving {esc_id}: {exc}"}
        return {**action, "repo": str(where["cwd"]),
                "confirm_text": f"Resolve {esc_id} in {where['cwd']} with: {resolution}"}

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

    def execute(self, argv: list[str], repo=None) -> dict:
        """Run one action, in the app's repo or in `repo`. No timeout: killing a
        verb halfway through a change is worse than waiting, and `onboard` runs
        the repo's whole test suite."""
        result = self._call(argv, None, repo)
        return {"exit_code": result.returncode, "stdout": result.stdout,
                "stderr": result.stderr}
