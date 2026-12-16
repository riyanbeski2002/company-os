One thing that needs a decision: its repo, age, need, options and age bar.

**You provide** an `InboxItem` — `repo`, `rank` and the `esc` object. `esc.options` may be absent, and `esc.task` may be null; both are normal.

**Composition.** `cc-item` with `--sel` for the keyboard selection. Two lines: `cc-item__meta` (repo, id, age — three fragments, no more) and `cc-item__need`. Opening the item adds `cc-item__more` (kind, who raised it, task) and `cc-opts`.

**There is no age bar and no BLOCKING chip.** The list is sorted oldest-first under a heading that says Blocking, so a bar per row and a chip per row repeated what the order and the heading already said — seven of each was most of the noise in this column.

**Do**
- Keep the age as text, right-aligned on the meta line. The sort already ranks them.
- Render `need` and every option with `textContent`. They are written by an agent and never parsed, split or matched against.
- Group by blocking under `cc-section` headings; a repo whose escalations could not be read keeps a banner above the list rather than disappearing from it.
- Tint only the selected row. `surface-sel` plus the gutter marker is the whole treatment.

**Don't**
- Don't show a disabled Run for an escalation with no `options`. Say it cannot be resolved from the web and print its `commands` instead.
- Don't rank by impact until the count is shown as `unblocks 3 · heuristic`.
- Don't open more than the top item by default. Everything below it stays folded.
