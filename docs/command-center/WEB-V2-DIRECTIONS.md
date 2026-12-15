# Web v2: three directions and a recommendation

**Starting facts.** I read WEB-API.md and listed the client files. I did not re-read the JS or CSS.
- Today's payload has no time dimension. `/api/portfolio` is a snapshot and `/api/repo/<id>/pipeline` is a task graph. Every trend or "what happened today" visual therefore needs one new endpoint, and each direction below uses it.
- `AgentCard.usd` is always null. Spend exists only as `settled_spend_today` per repo and as per-worker-exit cost in the event log. "Who cost what" is a history question, not a live one.
- Agents have `name` and `role` but no portrait or personality. Any look I give them is generated from `name` and `role`, which is presentation, not data. Any words they "say" must be quoted from `task_title`, `phase`, `esc.need` or an event.

**New endpoint shared by all three: `GET /api/history?days=N`.**
- It returns per-day, per-repo buckets: tasks done and started, gate pass/fail counts, settled spend, and worker-minutes.
- It also returns a per-task state-transition list: `{task_id, from, to, at}`.
- It is derived from `events.jsonl`, read-only, with the same ETag and no-store rules as the others.
- It is about 1 task on the Python side. I estimate it at S–M.

---

## 1. "Mission Control" — polished ops console
**Concept.** A dense, calm, keyboard-first dashboard where the first screen answers "do I need to act?" in under two seconds. It feels like Linear crossed with Vercel's deploy page and Grafana's panel grid.

**Home screen.**
- **Top strip:** one sentence of state, built from real counts, e.g. "2 need you · 5 running · 1 stuck". It is the biggest text on the page and it is amber or red only when something is blocking.
- **Left, about 60%:** the "Needs you" queue, with the blocking escalation as a large card carrying its option buttons.
- **Right:** a "Now running" list, one row per worker with a live elapsed counter.
- **Below:** a row of three small panels, described next.
- **What moves:** elapsed timers tick, rows slide when a worker starts or exits, and a new escalation briefly highlights.

**Data visualisation.**
1. **Needs-you queue with age bars.** Answers "what needs me". Fields: `inbox[].esc.raised_at`, `blocking`, `rank`. Each item shows an age bar since `raised_at`.
2. **Flow strip per repo.** A horizontal stacked bar of `counts_by_state` (the states are TODO / IN_PROGRESS / REVIEW / DONE-style, shown as a proportional bar). It answers "is work flowing". Field: `counts_by_state`.
3. **Throughput sparkline.** Tasks done per day over 14 days. It answers "is it flowing or stuck" over time. Field: `/api/history` `done_by_day`.
4. **Spend today vs. 7-day median.** Answers "what did today cost". Fields: `settled_spend_today` and history spend. It is a single number with a bar, not a chart. Label it "settled", because unsettled work is not counted.
5. **Worker timeline (Gantt-lite).** Each running or recent worker is a bar from start to now or exit, coloured by `flag`. It answers "who is doing what, and who is stuck". Fields: `elapsed_s` and history worker start/exit.

**Personification.** Light touch. Each agent gets a generated monogram avatar, deterministic from its name (stable colour and shape). It shows the role as a label and a phase dot (reviewing / waiting / working). The activity line is the real `task_title`. There are no speech bubbles.

**Interaction and motion.**
- `j/k` moves through the queue and `Enter` opens a resolve. The existing dry-run confirm dialog stays unchanged.
- Motion only signals change: a row enters, a timer ticks, and a stall flag pulses once.
- Honour `prefers-reduced-motion`.

**Cost.**
- About 6–7 tasks: the history endpoint, a design token pass, the home rebuild, the flow strip, the sparkline and spend panel, the timeline, and an accessibility pass. Size is M–L.
- Dependency: none. Inline SVG is enough for these five visuals, and no build step is needed.

**Risk.** It can still read as "a nicer table", which is Riyan's actual complaint. It improves clarity but does little for "personification" and "sense of a company at work". It scores best on UX and worst on delight.

---

## 2. "The Floor" — living company office
**Concept.** The home screen is a top-down office where each repo is a room and each agent is a small character at a desk. It feels like a management sim (Two Point Hospital, Habbo-style pixel offices) or Gather.town, with real status on top.

**Home screen.**
- **Biggest element:** the floor plan, a canvas or SVG grid with one room per repo.
- **Agents:** each agent sits at a desk, with its sprite posed by `phase`:
  - typing for working,
  - looking at the clock for waiting,
  - holding a clipboard for reviewing.
- **STUCK and EARLY:** a stuck agent gets a red "!" and is shown slumped at its desk.
- **Escalations:** a blocking escalation is a flashing note or phone on the repo's door. Clicking it opens the resolve dialog.
- **What moves:** sprites animate by phase, and a worker start or exit makes an agent walk in or out of the door. These animations are driven by event-log transitions.
- **Needs-you tray:** a persistent strip along the bottom, so the queue is never hidden behind the map.

**Data visualisation.** The charts here are physical metaphors, and each must still have a plain-text fallback for AA.
1. **Desks occupied and empty** answers "who is doing what". Fields: `agents[]` and `running_workers`.
2. **Door notes** answer "what needs me". Fields: `inbox` and `blocking_escalations`.
3. **Conveyor of task cards** between rooms answers "is work flowing". Fields: `counts_by_state` and the pipeline `deps`.
4. **Wall clock and ledger:** a daily spend ledger plus a tiny done-today tally. It answers "what did today cost". Fields: `settled_spend_today` and history.
5. **Room lights:** dim if `last_activity` is old, bright if recent.

