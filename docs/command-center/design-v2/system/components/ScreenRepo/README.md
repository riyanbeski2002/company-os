The board of all repos, and the dependency pipeline for the one that is selected.

**You provide** `repos[]` from the portfolio payload and `PipelineNode[]` from `/api/repo/<id>/pipeline`.

**Layout.** The board on the left with the flow strip inline per row; the pipeline on the right as an indented tree with a gate column, which stays readable where a drawn graph would not.

**Do**
- Draw a dependency that names a task the list does not contain as `? <id> (missing)` and a cycle as `↺ <id> (cycle)`. Both occur in the real graph; neither may crash the view.
- Keep the board honest about coverage: say how many repos have not been read yet.
- Open the pipeline from a repo row only. It is a view of one repo, not a peer of the portfolio screens.

**Don't**
- Don't collapse the board into stat cards. It is a table because the comparison runs down the columns.
- Don't animate the tree or auto-expand done subtrees; `d` toggles them.
