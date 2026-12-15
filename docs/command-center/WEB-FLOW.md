**Phase B web command center: design recommendation**

I read UX-FLOW.md and the function list in portfolio.py. I did not read the field-level shapes of `RepoSummary` or `InboxItem`, so the endpoints below assume the four shapes in UX-FLOW §6.

**Stack:** Python stdlib `http.server` (threaded) plus static HTML/JS, with no build step. Use vanilla ES modules with a small render function per tab. The server only serves JSON and files, so the Phase C skin can replace the render layer without touching the server.

## 1. IA and nav
There are three top-level destinations, in order of what the user does first:
1. **Needs you** (default landing when anything is open, with a count badge). Resolving escalations is the only write and the most urgent job.
2. **Board** (landing when the inbox is empty). It has one row per repo.
3. **Agents**.

**Pipeline** is not top-level. It opens from a repo row, as a view of one repo, with a "Back to Board" link and a repo switcher inside it. A graph of one repo is not a peer of the portfolio views.

Settings and rare items go in a single "⋯" menu: the Raw JSON link, the Phase C skin switch later, and "About / server info". There is no sidebar and no duplicate paths. The header shows the summary line (`4 repos · 2 blocking · 3 workers`) and a freshness indicator.

## 2. Screens
**Needs you**
- Primary action: Resolve on the top item.
- Rows: repo, age, kind, need, task.
- Ranking is blocking first, then oldest. Don't rank by impact yet, as in UX-FLOW §7.
- Expanding a row folds in the options and the command (default closed, except the top item).
- Resolve opens a confirm dialog with the repo path and the exact argv in monospace. Its two buttons are "Run" and "Cancel". Run is disabled until the user clicks into the dialog, to avoid double-submit.
- Grouping is by proximity and type scale: blocking items under one heading, the rest under another. No cards.
- States:
  - Loading: skeleton rows.
  - Empty: "Nothing needs you" plus the time of the last check.
  - A repo failed: a banner naming the repo stays above the list.
  - Item gone before confirm: show the CLI's last line and refresh.
  - Running: the button shows a spinner and stays locked.
  - Failure: show stderr in a fold.

**Board**
- Primary action: open a repo. Rows use the UX-FLOW columns: workers, task counts, blocking, last activity, settled spend.
- Rows for `not onboarded` and `missing` are dim. Unreadable rows are red, with the last good numbers greyed and a "stale 3m" tag.
- Per-row age shows as "read 4s ago".
- Empty and one-repo states follow UX-FLOW.

**Agents**
- Primary action: spot stuck work.
- A table-like list sorted with STUCK first, not a card grid. The card grid waits for Phase C, which is a natural home for it.
- Fields: stable name, role, repo, task, elapsed time, flag.
- Phase shows `unknown` until it is real. Live spend shows `—`.
- Empty: "No agents running."

**Pipeline (per repo)**
- Primary action: follow a blocked task upstream.
- Render an indented tree with a gate column, as in UX-FLOW §7. Done subtrees fold. Cycles and missing dependencies are labelled, never crashed on.
- Clicking a node expands its details inline.

## 3. Live update and endpoints
**Polling:** the client polls `GET /api/portfolio` every 3s while the tab is visible. It stops when `document.hidden` and does one fetch on visibility. The server holds the stat-cache so the client stays dumb. It re-reads only repos whose `events.jsonl` size or mtime changed, plus a 30s safety refresh per repo, read with a parallel cap of 3. Per-repo `read_at` and `error` come from the server, and the client derives "stale Ns" from them. No SSE or websocket in v1. A version counter (`ETag`) lets the client skip re-rendering.

