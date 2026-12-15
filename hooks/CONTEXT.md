# hooks: guards

Hooks the harness runs around a worker's tool calls and exit. Wired in `hooks.json`
for Claude Code; `guard.py` serves Codex and agy. This file routes; it holds no rules.

Job: map each guard to what it enforces and the test that covers it. Inputs: the
harness's tool payload on stdin; `COMPANY_*` env for the task. Check:
`tests/test_hook_guards.py`, `tests/test_policy.py`, then `tools/test.sh`.

| Hook | Event | Enforces | Tests |
|---|---|---|---|
| `guard_paths.py` | PreToolUse (Write, Edit, NotebookEdit, MultiEdit) | File ownership: writes only inside the task's owned globs. | `tests/test_hook_guards.py` |
| `protect_branches.py` | PreToolUse (Bash) | Irreversible or exfiltrating commands; protected branches; no `--no-verify`. | `tests/test_guards.py`, `tests/test_guard_hook_skip.py` |
| `guard_secrets.py` | PreToolUse (Read, Grep) | No worker reads a secret. | `tests/test_guard_secrets.py` |
| `emit_exit.py` | SessionEnd | A worker always leaves a terminal record. | `tests/test_emit_exit.py` |
| `guard.py` | PreToolUse for Codex and agy | The same three guards for harnesses other than Claude Code. | `tests/test_guard_shim.py` |
| `policy.py` | Imported by the above | Harness-neutral policy: ownership, secrets, commands. | `tests/test_policy.py` |

Contract for the neutral policy: `docs/HARNESS-AGNOSTIC-MIGRATION.md`. Hook paths are
cited by `hooks.json` and `.claude-plugin/plugin.json`; do not move them.
