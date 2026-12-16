The task state as a word with a bucket-coloured bar, plus the gate marks that go beside it.

**You provide** the state string exactly as the API sends it (`IMPLEMENTATION_READY`, underscores intact), its bucket class, and optionally a count. For gates you provide the `gates` object, where a key may be `true`, `false` or absent.

**Composition.** `cc-state` plus `cc-state--stuck|running|review|shipped|backlog|abandoned`. The `::before` bar takes the bucket colour; the label stays `ink`, which is why a chip never needs a contrast exception. Gate marks are `cc-gates` wrapping one span per gate with `cc-gate--pass`, `--fail` or `--none`, printed `R✓ Q○ S✗`.

**Do**
- Print the state word always. The bar is the supporting signal, never the only one.
- Use `—` in `cc-dash` for a state the repo has no tasks in, rather than a zero.
- Label a graph cycle `↺ <id> (cycle)` and a missing dependency `? <id> (missing)` in `cc-gate--none`.

**Don't**
- Don't translate or title-case a state. The user greps these strings in the event log.
- Don't give `ABANDONED` a live colour; it is `cc-state--abandoned` in `ink-faint` and it stays out of every total.
