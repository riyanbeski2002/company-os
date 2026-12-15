# Command Center: UX flow (terminal, v1)

**Grounding.** I read `app.py`, `backend.py`, `recent.py` and the status, escalations and projects screens. I did not read `launch.py` or `setup.py`. I only grepped the worker, cost and task-state code.

**What the data supports today**
- **Registry:** `recent.json`, capped at 10 repos. That cap is too small for a portfolio, so see the cuts below.
- **Per-repo reads:** `status --json` gives tasks, gates, `stalled` and `early_warning`. `escalate --list open` gives escalations. `costs` and `metrics --json` give spend.
- **Worker events:**
  - `WORKER_STARTED` carries actor, role, task, tier, branch and worktree.
  - `WORKER_EXITED` carries `cost_usd_estimate`.
  - `taskstate` already folds launches.
- **Task fields:** `depends_on` and `blocks` exist on tasks.

## 1. Navigation

Command Center is a new screen with key `C`. It appears in the sidebar as "Command Center" and is the app's first screen when 2 or more onboarded repos exist. Today `_first_screen` picks Projects when you are outside a repo. Command Center replaces that rule.

Existing keys stay as they are: `q`, `p`, `P`, `1`–`9`, `Enter`, `Esc`, `r`, `a`, `/`.

Command Center has four tabs, switched with `Tab` or `[` and `]`. These keys don't collide with the existing screens.

| Tab | Content |
|---|---|
| **Board** (default) | Portfolio, one row per repo |
| **Inbox** | "Needs you" across all repos |
| **Agents** | Live cards |
| **Pipeline** | Task graph for one repo |

Cross-tab keys:
- `Enter` on a repo row opens its Pipeline.
- `s` makes that repo the app's repo (`switch_repo`) and jumps to Status. This is the same as Enter on Projects.
- `Esc` goes back one level.
- `R` forces a refresh.

## 2. Screens and states

### Board
- **Columns:** `Repo · Workers · Tasks (R/IP/Rdy/Done/Blk counts) · BLOCKING · Last activity · Today $ · Flag`.
- **Sort:** repos with blocking escalations first, then stalled workers, then last activity.
- **Header summary:** `4 repos · 2 blocking · 3 workers · $12.40 today`.
- **Colour:** red for blocking or stalled, dim for idle.

| State | What shows |
|---|---|
| Loading | Rows appear immediately from the registry with `…` cells. Each repo fills in as its read lands. No single global spinner. |
| 0 repos | "No repos yet. Open the app inside an onboarded repo, or press `o`." |
| 1 repo | Shown as a normal one-row board, with a hint: "Add more repos by opening the app in them." |
| Many repos | Normal board. |
| Not onboarded | Row reads `not onboarded`, dim. `Enter` shows the existing onboard hint. |
| Missing folder | Row reads `missing`, dim. `x` removes it, after confirmation, as on Projects. |
| Unreadable | Row reads `unreadable: <last stderr line>`, red, with the last good numbers greyed and a "stale 3m" tag. One bad repo never blanks the board. |
| Timed out | Same as unreadable, with "timed out". |

### Inbox
- **Columns:** `Repo · Age · Kind · Need · Task`.
- **Rank:** blocking first. Within each group, oldest first, then the one that unblocks the most tasks. That impact count comes from `blocks`/`depends_on` and is shown as `unblocks 3`. Ranking by impact is a heuristic, so label it that way.
- **Open (`Enter`):** reuse `EscalationDetail`, which shows the need, options and commands. Prefix the title with the repo name so you know where it lands.
- **Resolve (`r`):**
  - Reuse `ResolutionScreen`, then `ConfirmScreen`, then `execute`.
  - The command must run with cwd and `COMPANY_ROOT` set to that item's repo, not the app's current repo. This is the biggest correctness risk. See "Backend additions".
  - `ConfirmScreen` shows the repo path above the argv.
- **States:**
  - 0 escalations: "Nothing needs you. ✓" with the time of the last check.
  - Loading: partial results appear, with `reading 2/4 repos`.
  - A repo failed: a banner line `finos unreadable: …` stays above the list. Never silently drop its items.

### Agents
- **Cards:** one per running worker or gate, in a wrapping grid. Each card shows:
  - name and role, for example `Mira · implementer`
  - repo, task id and title (cut to fit)
  - phase
  - elapsed time
  - `$` (see limits)
- **Names:** stable and derived, not stored. Use a fixed word list indexed by a hash of the actor id. The same actor always gets the same name on every screen and later in B and C.
- **Phases:** `waiting` and `unknown` are the only ones derivable today. See "Data gaps".
- **Stuck flag:** a red `STUCK` header when the repo's `stalled` map includes the task. `early_warning` shows magenta `EARLY`, using the same words as Status.
- **States:**
  - No workers: "No agents running. Idle repos: …".
  - Many workers: the grid scrolls, and stuck cards sort first.
- **Keys:** `Enter` opens a read-only detail with branch, worktree path and the `WORKER_STARTED` data. There is no kill key in v1.
- **Narrow terminals** (under 90 columns, the existing `NARROW`): cards collapse to a single line each.

### Pipeline (one repo)
Text DAG, left to right. Each node is `id title ▸ STATUS  R✓ Q○ S○`, using the existing `MARKS` and `gate_cell`.

```
T-12 schema ▸DONE R✓Q✓S✓ ─┬─ T-14 api ▸IMPL R○Q○S○ ─── T-17 ui ▸BLOCKED
                          └─ T-15 docs ▸READY
```

