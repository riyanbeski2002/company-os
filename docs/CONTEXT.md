# docs: index

Every doc here once, labelled **Current** (code or tests cite it, read it as true),
**Plan** (proposed or in flight, check the tracker before trusting it) or **History**
(evidence of what happened; do not read as current). This file is the only home of a
doc's status; no doc carries its own stamp. It routes; it holds no rules.

Authority order lives in `AGENTS.md`. Task state is in `.company/events/*.jsonl`
(never listed here). Paths below are relative to `docs/`.

Job: answer "which doc, is it current". Input: `git ls-files docs`. Check: every
`docs/**` file except this one appears once (`git ls-files docs` against this table).

## Current
| Doc | What it is |
|---|---|
| `MASTER-TRACKER.md` | Human tracker. Work register first; sections 1-5 are a 19 Nov audit kept for reference. Log every doc move here. |
| `AGENT-ROSTER.md` | Who each agent role is. `agents/company-pm.md` tells the PM to read it. |
| `HARNESS-AGNOSTIC-MIGRATION.md` | Engine, harness and provider contract. Cited by harness, provider, policy and worktree code and tests. |
| `terminal-app/ENGINES.md` | Engine wiring contract for installer, `company pm` and `company engine`. |
| `terminal-app/OPENCODE-PROBE.md` | What the opencode probe established. Cited by `tools/probes/` and the opencode adapter. |
| `terminal-app/opencode-probe-results.json` | Probe results, read by the probes. |
| `terminal-app/BUILD-PLAN.md` | Terminal-app design and decisions (D-numbers); cited by code, so read as a contract. |
| `terminal-app/smoke/TA-05.md` | Smoke record cited by `config/harness.yaml`. |
| `terminal-app/vendor/PolyForm-Noncommercial-1.0.0.md` | Vendored licence text, checked against its hash. |
| `terminal-app/vendor/PolyForm-Noncommercial-1.0.0.md.sha256` | Hash of the licence text above. |
| `command-center/WEB-API.md` | Web command-center API; `tools/company/webcc/server.py` cites it. |

## Plan
| Doc | What it is |
|---|---|
| `terminal-app/spec.json` | Task spec for the terminal-app phases A-C (16 tasks, per `terminal-app/BUILD-PLAN.md`). |
| `command-center/UX-FLOW.md` | Command-center UX flow. Status unconfirmed. |
| `command-center/WEB-FLOW.md` | Web flow; `command-center/WEB-API.md` cites it. Status unconfirmed. |
| `command-center/design-v2/README.md` | Web v2 design from Claude Design (16 Dec): the system and screens the v2 build ports. Current. |

## History
| Doc | What it is |
|---|---|
| `FIRST-PRINCIPLES-REVIEW.md` | 19-26 Nov review that led to refactor-v3. Held, not yet marked closed by the owner. |
| `REDESIGN-PLAN.md` | Refactor-v3 redesign plan. Held, wave completion not confirmed. |
| `refactor/BUILD-PLAN.md` | Refactor-v3 build plan. Held with the two above. |
| `refactor/spec.json` | Refactor-v3 task spec. |
| `refactor/spec-addendum.json` | Refactor-v3 spec addendum. |
| `terminal-app/opencode-probe-SUMMARY.md` | Run output of the opencode probe. Evidence, not contract. |
| `terminal-app/opencode-P4-packet.jsonl` | Probe capture. |
| `terminal-app/opencode-P5-stream.jsonl` | Probe capture. |
| `terminal-app/smoke/PHASE-A.md` | Phase A smoke evidence. |
| `terminal-app/smoke/PHASE-C.md` | Phase C smoke evidence. |
| `terminal-app/smoke/PHASE-C2.md` | Phase C2 smoke evidence. |
| `archive/tracker-sources/a-git-todo.md` | Audit scaffolding for the 19 Nov tracker (git and todo sources). |
| `archive/tracker-sources/b-docs.md` | Audit scaffolding (docs source). |
| `archive/tracker-sources/c-conversations.md` | Audit scaffolding (conversation source). |
| `archive/verification/PLAN.md` | 19-20 Nov verification-pass plan. |
| `archive/verification/OPUS-CRITIQUE.md` | Critique of that plan. |
| `archive/verification/batch-1.md` | Verification batch 1. |
| `archive/verification/batch-2.md` | Verification batch 2. |
| `archive/verification/batch-3.md` | Verification batch 3. |
| `archive/verification/batch-4.md` | Verification batch 4. |
| `archive/CONTEXT.md` | Old path to new path map for the nine docs moved here, with why and what replaced each. |
