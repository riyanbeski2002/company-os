The agent tile: a monogram, a role colour and a role shape, all generated from `name` and `role` and nothing else.

**You provide** `name` (a stable generated first name from the API) and `role` (the verbatim role string). Nothing else — there is no portrait, no colour field and no per-agent configuration anywhere in the payload.

**Composition.** `cc-avatar` plus one shape class: `--builder` (rounded square), `--gate` (diamond), `--design` (circle), `--unknown` (dashed). The monogram goes in a child element so the gate diamond can counter-rotate it upright; always render that child, even for a builder.

**There is no role hue.** Six colours were spent distinguishing something the silhouette and the role word already said, and on a board of seven agents they read as decoration. If a sprite skin later wants per-role colour, it is one token group away — but the list view does not need it.

**Do**
- Keep the monogram in `ink` on `surface-200`, which clears 4.5:1 in both themes.
- Keep the three silhouettes distinct in any future sprite set, so the list view and the floor agree.
- Add `cc-avatar--lg` in a detail panel or on a Home row; the table row uses the base size.

**Don't**
- Don't reintroduce a per-role hue for a seventh role; give it a silhouette instead.
- Don't put a status on the avatar. STUCK and EARLY are chips in the row, so the sort order and the flag stay readable when the avatar is 24px.
- Don't render a name the API did not send. There is no "unknown agent" avatar — if there is no agent, there is no row.