**Endpoints**, all JSON except the static files:
- `GET /` and `GET /static/*`: static files.
- `GET /api/portfolio`: `{repos: RepoSummary[], inbox: InboxItem[], agents: AgentCard[], generated_at, version}`. It is the single payload both skins consume.
- `GET /api/repo/<id>/pipeline`: `PipelineNode[]`. `<id>` is an opaque id from the registry, never a path.
- `POST /api/resolve`: body `{repo_id, esc_id, option}`.
  - The server rebuilds argv itself and returns `{argv, cwd}` on a `dry_run` flag. Without the flag it runs the command with `cwd` and `COMPANY_ROOT` set to that repo, and returns `{ok, exit, last_line}`.
  - The client never sends argv.
  - Both the dialog and the run use the same server-built argv, so what is shown is what runs.

## 4. Security
- **Bind:** `127.0.0.1` only, and refuse `0.0.0.0` in the verb.
- **Host check (DNS rebinding):** reject any request whose `Host` is not exactly `127.0.0.1:<port>` or `localhost:<port>`, with a 421. This applies to GET too, because the read data is sensitive.
- **Origin check:** on POST, require `Origin` to equal the server's own origin. Reject a missing or `null` origin.
- **Token:** generate a random per-launch token, print it in the launch URL fragment (`#t=…`), and have the JS send it as an `X-Company-Token` header on POST. Compare with `hmac.compare_digest`. This blocks CSRF and any other local process that cannot read the URL. The token authorizes POST only. It is not a login system.
- **Content type:** POST must be `application/json`. That forces a CORS preflight, which is denied because we send no CORS headers.
- **No shell:** run argv as a list. Validate `repo_id` and `esc_id` against the live registry and the currently open escalations, and validate `option` against the item's own options.
- **Escaping:** worker text is untrusted. Render with `textContent` only, never `innerHTML`, and set a CSP of `default-src 'self'; script-src 'self'`, with no inline script. Static files are served from a fixed allowlist, with no path traversal.
- **Lock:** one resolve at a time (a mutex). Add `Cache-Control: no-store`.

## 5. First slice (three tasks, no overlapping files)
1. **Server:** `tools/company/webcc/server.py`, plus the `company web` verb in the CLI's verb file. It covers the Host, Origin and token checks, the endpoints, the stat-cache and the resolve path. Its tests are in `tests/test_webcc_server.py`, and they must include the rebinding, bad-origin and missing-token rejections plus the cwd and `COMPANY_ROOT` of the target repo.
2. **Client core:** `tools/company/webcc/static/{index.html,app.js,api.js,poll.js}`. It holds shell, nav, polling, stale logic and the Needs-you screen, including the resolve dialog.
3. **Board, Agents and Pipeline screens:** `static/{board.js,agents.js,pipeline.js,style.css}`. This depends on the `api.js` contract, so freeze the JSON shapes in a short `docs/command-center/WEB-API.md` that task 1 owns.

Task 3 can ship Board only, if time is short. The order is Needs you, then Board, then Agents, then Pipeline.

## 6. no-ai-slop audit expected per screen
For every screen:
- No eyebrows, no pill above a headline, no icon-card trio, no numbered sections, no hero glow.
- No invented stats. Every number comes from the JSON, and `—` shows where data doesn't exist.
- No box around every group. Use spacing, alignment and type scale.
- Secondary content is folded and default-closed.

Screen-specific checks:
- **Needs you:** one primary button per row, no second competing accent. The confirm dialog is the single permitted modal.
- **Board:** a plain table, not stat cards. The summary is one line of text. Red is used only for blocking or stalled, and for nothing decorative.
- **Agents:** a list, not a grid. The stable names are the one allowed personality touch, and their reason is that they are the identity Phase C reuses.
- **Pipeline:** the tree is plain text with indentation. No animated graph.
- **Nav:** three items plus a menu, with no duplicate path to Pipeline.

Any reviewer finding a second tell on a screen should flag it.

## Recommendation on shared JSON
Keep the one `/api/portfolio` payload as the only thing the skin reads. Phase C then needs only a new `static/` directory and a flag such as `company web --skin office`. It needs no server change.