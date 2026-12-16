# Agent identity

An agent has a `name` and a `role` and nothing else — no portrait, no personality, no live spend. Everything an agent looks like is generated from those two fields, so the same agent looks the same on every screen, in both themes, and later under a different skin. **Invent no trait that is not derived from `name` or `role`, and quote no words an agent did not actually produce.**

## The avatar

A tile `size-avatar` in a row, `size-avatar-lg` in a detail panel. Three parts:

1. **Shape, from the role family.** Builders (`backend-engineer`, `frontend-engineer`) are a rounded square at `radius-md`. Gates (`code-reviewer`, `qa-engineer`, `security-reviewer`) are a diamond — the same square rotated 45°, with the monogram counter-rotated upright. `product-designer` is a circle at `radius-pill`. An unrecognised role is a rounded square with a dashed `role-unknown` border and the monogram `?`. The shape is what carries role when colour cannot, so never drop it.
2. **No colour, from the role.** The tile is `surface-200` inside a `line-strong` border, in both themes and for every role. There were six role hues here; on a board of seven agents they read as decoration beside the two colours that mean something, so they are gone. The silhouette and the role word carry the role, and both survive any colour vision. If the pixel-office skin later wants per-role colour, it is one token group away — the list view does not need it.
3. **Monogram, from the name.** The first character of `name`, uppercased, in `id` on `ink`. One character only — `Mira` is `M`. `ink` on a tint always clears 4.5:1, which is why the monogram is never set in the role colour.


## The agent line

An agent is written `M  Mira · backend-engineer` — avatar, then `name` in `body-strong`, then `role` verbatim in `small` `ink-muted`. Never translate or prettify the role string; `backend-engineer` is what the event log says and what the user greps for.

After the role comes the phase, then the repo and task, then elapsed, then spend:

- **Phase** is a 6px mark plus the word in `micro`, never the mark alone. `working` is a filled `radius-pill` dot in `accent` — the one moving thing gets the signal colour. `waiting` is the same dot hollow in `ink-muted`; `reviewing` is half-filled in `ink-muted`. A phase the client cannot derive prints `unknown` in `ink-faint` with no mark.
- **Task** is `task` in `id` then `task_title` in `body`, clipped with `.cc-clip` and carrying the full title in `title`.
- **Elapsed** is `elapsed_s` as `mm:ss` under an hour and `h:mm:ss` over, in `num`, counted forward from `read_at` on the client between polls.
- **Spend** is always `—` while an agent runs, in `ink-faint`. There is no live cost; do not estimate one from elapsed time.

## Flags

`flag` is `STUCK`, `EARLY` or null, and it outranks everything else in the row.

- `STUCK`: the word in `micro` on a `danger` chip, and the row sorts to the top. With motion allowed, the chip pulses once when the flag first appears and never again.
- `EARLY`: the word on an `accent` chip. Same words the terminal Status screen uses — do not reword them.
- Null: nothing. No placeholder chip, no green dot saying everything is fine.

## Sorting and grouping

Agents sort `STUCK` first, then `EARLY`, then longest elapsed. Group by repo only when more than one repo has a running agent; with one repo the group heading is noise. An idle repo is named in a single `small` `ink-faint` line under the list — `idle: finos, webcc` — never as an empty card.

## What the office skin inherits

If the pixel-office skin is built later, it reads this same page: role decides the desk and the silhouette, the monogram becomes the nameplate, the phase decides the pose, and the flag decides the slumped posture. That skin is where per-role colour would earn its keep, because a floor of identical desks needs it and a sorted list does not. Nothing new needs to come from the API, and any sprite set must keep the three role silhouettes distinct so the list view and the floor agree.
