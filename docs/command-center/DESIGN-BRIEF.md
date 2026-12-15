# Company OS web command center: design brief (for Claude Design)

## What it is

Company OS runs a small "company" of AI agents across many code repos on one Mac.
For each repo, a PM agent plans tasks, builder agents write code, and reviewer agents
(code review, QA, security) pass or fail the work. Anything that needs the owner
(Riyan) is raised as an escalation.

The web command center is the one screen Riyan opens to run all of it. It serves on
`http://127.0.0.1:<port>`, on this machine only. Riyan rated the current version
-5/10: plain tables, no charts, no personality.

**Real scale today:**
- 14 repos.
- 60 open escalations.
- 0–7 agents running at once, with each run taking 5–45 minutes.
- Spend of a few dollars per task.

## The questions the page must answer, in priority order

1. **What needs me right now?** These are blocking escalations, each needing one decision.
2. **Who is doing what?** This covers live agents, their task, phase, how long they've been running, and which are stuck.
3. **Is work flowing or piling up?** This shows tasks by state per repo, and where they jam.
4. **What has it cost?** This is spend today against the usual, per repo and per day.
5. **How did a piece of work get here?** This shows a task, its dependencies, and its gate results (review, QA, security).

## Hard technical constraints (the design must fit these)

- **No build step and no framework.** Use plain HTML, CSS and vanilla JS ES modules served as static files.
- **Same-origin only.** CSP is `default-src 'self'; script-src 'self'`, so there are no CDNs, Google Fonts or third-party scripts and no inline `<script>`. Fonts must be system fonts or files we ship. A small vendored library (one file, MIT) is OK if it is worth it.
- **Charts use inline SVG** (preferred), or canvas with a text or table fallback.
- **Untrusted text.** All agent-written text (titles, needs, options) is rendered with `textContent`, never as HTML.
- **WCAG AA.** That means:
  - Full keyboard use and visible focus.
  - Colour is never the only signal.
  - `prefers-reduced-motion` is honoured.
- **Light and dark.** Follow the OS setting.
- **Desktop first** (1280–1920 px wide). Laptop width must work. Mobile is not needed.
- **No made-up numbers.** Every figure comes from the data below. Where data does not exist, show "—".
- **Avoid generic-AI tells:**
  - Cream backgrounds.
  - Sparkles.
  - Pills above headlines.
  - Three icon cards in a row.
  - A glow behind the hero.
  - Pulsing green dots used for decoration.
  - "Quiet" or "real" in copy.

  At most one of these per screen, and only with a reason. See `skills/no-ai-slop/SKILL.md` for the full list.

## Data available (real shapes)

The page polls `GET /api/portfolio` every 3 seconds. There are no pushes.

```json
{
  "generated_at": "2026-12-15T16:30:00Z",
  "version": 41,
  "repos": [
    {"id": "a1b2c3d4e5f6", "name": "finos", "repo": "/Users/User/dev/finos",
     "onboarded": true, "error": null, "read_at": "2026-12-15T16:29:58Z",
     "counts_by_state": {"PLANNED": 5, "READY": 4, "IN_PROGRESS": 1,
       "IMPLEMENTATION_READY": 12, "ESCALATED": 1, "MERGED": 5, "DONE": 40, "ABANDONED": 1},
     "blocking_escalations": 4, "open_escalations": 7,
     "running_workers": 2, "last_activity": "2026-12-15T16:12:22Z",
     "settled_spend_today": 3.42}
  ],
  "inbox": [
    {"repo": "company-os", "repo_id": "f00dfeed0001", "rank": 1,
     "esc": {"id": "ESC-038", "kind": "decision", "blocking": false,
       "need": "Pick the web command center v2 direction",
       "options": ["1 Mission Control ...", "2 The Floor ...", "3 Newsroom ...", "1 then 2"],
       "task": null, "raised_by": "company-pm", "raised_at": "2026-12-15T15:20:11Z"}}
  ],
  "agents": [
    {"name": "Mira", "role": "backend-engineer", "repo": "company-os", "repo_id": "f00dfeed0001",
     "task": "TF-07", "task_title": "Staffing config gains a per-role advisor ...",
     "phase": "working", "elapsed_s": 1462, "usd": null, "flag": null}
  ]
}
```

**Field notes:**
- The task states, in flow order, are PLANNED → READY → IN_PROGRESS → IMPLEMENTATION_READY → MERGED → DONE. ESCALATED and BLOCKED are side states. ABANDONED is a dead end.
- `phase` is one of `working`, `waiting` or `reviewing`.
- `flag` is `STUCK`, `EARLY` or null.
- Agent `name` is a stable generated first name, so the same agent always gets the same name.
- Roles are:
  - `backend-engineer`, `frontend-engineer` (builders).
  - `code-reviewer`, `qa-engineer`, `security-reviewer` (gates).
  - `product-designer`.
- Live spend per agent is unknown while it runs (`usd: null`). Spend is "settled" when an agent exits.

**Per repo:** `GET /api/repo/<id>/pipeline` returns the task graph.

```json
[{"id": "WB-03", "title": "Web command center screens", "status": "DONE",
  "gates": {"review": true, "security": true}, "deps": ["WB-02"]}]
```

The graph can contain cycles and missing dependencies. Label them; don't crash on them.

**Being built now:** `GET /api/history?days=14` returns time series built from the event log.

```json
{"days": [{"date": "2026-12-15", "repo": "company-os", "done": 6, "started": 9,
           "gate_pass": 14, "gate_fail": 4, "spend_settled": 12.80, "worker_minutes": 412}],
 "transitions": [{"task": "TF-06", "from": "IN_PROGRESS", "to": "IMPLEMENTATION_READY",
                  "at": "2026-12-15T13:02:10Z"}],
 "workers": [{"actor": "backend-engineer-06", "role": "backend-engineer", "task": "TF-06",
              "start": "2026-12-15T12:40:00Z", "end": "2026-12-15T12:52:31Z", "usd": 0.34}]}
```

## The one action

**Resolve an escalation.**
1. The user picks one of `esc.options`.
2. The page calls `POST /api/resolve` with `dry_run: true`, which returns `{argv, cwd}`.
3. A confirm dialog shows the exact command and the repo folder.
4. "Run" sends the real call, which returns `{ok, exit, last_line}`.

Only one resolve runs at a time. Everything else is read-only.

## Directions already explored

`WEB-V2-DIRECTIONS.md` in this folder describes three:
1. **Mission Control.** An ops console in the style of Linear, Vercel or Grafana.
2. **The Floor.** A pixel office where agents are characters at desks.
3. **Newsroom.** An editorial briefing.

The PM recommends Mission Control now and The Floor later, as a second skin over the same JSON.

## What to deliver

These are ordered by how easily we can build from them.
1. **Static HTML + CSS mockups per screen.** Hard-code the sample JSON above. Use the same class names you would use in production. No external assets.
2. **The visual system.** Colour tokens for light and dark, the type scale, spacing, and the chart styles (line, bar and stacked bar) with their states.
3. **Screens:**
   - **Home.** It answers questions 1–4 at a glance.
   - **Needs you.** The queue and the resolve dialog.
   - **Agents.** The live view, plus a timeline built from `workers`.
   - **Repo.** The flow chart and the pipeline graph.
   - **States for each screen:** empty, loading, a repo that failed to read, and stale data.
4. **Agent identity.** How an agent looks, built from `name` and `role` only: an avatar or sprite system and role colours.

Hand the files back. The builder agents will port them to `tools/company/webcc/static/` against the live API.
