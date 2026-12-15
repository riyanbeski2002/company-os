# Web command center: API contract

Frozen for WB-02 (client core) and WB-03 (Board, Agents, Pipeline). The server is
`tools/company/webcc/server.py`, started by `company web`. Design: WEB-FLOW.md §3-4.
Shapes below are the data layer's (`tools/company/portfolio.py`), plus the few
fields the web adds, marked **web**.

## Launch

`company web [--port N]` binds `127.0.0.1` only (`--host` accepts nothing else; any
other value exits 2). It prints one line:

    http://127.0.0.1:<port>/#t=<token>

The token is random per launch. The page reads it from `location.hash`, keeps it in
memory, and sends it on every POST as `X-Company-Token`. It is never sent in a URL
the server sees, and never needed for GET.

## Rules for every request

- `Host` must be exactly `127.0.0.1:<port>` or `localhost:<port>`, else **421**
  (GET included).
- Every response carries `Cache-Control: no-store` and
  `Content-Security-Policy: default-src 'self'; script-src 'self'`. No CORS header
  is ever sent, so the client is same-origin only: use relative URLs.
- Errors are JSON: `{"error": "<one line>"}` with the status below.
- Only GET and POST exist. Any other method is **405**.

## Static files

- `GET /` serves `static/index.html`; `GET /static/<name>` serves one file.
- `<name>` must be one of: `index.html app.js api.js poll.js board.js agents.js
  pipeline.js style.css`. Anything else (subdirectories, `..`, other names) is **404**.
  A new client file needs its name added to `STATIC_FILES` in `server.py`.
- Reference files from `index.html` as `/static/app.js` etc. No inline `<script>`:
  the CSP forbids it. Every response also carries `frame-ancestors 'none'` in the CSP and
  `X-Frame-Options: DENY`: the page cannot be framed.
- If `static/` does not exist, `GET /` returns a one-line placeholder page.

## `GET /api/portfolio`

```
{
  "repos":   RepoSummary[],   // registry order
  "inbox":   InboxItem[],     // blocking first, then oldest; rank is 1-based
  "agents":  AgentCard[],     // per repo, registry order; the client sorts STUCK first
  "generated_at": "2026-12-15T12:00:00Z",
  "version": 7                // int, bumps whenever anything else in the payload changes
}
```

- **RepoSummary** = portfolio.py's `{repo, name, onboarded, counts_by_state,
  blocking_escalations, open_escalations, running_workers, last_activity,
  settled_spend_today, error}` plus **web** `id` (opaque, 12 hex chars; use it in
  every other URL and in the resolve body) and **web** `read_at` (UTC, when the server
  last read this repo). `repo` is the folder path, for display only. `error` is
  null, or a one-line reason: the numbers are then empty. Stale for N seconds is
  `generated_at - read_at`.
- **InboxItem** = `{repo, esc, rank}` plus **web** `repo_id`. `esc` is the open
  escalation: `{id, kind, need, blocking, detail?, options?, commands?, task?,
  project_wide?, raised_by, raised_at}`. `esc.options` may be absent: such an item
  cannot be resolved from the web.
- **AgentCard** = `{name, role, repo, task, task_title, phase, elapsed_s, usd, flag}`
  plus **web** `repo_id`. `phase` is `reviewing|waiting|working`, `usd` is always null,
  `flag` is `STUCK`, `EARLY` or null. `elapsed_s` is as of `read_at`.
- Worker text (`need`, `detail`, `options`, titles) is untrusted: render it with
  `textContent` only.

**Caching.** The response has `ETag: "<nonce>-<version>"`. Send it back as
`If-None-Match` to get **304** with no body when nothing changed. The server
re-reads a repo only when its `events.jsonl` size or mtime changed, or 30s after its
last read (reads run 3 at a time), and re-reads the registry on every request.

## `GET /api/repo/<id>/pipeline`

`<id>` is a RepoSummary `id`, never a path. Returns `PipelineNode[]`, one per task:

```
{"id": "WB-01", "title": "...", "status": "IN_PROGRESS",
 "gates": {"review": false, "security": true},   // gate -> satisfied at the reviewed commit
 "deps": ["WB-00"]}                              // depends_on; may name a task that does not exist
```

Cycles and missing dependencies are possible: label them, never crash.
**404** for an unknown id; **409** `{"error"}` when the repo's log cannot be read.

## `POST /api/resolve`

Headers: `Content-Type: application/json`, `Origin: http://127.0.0.1:<port>` (the
browser sets it; `localhost:<port>` also accepted), `X-Company-Token: <token>`.

Body: `{"repo_id": "...", "esc_id": "ESC-003", "option": "<one of esc.options>", "dry_run": true}`
(`dry_run` optional, default false). The client never sends argv. `option` is the
option's text exactly as in `esc.options`. `esc_id` must be `ESC-<digits>`, and an
option starting with `-` is refused, so neither can be read as a flag. The argv puts `--`
before the id: `resolve --resolution <option> -- <esc_id>`.

- `dry_run: true` -> **200** `{"argv": [...], "cwd": "/abs/repo"}`: the exact list that a
  real call runs, and the folder it runs in (with `COMPANY_ROOT=<cwd>/.company`). Show
  it in the confirm dialog.
- otherwise it runs that argv (no shell) and returns **200**
  `{"ok": bool, "exit": int, "last_line": "..."}`. A failing verb is still a 200 with
  `ok: false`; read `last_line` for why. One resolve runs at a time; a second waits.

| Status | When |
|---|---|
| 403 | `Origin` missing, `null` or not the server's own; token missing or wrong |
| 415 | not `application/json` |
| 400 | body is not a JSON object, a field is missing or of the wrong type, body over 16 KB |
| 404 | `repo_id` not in the registry, or `esc_id` not an open escalation of that repo |
| 422 | `esc_id` is not `ESC-<digits>`; `option` is not one of that escalation's options (or it has none) or starts with `-` |
| 409 | the repo cannot be addressed or its log cannot be read |
| 421 | bad `Host` |