- **Layout:** layers by dependency depth. Tasks with no dependencies are in column 1.
- **Cycles and missing deps:** drawn as `↺ T-9 (cycle)` or `? T-99 (missing)`. Never crash on them.
- **Wide graphs:** fall back to an indented tree ("T-14 ← T-12"). Done subtrees collapse; `d` toggles done tasks.
- **Keys:** `↑↓` move between nodes, `Enter` opens the Status `DetailScreen` for that task, `←→` follow the dependency edges.
- **Repo switch:** `n` and `N` move to the next or previous repo.
- **States:** "No tasks yet." for an empty repo. For an unreadable repo, show the same error banner as the other tabs.

## 3. Refresh model

- **Cost:** each repo read spawns a Python process. `status --json` also replays the whole event log. With 10 repos at 5s, that is about 2 processes per second, which is too heavy.
- **Rule 1:** only the visible tab refreshes, as `app.refresh_all` already does.
- **Rule 2:** read per repo, in parallel with a cap of 3, on a thread, using the existing "never double a read" pattern. Draw each repo's result as it lands.
- **Rule 3:** poll with a cheap change check first.
  - Compare `events.jsonl` size and mtime, which is one `stat` per repo every 2s.
  - Re-run the CLI reads only for a repo whose file changed.
  - Add a slower safety refresh of about 30s per repo.
  - Each row shows its age, such as "read 4s ago".
- **Rule 4:** Pipeline and Agents refresh only the repo(s) they show. Board and Inbox cover all repos.
- **Rule 5:** keep the last good read per repo. A failed read marks the repo stale, as `DataView` does today.
- **Later:** a push model would be better for B and C. It should be a single `company portfolio --json` aggregator that does the stat-and-fold. See below.

## 4. Read-only vs action

- **Read-only:** everything on Board, Agents and Pipeline, and opening any detail.
- **Actions:** only these, all through existing builders and `ConfirmScreen` with the exact argv shown:
  - `resolve` from the Inbox.
  - `s` (switch repo), which runs no command.
  - `x` remove from the list, which runs no command.
- **Not in v1:** launching workers (`run_task` and `gate_group`), killing workers, and onboarding from Command Center. These stay on their existing screens.
- **No new write paths.**

## 5. Edge cases

- **Wrong repo on resolve:** if the target repo's lock or cwd differs from the app's, the confirmation must name the repo. Refuse to run if `COMPANY_ROOT` can't be set for it.
- **Item gone before confirm:** if the escalation is already resolved by the time you confirm, `resolve` fails. Show the CLI's last line and refresh.
- **Duplicate repos:** the same repo reached through a symlink or a worktree. De-duplicate by resolved path.
- **Worker text is untrusted:** every title, need and name goes through `clean()`.
- **Terminal size:** under 80 columns, drop the Tasks breakdown. Keep Repo, BLOCKING and Last activity.
- **Clock skew and timestamps:** `age()` returns `?` for a bad timestamp. Reuse it.
- **Recents cap:** MAX=10 may hide repos. The board shows `10 of 10 (limit)` when full. Raising MAX is a small change, but decide it deliberately.
- **A repo you are in is not on the list:** `_remember_repo` handles this.

## 6. Data gaps and the smallest backend addition

| Gap | Impact | Smallest fix |
|---|---|---|
| **Worker phase** (thinking, editing, testing, reviewing) | Not recorded anywhere. Only started and exited events exist. | v1 derives `reviewing` from gate roles, `waiting` from an open escalation on the task, and `working` otherwise. For real phases, add an optional `WORKER_PHASE` event (`{actor, phase}`) emitted by the worker adapters, which is the only write-side change. The Agents tab shows `unknown` until it exists. |
| **Live spend** | `cost_usd_estimate` only arrives on `WORKER_EXITED`. | Show `$ —` on a live card, and "today" spend only from exited workers. Label it "settled spend". |
| **Spend today per repo** | `costs` is not date-scoped. | Add `--since` to `costs`, or fold exit events by day. |
| **Last activity** | Not in `status --json`. | The last line's timestamp in `events.jsonl`. |
| **Running workers** | No reliable "is running" list. | Add `running_workers` to `status --json`: started minus exited, with actor, role, task, started_at. |
| **Aggregation** | N processes per refresh. | Add `company portfolio --json`: loops over the registry and returns one JSON of {repo, counts, blocking, workers, last_activity, spend_today, error}. It is read-only and does all the stat caching. Command Center, B and C all consume it. |

**Reusable data model.** Define it once, as plain dicts with no textual types:
- `RepoSummary`
- `InboxItem {repo, esc, rank}`
- `AgentCard {name, role, repo, task, phase, elapsed_s, usd, flag}`
- `PipelineNode {id, status, gates, deps}`

B and C render the same four shapes.

## 7. Cut for the first slice

**Build now:**
1. Board with per-repo read, partial draw, stale and unreadable rows, and `Enter`/`s`.
2. Inbox with ranking, open and resolve (cross-repo cwd done right).
3. The `running_workers` and `last_activity` additions to `status --json`.

**Next:**
- Agents as one-line rows instead of cards. They need the running-workers field, derived names, and the stuck flag.
- Pipeline as an indented tree with a gate column.

**Later:**
- Card grid and the box-drawing DAG.
- `WORKER_PHASE`.
- The `portfolio` aggregator.
- Raising the recents cap.
- Spend today.
- Impact-based inbox ranking (use age only at first).

## Open questions for you
1. Should Command Center become the home screen when there are 2 or more repos? I assumed yes.
2. Is MAX=10 enough repos, or should I propose raising it?
3. Do you accept a `WORKER_PHASE` event (a write-side change in the worker adapters) for real phases, or should v1 live with the derived `working`/`waiting`/`reviewing`?