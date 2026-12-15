# docs/archive: moved files

History, not current. Nothing here is a contract and no code, test, agent or config
cites these paths. Files moved with `git mv` and are unedited (rename only), so their
own relative links may no longer resolve. Old paths are plain text on purpose: they no
longer exist, and `company doctor` fails on a backticked path that is missing.
Status of live docs is in `../CONTEXT.md`.

Job: answer "where did this doc go and what took its place". Input: `git log --follow`
on a file. Check: every file under `docs/archive/` except this one appears once below.

| Old path | New path | Why | Replaced by |
|---|---|---|---|
| docs/tracker-sources/a-git-todo.md | `docs/archive/tracker-sources/a-git-todo.md` | Audit scaffolding for the 19 Nov tracker (git and todo sources); the audit is finished. | `docs/MASTER-TRACKER.md`, which merged it. |
| docs/tracker-sources/b-docs.md | `docs/archive/tracker-sources/b-docs.md` | Audit scaffolding (docs vs code source); the audit is finished. | `docs/MASTER-TRACKER.md`. |
| docs/tracker-sources/c-conversations.md | `docs/archive/tracker-sources/c-conversations.md` | Audit scaffolding (conversation source); the audit is finished. | `docs/MASTER-TRACKER.md`. |
| docs/verification/PLAN.md | `docs/archive/verification/PLAN.md` | Plan for the 19-20 Nov verification pass, which ran. | `docs/REDESIGN-PLAN.md`, built from the pass's batches. |
| docs/verification/OPUS-CRITIQUE.md | `docs/archive/verification/OPUS-CRITIQUE.md` | Critique of that plan; its corrections are already applied. | `docs/FIRST-PRINCIPLES-REVIEW.md` (revised 20 Nov, marks them **[corrected]**). |
| docs/verification/batch-1.md | `docs/archive/verification/batch-1.md` | Verification batch 1 output; consumed. | `docs/REDESIGN-PLAN.md`. |
| docs/verification/batch-2.md | `docs/archive/verification/batch-2.md` | Verification batch 2 output; consumed. | `docs/REDESIGN-PLAN.md`. |
| docs/verification/batch-3.md | `docs/archive/verification/batch-3.md` | Verification batch 3 output; consumed. | `docs/REDESIGN-PLAN.md`. |
| docs/verification/batch-4.md | `docs/archive/verification/batch-4.md` | Verification batch 4 output; consumed. | `docs/REDESIGN-PLAN.md`. |
