A lane per worker showing when it ran, who it was and whether it is still going.

**You provide** exited workers from `/api/history` (`start`, `end`, `role`, `task`, `usd`) and live agents from `/api/portfolio` (`elapsed_s` as of `read_at`, `flag`), plus the window bounds.

**Composition.** A two-column grid of `s__who` labels and `cc-tl__lane` tracks. Each `cc-tl__bar` is positioned with `--x1` and `--x2` percentages on a neutral fill. A live bar adds `cc-tl__bar--live`, which gives it an `accent` border with a dashed right edge — the only coloured bars are the ones still running. A flagged one adds `--stuck` or `--early`.

**Do**
- Derive a live bar's start from `read_at − elapsed_s`, not from the wall clock, so it lines up with everything else on the page.
- Put the task id in the bar only when the bar is at least 48px wide; otherwise the tooltip carries it.
- Show `$—` for a worker that has not exited.

**Don't**
- Don't scale the lane height with duration; a long run is a long bar, not a tall one.
- Don't animate the live bar's right edge. The elapsed counter in the row already ticks.
