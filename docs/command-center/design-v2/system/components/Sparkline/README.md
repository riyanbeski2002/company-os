Tasks done and started per day over a 14-day window, drawn only for the days that have a record.

**You provide** the `days[]` array from `/api/history?days=14`, already filtered to one repo, and the window length. Missing days are passed through as holes, not zeros.

**Composition.** An inline `svg.cc-spark` with `cc-spark__done` (2px solid) over `cc-spark__started` (1.5px dashed), a `cc-spark__grid` baseline and one slot tick per day, and the latest value of each series set beside the plot rather than floating on it. In production compute the x step from the measured width; the preview uses a fixed 280-unit viewBox.

**Do**
- Break the path at a day with no record. An interpolated line says work happened that did not.
- Tick every slot in the window on the baseline, recorded or not, so a short series reads as young rather than broken.
- Caption the coverage whenever it is partial: `2 of 14 days`.
- Keep both series on one y scale. Two scales on one chart is the fastest way to mislead.

**Don't**
- Don't draw a zero for a missing day, and don't extend the line to the right edge when today is partial.
- Don't add dots to every point; the shape is the message and the table carries the values.
