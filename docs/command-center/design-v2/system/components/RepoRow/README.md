One row per repo on the board, with the four non-happy states it has to survive.

**You provide** a `RepoSummary`: `name`, `repo` path, `counts_by_state`, `running_workers`, `blocking_escalations`, `open_escalations`, `last_activity`, `settled_spend_today`, `read_at` and `error`. Any of them can be null.

**Composition.** `cc-row` in a `cc-table`, with `--blocking` when `blocking_escalations` is above zero, `--error` for an unreadable or timed-out read, `--dim` for `not onboarded` and `missing`, and `--sel` for the keyboard selection. The flow strip lives in its own cell; numeric cells take `cc-cell--num cc-num`.

**Do**
- Render a row the moment the registry names it, and fill cells in as the read lands. A cell that has never been read is a `cc-skel` block the width of the value.
- Keep the last good numbers on a failed read, dimmed, with a `stale` chip. Blanking them loses the most useful thing on screen.
- Print the reason verbatim after the name: `finos unreadable: <last stderr line>`, in `cc-err`, with `textContent`.
- Sort blocking first, then stalled, then last activity.

**Don't**
- Don't give `not onboarded` or `missing` the error colour. They are states, not failures.
- Don't put an action in a row other than removing a missing repo; everything else here is read-only.
