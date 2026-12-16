# Charts

Five visuals carry the whole dashboard. Each is inline SVG, drawn from one payload, with no library and no canvas. Geometry that depends on data is written from JS as a custom property (`el.style.setProperty('--seg', '41.2%')`) and read by `components/bundle.css`; the CSP permits that and forbids inline `<style>`.

**Every chart ships four things:** the marks, a legend when there are two or more series, a `<table class="cc-chart-table">` holding the same numbers (visually hidden until the user presses `t` or opens the fold), and a `figcaption` naming the source field and the window. The table is not optional — it is the AA equivalent and it is also how someone copies a figure out.

Shared marks: 2px strokes, round caps, a 2px gap of `surface-100` between any two fills that touch, `radius-xs` on data ends, ticks in `tick` on `chart-axis`, gridlines in `chart-grid` and horizontal only. Axes carry no title when the `figcaption` already names the unit. Never a dual axis; two measures of different scale get two charts.

## 1. Flow strip — stacked bar

**Answers** *is work flowing or piling up*. **Field** `repos[].counts_by_state`.

One track `size-strip` tall, `radius-xs`, full column width, ground `flow-backlog` with a `line-strong` hairline. Four segments laid left to right in the fixed order **stuck · running · awaiting gate · shipped**, each a percentage of the state total, separated by a 2px `surface-100` gap, minimum segment width 3px so a count of 1 never disappears. The remaining track is the backlog.

`ABANDONED` is excluded from the total and drawn nowhere in the strip; it appears after the legend as `1 abandoned` in `ink-faint`.

Legend below, one line, `micro`: a 8×8 swatch, the bucket name, the count. Hovering a segment raises a `shadow-pop` tooltip with the bucket, the member states and their counts; focusing it with the keyboard does the same. On a Board row the strip is 10px with no legend and the tooltip carries the whole breakdown.

Empty (no tasks): the track alone with a `—` where the legend would be.

## 2. Throughput sparkline — line

**Answers** *is it flowing over time*. **Field** `/api/history?days=14` → `days[].done`, `days[].started`.

`size-spark` tall, one point per day, x evenly spaced, y from 0 to the series maximum. `chart-done` at 2px solid; `chart-started` at 1.5px dashed `3 3` beneath it. No dots except the last point of each line, 8px, filled, with its value direct-labelled in `num` — never a label on every point. Two series, so a legend is required; with the last points labelled the legend may sit inline in the caption.

A day with no record is a gap, not a zero: break the path and leave the x position empty.

Mark every slot in the window with a 3px tick on the baseline in `chart-grid`, whether or not that day has a record. The ticks are what make a short series legible: without them a sparkline holding two days of a fourteen-day window reads as a broken chart rather than a young one. Caption the coverage when it is partial — `2 of 14 days · /api/history pending`. A two-point line is honest; an interpolated one is not.

## 3. Spend — bar with a median rule

**Answers** *what has it cost*. **Fields** `repos[].settled_spend_today`, `days[].spend_settled`.

Bars `size-bar` wide, `size-chart` tall plot, 4px apart, `radius-xs` on the top end only, anchored to the baseline. Fill `chart-spend`; a bar above the 7-day median takes `chart-spend-over`.

**The median line is what makes that readable, not the fill.** A bar either crosses the dashed `chart-rule` or it does not, which is a geometric signal nobody has to see colour for; the warn fill repeats it and the single highest day carries its figure in `tick`. Earlier drafts labelled every over-median bar, and at a 14px bar on an 18px pitch the labels collided — one label, on the peak, is the version that survives contact with a busy fortnight. The rule is drawn across the plot with `median $x.xx` at its right end, inside the plot.

With fewer than 7 days of history there is no median: omit the rule and caption it `median — · needs 7 days`. The headline figure above the chart is `figure` in `ink`, with the word `settled` in `micro` `ink-muted` beside it, always — live agent spend is `null` while a worker runs and must never be added in.

## 4. Gate pass / fail — stacked bar

**Answers** *is the work passing review*. **Fields** `days[].gate_pass`, `days[].gate_fail`.

Same geometry as the spend bars. `chart-gate-pass` from the baseline, `chart-gate-fail` stacked above it with the 2px gap, the fail count direct-labelled in `num` `danger` when it is above zero. Legend required. A day with both at zero draws nothing and leaves its x slot empty.

## 5. Worker timeline — Gantt-lite

**Answers** *who is doing what, and who is stuck*. **Fields** `workers[].start`/`end`/`role`/`task` from history, and `agents[].elapsed_s` for anyone still running.

One lane per worker, `size-row` tall, lanes separated by `line`. The x axis is wall clock across the window, ticks every hour in `tick`. A bar runs from `start` to `end`, or from `start` to now with a 1px open right edge when the worker is still live. Fill `surface-300` with a `line-strong` border. A worker still running takes an `accent` border with a dashed right edge, so the only coloured bars on the chart are the live ones. A bar whose agent carries `flag: "STUCK"` gets a `danger` border and a 2px `danger` left edge; `EARLY` takes a 2px `accent` left edge. Both print their word inside the bar when it is wide enough. The bar is labelled with `task` in `id` when it is at least 48px wide, otherwise the label sits in the tooltip only.

Hovering or focusing a bar gives role, task, title, start, end and settled `usd` — or `—` while it runs.

## Chart states

| State | What is drawn |
|---|---|
| Loading | The plot frame, gridlines and axis at full strength; the marks replaced by `surface-300` blocks at `radius-xs`. No spinner, no shimmer. |
| Empty | Frame and axis, a single line of `small` `ink-faint` naming what is missing (`no settled spend today`), and the caption. Never a zero-height bar. |
| Partial | The marks that exist, plus a caption counting what is there: `1 of 14 days`. |
| Stale | Marks drop to 55% opacity and a `stale 3m` tag sits beside the caption. The numbers are the last good ones and stay readable. |
| Repo error | The chart is replaced by the error line, not blanked: `finos unreadable: <last stderr line>` in `danger`, with the last good marks behind it at 40%. |

Under `prefers-reduced-motion: reduce` nothing in a chart transitions — a new value is simply drawn. With motion allowed, a bar or segment may grow from its baseline once, 120ms `ease-out`, on first paint only, never on a poll.
