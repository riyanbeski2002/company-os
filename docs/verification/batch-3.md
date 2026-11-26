# Batch 3: capability registry, router, skills, agents
Reviewed 2026-11-19 on feat/gate-services-hardened @ 82dc3ef. Repo left clean: yes, after one restore. `python3 tools/build_capability_index.py --help` ignores `--help` and rewrote `config/capability-index.yaml`. I saved the diff to scratch and ran `git checkout -- config/capability-index.yaml`. The final `git status` diff against before.txt is empty.
Tests run: test_capability_cli test_capability_map test_capability_prepare test_capability_curator_registry_check test_build_capability_index test_sync_external_capabilities test_pin_external_commits test_route_outcome_cli test_skills test_skill_authoring test_agents test_ae_builder test_scroll_animation_evals → 221/0/0 ("Ran 221 tests ... OK", no skips).

## Top findings
1. T-050 FAULTY: the committed capability index is stale (last rebuilt cd6d015, 30 Oct; registry changed 4a914e2, 6 Nov). Rebuilding adds 15 lines for `ae-builder`, and `company capability search ae-builder` returns "No matches", so prepare/search can't find a registered first-party skill. No test or CI step checks that the index is fresh.
2. T-050 FAULTY (tool safety): `tools/build_capability_index.py --help` doesn't parse its arguments. It rebuilds and writes `config/capability-index.yaml` (line 304, `INDEX_OUT.write_text`). A harmless-looking call changes a tracked file.
3. T-077 NOT-WIRED: `jakeschincariol-instagram-agent-skill` is only a registry entry. It isn't cloned (`external/` has no copy), isn't indexed (0 hits), and isn't in capability-map.yaml or any agents/*.md. Nothing can load it. reel-editor is only mentioned in company-pm.md:349 and isn't cloned either.
4. T-054 MISREPORTED: the "point at a site/video/reel → tailored version" skill exists as `skills/capture-and-tailor/SKILL.md`, and frontend-engineer.md and video-editor.md reference it. It is built (SHIPPED), not PLANNED.
5. T-075 WORKING, but the outcome loop is unused: ROUTE_OUTCOME = 0 across all event logs, even though `route` loaded capabilities 5 times and company-pm.md:358 tells the PM to record outcomes. The feedback loop is instructed but has never fired.
6. T-076 lead disproved: the pre-commit hook is installed (`core.hooksPath=tools/git-hooks`, and `pre-commit` runs `python3 -m unittest discover -q tests`). The tracker claim is correct.

