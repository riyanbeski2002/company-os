One bar per day for settled spend, and the same geometry stacked for gate pass and fail.

**You provide** `days[]` with `spend_settled`, `gate_pass` and `gate_fail`, the window length, and the 7-day median once there are seven days to take it from.

**Composition.** `cc-bars` is the plot and draws its own baseline; `cc-bar` takes a `--v` height percentage; a day with no record is `cc-bar--empty`, which draws a baseline tick and nothing else. Gates stack inside `cc-barstack` with fail above pass. The median is `cc-rule` positioned with `--v`, with its value in `cc-rule__label`.

**Do**
- Say `settled` beside every spend figure. Live agent spend is `null` and must never be folded in.
- Mark a day above the median with `cc-bar--over` **and** print its figure, so the exception is not colour-alone.
- Omit the rule entirely below seven days and caption it `median — needs 7 days`.

**Don't**
- Don't estimate a running agent's cost from its elapsed time.
- Don't put spend and gate counts on one chart; they share a shape, not a scale.
