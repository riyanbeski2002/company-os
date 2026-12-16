The loading, empty and repo-error placeholders every panel needs before it needs a happy path.

**You provide** the per-repo read status and, for the error case, the repo name and the one-line reason.

**Composition.** `cc-skel` blocks sized with `--w` for cells still arriving; `cc-empty` with `cc-empty__line` and `cc-empty__note` for an empty panel; `cc-banner` above a list for a repo whose read failed.

**Do**
- Fill rows per repo. A repo that has landed shows its real name beside blocks for the cells that have not.
- Give the empty state two lines: what is true, and the context that makes it checkable (`last checked 16:30:02`, `idle: finos`).
- Keep the banner above the list and say when a repo's items could not be read, so a missing escalation is never silent.

**Don't**
- Don't use a page-wide spinner or a shimmer. The only spinner in the app is inside the Run button.
- Don't illustrate an empty state or suggest next steps in it.
- Don't let a skeleton stand in for a value that is genuinely absent — that is `—`, not a block.