## Results
| ID | Tracker status | Verdict | Check run | Evidence (one line) |
|---|---|---|---|---|
| T-004 | SHIPPED | WORKING | tests; classif grep; check_registry.py --help; agent refs | tests green; SKILL.md:75 "Data classification gates what a query may contain"; providers.py:147 reads `data_classification`; check_registry.py --help exit 0; 10 agents reference capability-curator |
| T-006 | SHIPPED | WORKING | test_agents; ls skills/ux-flow; PM grep; events | `skills/ux-flow/SKILL.md` exists; company-pm.md:500 "Staff `product-designer` (Tier 1) before `frontend-engineer`"; WORKER_STARTED eden 1, finos 3 |
| T-011 | SHIPPED | WORKING | test_skills/test_skill_authoring; throwaway `company lesson --pattern` as read-only actors | `COMPANY_ACTOR=cto-advisor` → "error: 'cto-advisor' is a read-only role and may not record a lesson" exit=2; same for `code-reviewer-201`; refusal is in cli.py:1650 (READONLY_ROLES), not lessons.py; worker.py:418 sets COMPANY_ACTOR |
| T-013 | SHIPPED | UNVERIFIABLE-OFFLINE | test_agents; config/PM grep; `capability explain` | capability-map.yaml:95,103 define both agents; `explain "review this NDA..."` → `"id": "legal-analyst"`; company-pm.md:509; 0 event lines mention either role |
| T-014 | SHIPPED | WORKING | test_scroll_animation_evals; ls; frontend grep | both skill dirs exist (scroll-animation has scripts/ and evals/); frontend-engineer.md:94,99 reference both |
| T-015 | SHIPPED | WORKING | head LICENSE; git grep @gmail.com | "Copyright (c) 2026 Riyan. All Rights Reserved."; 0 first-party files with @gmail.com |
| T-024 | SHIPPED | WORKING | clone grep in capability.py and prompts | capability.py:182-184 raises "no registry entry for …" before any clone; company-pm.md:670 lets registered repos clone without a separate approval |
| T-050 | SHIPPED | FAULTY | 3 tests; count; ls external; list/search; file dates | 122 registry entries / 105 clones / search returns hits, but the index is stale (finding 1) and the builder ignores `--help` (finding 2) |
| T-051 | ABANDONED | STATUS-OK | registry/test output | sync test output still shows "UPSTREAM (fork pending)" entries, which fits a partial fork |
| T-052 | SHIPPED | WORKING | test_ae_builder, test_agents; grep | no `agents/ae-builder.md`; `skills/ae-builder` and `skills/motion-graphics-video` exist; video-editor.md:101,120 reference both (ae-builder can't be found by search, see T-050) |
| T-053 | ABANDONED | STATUS-OK | event grep | company-os events.jsonl has 35 VIDEO-LAUNCH-01 lines; no later completion |
| T-054 | PLANNED | MISREPORTED | ls skills/capture-and-tailor | real SKILL.md ("Use whenever a reference is handed over … tailored, original version"); referenced by frontend-engineer.md and video-editor.md; should be SHIPPED |
| T-055 | PLANNED | STATUS-OK (low confidence) | ls/find skills/claude-image-generation | 8 vendored SKILL.md files ("vendored image-generation skills", 64e1334), not in-house; the tracker's "reference repos only" understates this |
| T-060 | SHIPPED (selective) | WORKING | git show --stat; one grep per mechanism | secrets/branch guards in hooks/hooks.json:18,27 and ~/.claude/settings.json:143,152; check_done at cli.py:366; detect_early_warning_tasks at cli.py:1058; detect_concurrent_glob_conflicts at cli.py:1130. The `by_category` taxonomy has no code reader (it is browsable YAML only) |
| T-073 | ABANDONED | STATUS-OK | git ls-files for .rs/Cargo.toml | 0 |
| T-074 | SHIPPED | WORKING | test_capability_prepare; PM grep; CAPABILITY_LOADED | company-pm.md:386,396 say when to use prepare; CAPABILITY_LOADED 81 total, of which 3 via=prepare |
| T-075 | SHIPPED | WORKING | 3 tests; `capability explain` in throwaway repo; PM grep; ROUTE_OUTCOME | explain returns a route (legal-analyst, gates), 0 events written; company-pm.md:311,313,358; ROUTE_OUTCOME 0 (finding 5) |
| T-076 | SHIPPED | WORKING | tests.yml; hooksPath; gap audit --help | CI runs `python3 -m unittest discover -q tests` on push to main and on PRs; hooksPath=tools/git-hooks with a pre-commit that runs the suite; capability_gap_audit.py --help exit 0 |
| T-077 | SHIPPED | NOT-WIRED | git show --stat b56c28f; index/clone/ref greps | registry-only change; instagram skill idx=0 clone=0 agentrefs=0; `capability search instagram` gives no hit for it |
| T-162 | PLANNED | STATUS-OK | event grep per role | finance-analyst 0, legal-analyst 0; product-designer only WORKER_STARTED/EXITED (no gate/evidence events) |

## Needs a live run
| ID | Run that would settle it | Rough cost |
|---|---|---|
| T-013 / T-162 | `company capability route "review this NDA" --project <p>`, then staff legal-analyst (and finance-analyst on a DCF ask) through one full task with gates | 2 Tier-1 worker runs plus gates; moderate |
| T-075 | One goal through `route`, then `company capability outcome`, to confirm ROUTE_OUTCOME is recorded | one PM session; low to moderate |

## Out of batch
- none
