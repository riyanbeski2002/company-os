# tools/company: the CLI

The `company` command and everything behind it. Entry: `cli.py` (dispatch), reached
through `bin/company`. This file routes; it holds no rules.

Job: find the module for a change. Inputs: the module and its `tests/test_<module>.py`
(naming rule in `tests/CONTEXT.md`). Check: `tools/test.sh`; `icmcheck.py` runs the
context-map check that `company doctor` reports.

## Sub-packages
| Path | Job | Contract doc | Tests |
|---|---|---|---|
| `verbs/` | One file per newer verb (`engine`, `pm`, `onboard`, `tick`, `web`, `tui`, `amend`, ...), wired from `cli.py`. | `docs/terminal-app/ENGINES.md` | `tests/test_verb_pm_engine.py`, `tests/test_tui_verb.py` |
| `adapters/` | Per-engine launch adapters (`claude`, `codex`, `opencode`, `agy`). | `docs/HARNESS-AGNOSTIC-MIGRATION.md` | `tests/test_adapters.py`, `tests/test_codex_adapter.py`, `tests/test_opencode_adapter.py` |
| `tui/` | Terminal app (Textual). `tui/screens/` has one file per screen; `tui/backend.py` talks to the CLI. | `docs/terminal-app/BUILD-PLAN.md` | `tests/test_tui_app.py`, `tests/test_tui_backend.py` |
| `webcc/` | Web command center: `webcc/server.py` plus `webcc/static/`. | `docs/command-center/WEB-API.md` | `tests/test_webcc_server.py`, `tests/test_webcc_static.py` |
| `notices/` | Text shown at consent points (`notices/terms.txt`, `notices/free-tier.txt`). | | |

## Core modules (by job)
| Job | Modules |
|---|---|
| State | `eventlog.py` (append-only log, the authority), `taskstate.py` (replay + Evidence Rule), `gate_evidence.py`, `gatesig.py` (signed gate verdicts), `gategroup.py` |
| Run a task | `worker.py` (lifecycle), `packet.py`, `worktrees.py`, `worktree_deps.py`, `slots.py` (concurrency), `outbox.py`, `sessions.py`, `stopline.py`, `sandboxrun.py` |
| Decide | `staffing.py` (risk table first), `authority.py` (renders `config/authority.yaml`), `pathrules.py` (ownership globs), `teams.py`, `advise.py` |
| Land | `integrate.py`, `gitutil.py`, `baseline.py`, `detect.py` |
| Engines | `harness.py`, `harnesses.py`, `providers.py`, `opencode_config.py`, `machine.py` |
| Views | `render.py`, `portfolio.py`, `metrics.py`, `costs.py`, `gallery.py` |
| Long-lived | `goals.py`, `escalations.py`, `knowledge.py`, `lessons.py`, `routines.py`, `tick.py`, `services.py` |
| Housekeeping | `backup.py`, `backfill.py`, `quarantine.py`, `cliutil.py`, `icmcheck.py` |

Each module's docstring states its job; read that before the code.
