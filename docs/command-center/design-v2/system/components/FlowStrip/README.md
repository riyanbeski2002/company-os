A repo's `counts_by_state` as one stacked bar on a backlog track, answering whether work is flowing or piling up.

**You provide** the `counts_by_state` object. The component buckets it; do not pre-bucket it upstream, so the tooltip can still name the member states.

**Composition.** `cc-strip` is the track and carries the backlog colour; each `cc-strip__seg` takes a bucket modifier and a `--seg` width set from JS. Segments are drawn **stuck, running, awaiting gate, shipped** in that order — the order is part of the accessibility argument, because it keeps the red band away from the green one.

**Do**
- Divide by the total **excluding** `ABANDONED`, and report abandoned separately after the legend.
- Ship the legend with counts in a panel, and the full breakdown in the tooltip when the strip is inline in a table row.
- Keep the `cc-chart-table` equivalent in the DOM; it is the AA fallback and the way a number gets copied out.

**Don't**
- Don't add a fifth band. A thin strip is at its limit with four, which is why backlog is the empty remainder.
- Don't let a count of 1 vanish: the 3px minimum segment width is load-bearing at 68 tasks.
