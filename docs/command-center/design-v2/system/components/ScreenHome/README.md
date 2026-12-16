The landing screen: what needs me, who is running, is it flowing, what has it cost — in that order, above the fold.

**You provide** one `/api/portfolio` payload and, when it exists, `/api/history?days=14`.

**Layout.** The state line is the largest text on the page and reads as a sentence of real counts. The queue takes the left 60% because resolving is the only write; now-running, settled spend and the per-repo flow strips stack on the right; the history charts sit below the fold, where they are reference rather than alarm. The page is one column under 1320px.

**Do**
- Assemble the state line only from counts in the payload, and turn it `--alert` only when something is blocking.
- Show the blocking group with skeletons while its repo is still being read, rather than hiding the group.
- Keep the freshness counter in the header as the only liveness signal.

**Don't**
- Don't put a chart above the queue; a sparkline has never needed anyone's attention in the next minute.
- Don't repeat a number in two panels. Settled spend appears once.
