# company-os: routing catalog

An organisational layer over coding agents: CEO request -> PM -> isolated workers ->
review -> integration. Python CLI (`company`), agent prompts, skills, hooks, config.
This file routes; it holds no rules.

## Authority (what wins when files disagree)
1. Code, tests and `config/*.yaml` on `main`.
2. `.company/events/*.jsonl`: task state. Append-only; never hand-edit. `.company/tasks/*.json` is a view.
3. `docs/MASTER-TRACKER.md`: the human tracker (Work register first). Update in the same commit as the work.
4. `.company/decisions/` and `.company/escalations/`: decided history.
5. Everything else in `docs/` is a plan or history. Read its status in `docs/CONTEXT.md` first.

## Where to go for task X
| Task | Read first | Then |
|---|---|---|
| Change the CLI or a verb | `tools/company/CONTEXT.md` | its test in `tests/` |
| Change an agent prompt | `agents/company-pm.md` (roster: `docs/AGENT-ROSTER.md`) | `tests/test_agents.py` |
| Add or change a skill | `skills/capability-curator/SKILL.md` | `tests/test_skills.py` |
| Change a gate, budget, authority or staffing rule | `config/CONTEXT.md` | `config/quality-gates.yaml` |
| Change a hook or guard | `hooks/CONTEXT.md` | `hooks/hooks.json` |
| Engines, harnesses, providers | `docs/HARNESS-AGNOSTIC-MIGRATION.md` | `docs/terminal-app/ENGINES.md` |
| Terminal app (TUI) | `docs/terminal-app/BUILD-PLAN.md` | `tools/company/tui/` |
| Web command center | `docs/command-center/WEB-API.md` | `tools/company/webcc/` |
| Installer | `install.sh` | `tools/install/CONTEXT.md` |
| Run or write tests | `tests/CONTEXT.md` | `tools/test.sh` |
| Find open work | `docs/MASTER-TRACKER.md` | `company status` |
| Find a doc | `docs/CONTEXT.md` | |
| Why it exists, known limits | `NORTH_STAR.md` | `KNOWN_GAPS.md`, `KNOWN_ISSUES.md` |

## Shelves
- `agents/`, `skills/`, `config/`, `hooks/`: factory. Symlinked from `~/.claude`.
- `tools/company/`: the CLI. `tools/install/`, `tools/probes/`: setup and probes.
- `tests/`: one `test_<module>.py` per module. `fixtures/expense-demo/`: scratch demo repo.

## Do not
- Move or rename `agents/`, `skills/`, `config/*.yaml`, `hooks/*.py`, `tools/company/**`.
  Code, tests and installed symlinks cite them by path.
- Move any doc named in the table above. Code cites it.
- Hand-edit `.company/events/*.jsonl` or `.company/tasks/*.json`.
- Put secrets in a worktree. Workers do not commit with `--no-verify`.

## Verify
`tools/test.sh` (the pre-commit and integrate check). `company doctor` checks this file.

## Breaks from ICM defaults
Code and factory rules share folders (a codebase, not a workspace). Only `docs/`,
`tools/company/`, `config/`, `hooks/`, `tests/` and `tools/install/` have a context catalog.