**Personification.**
- This is the strongest direction on identity. Each agent has a name, a role-based outfit or tool (a reviewer holds a magnifier), and a nameplate.
- The speech bubble shows only quoted real text, such as `task_title`, an escalation `need`, or the last event label. It is truncated and never paraphrased.
- Visual traits come from a hash of the name, so no data is invented.
- Idle agents are shown as empty desks. Do not fake idle chatter.

**Interaction and motion.**
- Click an agent to open a side panel with its task, elapsed time, and flag. Click a room to open the Pipeline for that repo.
- Motion carries information: walking means start or exit, and typing means working. A "list view" toggle must exist for keyboard and screen-reader users, and the animation must stop under reduced-motion.

**Cost.**
- About 10–12 tasks: sprite art or generated SVG, a layout engine, a state-to-pose mapper, event-driven transitions, a fallback list view, an accessibility audit, and the history endpoint. Size is L–XL.
- Dependency: none strictly. Canvas or SVG is hand-rolled. The pixel art is the real cost, not code.

**Risk.**
- It is the most likely to look childish in a work tool, or to hide information behind the metaphor.
- Rooms stop scaling past about 6 repos.
- The animation budget can swallow the schedule.
- Accessibility is hard, because a canvas scene is not natively readable, so the list-view parity is mandatory.
- A poor sprite style would produce the opposite of the stated goal.

---

## 3. "Newsroom" — editorial live briefing
**Concept.** The home screen is a front page that reads like a status newspaper or a Bloomberg-terminal-meets-Stripe-Press layout. A headline states what matters and a story-per-repo layout follows. It feels like a morning briefing rather than a dashboard.

**Home screen.**
- **Biggest element:** a headline written from real state. It is a template over fields, not generated prose, for example "Two decisions block `company-os`; one worker stalled 41 min." It is the largest type on the page.
- **Below:** a three-column layout. Column one holds the decisions needed (the resolve cards). Column two holds each repo as a "story" with a small chart. Column three is a "wire" of the last 20 events, such as "REV-12 gate passed, 09:41".
- **What moves:** the wire scrolls in new events at the top. Nothing else animates.

**Data visualisation.**
1. **Decision cards** answer "what needs me". Fields: `inbox`.
2. **Cumulative flow diagram per repo** (stacked area of task states over time). It is the best answer to "is work flowing or stuck", because a widening band shows a bottleneck. Fields: history transitions.
3. **Spend bar chart** by day and by repo. It answers "what did today cost". Field: history spend.
4. **Cycle-time dots** for tasks, plotted by completion date, with the median line. This shows "how long things take" and outliers. Fields: history transitions.
5. **Dependency graph** (the existing Pipeline) in a compact form, with blocked paths highlighted. Field: `pipeline deps`.

**Personification.**
- Agents appear as bylines and quoted wire lines: "reviewer-2 · REVIEWING WB-04 · 14 min". There is no sprite.
- It is the least personified direction. It feels like a company through narrative, not character.
- The risk of a template headline is sounding robotic. Keep the headline plain and factual.

**Interaction and motion.** Keyboard-driven and mostly static. Charts have hover tooltips that duplicate into a data table (for AA). The wire is `aria-live="polite"`, throttled.

**Cost.**
- About 7–8 tasks: the history endpoint (the heaviest, because the cumulative flow chart needs full transitions), the headline template, the cumulative flow and cycle-time charts, the wire, and the type system. Size is M–L.
- Dependency: none needed. Inline SVG still works. A small vendored chart lib (uPlot, about 45 KB, MIT) would be justified only if time-series volume grows, and it is not required.

**Risk.** It reads as dense, and it has the best data visualisation but the weakest "sense of a company". The headline template can mislead if the rules are sloppy, for example if it says "stalled" without a `flag` behind it.

---

## Recommendation: Mission Control now, with a sprite layer on top later

I would build **Direction 1**, and design its Agents panel so it can become Direction 2's floor later.

**Why this one.**
- Riyan's complaint covers five things: UI, UX, data visualisation, personification and presentation. Direction 1 fixes the first three with the least risk and the fewest unknowns. It uses data that already exists plus one history endpoint.
- Direction 2 gives the most identity but carries the worst risk and cost. It also depends on a sprite style nobody has decided, and a wrong style would sour the whole product.
- Direction 3 has the best charts, but the cumulative flow chart is the main reason to build it, and Direction 1 can adopt that chart as one panel. Its headline sentence is also worth copying into Direction 1's top strip.

**How to cover "personification" without Direction 2's cost.**
- Do it in stages. Stage 1 ships the monogram avatars, role labels, phase dots and real-title activity lines.
- Stage 2 swaps the monograms for sprites, using the same agent data, once a sprite style is chosen.
- Stage 2 is the "Phase C" pixel office, and nothing in Stage 1 blocks it.

**Decision for Riyan.** Does he want the personification to be strong, even at the cost of a child-like look, or restrained? If strong, Direction 2 moves up, and I would then run a short sprite-style study with 2–4 named styles before any build.

**Binding constraints, all directions.**
- No fabricated data. Every label comes from a field, and the headline and speech lines come from templates over real fields.
- WCAG AA. Every chart has a text or table equivalent, no information is colour-only, and there is a reduced-motion path.
- Token and security model are unchanged. Rendering uses `textContent`, there are no inline scripts, and the CSP stays. The new endpoint is GET-only.
- New client files must be added to `STATIC_FILES` in `server.py`.

**Not done.** I did not inspect the current client's rendering, and I did not check `portfolio.py` or the event log schema. Before building, confirm that the event log really carries gate verdicts, state transitions and per-exit cost with timestamps, since `/api/history` depends on it.