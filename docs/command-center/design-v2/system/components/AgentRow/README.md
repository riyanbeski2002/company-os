A live agent as one line: who, what phase, which task, how long, and what it has cost.

**You provide** an `AgentCard` — `name`, `role`, `repo`, `task`, `task_title`, `phase`, `elapsed_s`, `usd` (always null while running) and `flag`.

**Composition.** `cc-row` in a `cc-table`, opening with the `cc-avatar` identity group, then `cc-phase`, repo, the `id` + clipped title pair, `cc-num` elapsed, and `cc-num cc-dash` spend.

**Do**
- Sort `STUCK` first, then `EARLY`, then longest elapsed.
- Count elapsed forward from `read_at` on the client so the number moves between polls, and format `mm:ss` under an hour.
- Put the whole `task_title` in the `title` attribute and clip with `cc-clip`, never by cutting the string.
- Name the idle repos in one line under the table instead of giving them rows.

**Don't**
- Don't invent a phase. Print `unknown` until a `WORKER_PHASE` event exists.
- Don't show a cost for a running agent, derived or otherwise.
- Don't offer a kill control; there is none in v1.
