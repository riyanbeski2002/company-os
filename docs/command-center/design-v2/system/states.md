# Data states

At fourteen repos polled every three seconds, one of these is on screen almost always. Build them with the happy path, not after it. A failure in one repo never blanks a screen: the rest of the board keeps its numbers.

## Loading

Rows appear immediately from the registry and fill in per repo as each read lands. There is no global spinner and no full-page skeleton.

A cell that has not arrived is a `surface-300` block at `radius-xs`, the height of its line and the width the value will take — `cc-skel` does it. A row that has never been read shows its repo name at full strength and every other cell as a block. A row that has been read before keeps its last good numbers rather than flashing to blocks.

The only spinner in the app is inside the Run button of the resolve dialog while the command runs.

## Empty

One line of `body` `ink-muted`, left-aligned at the top of the panel with `space-4xl` above it, plus a second `small` `ink-faint` line of context. No illustration, no card, no suggestion to get started.

| Where | Line | Context line |
|---|---|---|
| Needs you | `Nothing needs you ✓` (the `✓` in `ink`) | `last checked 16:30:02` |
| Agents | `No agents running.` | `idle: finos, company-os` |
| Board | `No repos yet.` | `Open the app inside an onboarded repo.` |
| Pipeline | `No tasks yet.` | the repo path in `code` |
| A chart | — | see the Charts section |

With exactly one repo the Board is a normal one-row table plus a `small` `ink-faint` line: `Add more repos by opening the app in them.`

## Stale

Staleness is `generated_at − read_at`. Under 10s show nothing. At 10s and over, put a `stale 8m` tag in `micro` `ink-faint` beside the repo name and drop that row's numbers to `ink-faint`. The tag is neutral: a stale read is not an alarm. **Do not tint the row and do not blank the numbers** — the last good read is still the most useful thing on screen, and dimming says so without hiding it.

The header carries one freshness line for the whole page in `micro` `ink-muted`: `read 4s ago`, counted up on the client between polls. When polling is paused because `document.hidden` was true, it reads `paused`; one fetch runs on visibility and it returns to counting. A fetch that returns 304 is not a new read — do not reset the counter on it.

Never use a pulsing dot to say the page is live. The counter is the signal.

## Repo error

`error` is a one-line reason and the numbers are empty. The row keeps its place, sorted below healthy rows:

- Repo name at full `ink`, then the reason verbatim in `small` `danger`, prefixed by the repo: `finos unreadable: <last stderr line>`. The text comes from a process and is untrusted — `textContent` only.
- The last good numbers stay in `ink-faint` with the `stale` tag beside them. If there has never been a good read, every cell is `—`.
- On Needs you and Agents the failing repo gets a banner line above the list naming it, and its items are never silently dropped — if its escalations cannot be read, the banner says so.
- `not onboarded` and `missing` are not errors: the row prints that word in `ink-faint` and the whole row drops to `ink-faint`. `missing` offers removal; nothing else in a read-only row offers an action.
- Timed out reads use the same row as unreadable with the reason `timed out`.

## The resolve flow

The one write in the app, and the only modal.

1. **Idle.** Each option in the top queue item is a chip at `size-control`, `radius-md`, `line-strong` border, `body` label. Options are untrusted text — render with `textContent`, never parse them.
2. **Dry run.** Picking an option posts `dry_run: true` and opens the dialog at `size-dialog` on `shadow-dialog`. The dialog shows the repo path and the exact `argv`, both in `code` on `surface-200`, wrapped not truncated, selectable. The option text appears exactly as the user picked it.
3. **Armed.** `Run` is disabled until the user clicks or tabs into the dialog, which kills a double-submit carrying through from the chip. Focus is trapped; `Esc` cancels; `Cancel` is the first tab stop.
4. **Running.** `Run` keeps its width, shows a 14px spinner in `on-danger` and stays disabled. Nothing else on the page is blocked, and polling continues.
5. **Returned.** A 200 with `ok: false` is still a returned command, not a crash: print `exit` and `last_line` in `code` inside the dialog, keep it open, and refresh the queue behind it. `ok: true` closes the dialog and the item leaves the queue on the next poll.
6. **Gone before confirm.** A 404 means the escalation was already resolved. Show the CLI's last line, close on acknowledge, refresh.
7. **Not resolvable.** An escalation with no `options` cannot be resolved from the web. Say so in `small` `ink-muted` in place of the chips and show its `commands` in `code` to run in a terminal. Never show a disabled Run button for it.

Errors from the API carry a status and one line. Print the line; map the status to a sentence the user can act on — 403 to `token missing or stale — reopen the URL the server printed`, 421 to `wrong host — use the 127.0.0.1 URL`, 409 to `that repo's log could not be read`.

## Keyboard

`j`/`k` move the queue selection, `Enter` opens the resolve, `Esc` backs out one level, `R` forces a refresh, `t` toggles the table view under a chart, `1`–`4` switch screens. The selected row takes `surface-accent` and a 2px `accent` marker in the gutter; selection is not the same as focus and both must be visible at once. Every control reachable by mouse is reachable by tab.
