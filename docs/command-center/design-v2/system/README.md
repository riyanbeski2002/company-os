The visual system for the Company OS web command center — the one screen that answers *what needs me*, *who is doing what*, *is work flowing*, *what has it cost* and *how did this get here*. It is served from `127.0.0.1` as static files under a CSP of `default-src 'self'; script-src 'self'`: plain HTML, CSS and vanilla ES modules, no framework, no build step, no CDN, no webfont.

Build the ops-console direction (Mission Control). Every token and class here is also what the pixel-office skin would read, because both skins consume one `/api/portfolio` payload: keep agent identity, flow colour and state language in this system rather than in a screen.

## Content fundamentals

- **Write the state, not a greeting.** The top line of Home is one sentence assembled from counts: `2 need you · 5 running · 1 stuck`. Separate clauses with `·`. Never a welcome, never a time of day.
- **Sentence case everywhere** — headings, buttons, tabs. The only uppercase is `section` headings (set by `.cc-section`) and the state and flag words that come from the API verbatim: `IMPLEMENTATION_READY`, `STUCK`, `EARLY`. Print API states with their underscores intact; they are identifiers, not prose.
- **In UI copy, never say "quiet", "real", "seamless", "powerful" or "intelligent".** Never use an emoji. Never use a sparkle. (These guidelines may use "real" as a plain adjective about data; a screen may not.)
- **Nouns the user already uses:** repo, task, agent, gate, escalation, blocking, stuck, settled. Call the money "settled spend" every time it is shown, because live spend is unknown while an agent runs.
- **Numbers are never invented.** A figure appears only if a field carries it. Where a field is null, missing, or not yet built, render the em dash `—` in `ink-faint` with the same width the number would take. Never a zero, never an estimate, never an average Claude worked out.
- **Say what is derived.** Inbox rank by impact, the worker phase, and the `done/started` history are derived or pending; label them (`impact · heuristic`, `phase unknown`) rather than presenting them as measurements.
- **One primary action per row and per screen.** Resolving an escalation is the only write in the app. Everything else is read-only, and no read-only control may look like a button.

## Visual foundations

### Colour

Two themes, `dark` first; follow the OS with `prefers-color-scheme` on `<html>` and let the ⋯ menu override it.

**The field is neutral and there are two hues.** Gold is the signal: focus, links, the selected row, work in progress, a day above the median. Red is the alarm: blocking, stuck, gate fail, a repo that will not read. Everything else — surfaces, text, gridlines, finished work, five of the six task states — is a step on one neutral scale.

That is the whole scheme, and it is the point. The previous version had eleven hues carrying meaning on one screen: a flow strip in five colours, six role colours, an amber warn beside a red danger beside a green ok. At a glance none of them meant anything, because everything was coloured. Now a glance finds gold and red, and those are the only two things that ever need you.

- Ground the page in `surface-000`. `surface-100` appears twice per screen at most — the queue and the dialog, the two things you act inside. Row hover is `surface-200`, the selected row `surface-sel`.
- `accent` is the text step of the gold and `accent-fill` the fill step; `danger` and `danger-fill` the same for red. A fill needs 3:1, text needs 4.5:1, and in the light theme those are not the same value — that is why each has two.
- **Colour is never the only signal.** Every status carries its word or glyph: `✓` pass in `ink`, `✗` fail in `danger`, `○` not run, `STUCK`, `stale 8m`. Gate pass is not green; a passed gate is simply not a problem, and the tick says so.
- The one band that could be confused with another is `flow-gate` beside `flow-running`, so it is drawn as a 45° hatch rather than given a hue. Held work looks held, and the texture survives any colour vision.
- Tint one row per screen: the one the keyboard is on. A blocking row sits under a heading that says Blocking — it does not also need a tint, a chip and a bar.

### Layout

**Twelve columns, one gutter, one rule weight.**

- Every multi-column layout is a span of `.cc-grid`: Home is `cc-span-7` and `cc-span-5`, its chart band `cc-span-8` and `cc-span-4`, Repos is two full-width groups stacked. There are no ad-hoc percentages, and there is no equal-thirds layout in the system — weighted columns say which side matters.
- **Rows carry no rule.** They are separated by `size-row` height and a `surface-200` hover. The only hairlines on a screen are under a group heading and under a table header; twenty rules down a board was most of what read as noise.
- A group is a heading, that one hairline, and its content, with `space-2xl` to the next group. Rhythm does the work a border used to.
- At most three `micro` fragments on a row's meta line. A fourth belongs on the second line or inside the opened item.
- Under 1320px every span collapses to full width in source order.

### Type

**IBM Plex Sans and IBM Plex Mono**, shipped as five woff2 files under `fonts/` and declared by `tokens.json`. They are here because the CSP forbids a webfont and because Plex was drawn for exactly this: a sans and a mono built on one skeleton, so a line that mixes a repo name with an elapsed time still sits on one baseline, and numerals that stay distinct at 11px. Nothing loads from a network. The stacks fall back to `ui-sans-serif` and `ui-monospace` if a file is missing, and the layout survives it.

`--font-sans` for words, `--font-mono` for data. The split is the system's voice — **if it came out of the API as a measurement, an id or a command, it is set in mono.**

`state-line` once per screen at the top of Home. `title` once per screen. `section` for group headings. `body` is the default; `body-strong` for the name you scan for in a row; `small` for the second line of a row; `micro` for column headers, chip labels and units.

`figure` for a single headline number; `num` for every number in a table cell; `id` for `TF-07`, `ESC-038`, `f00dfeed0001`; `code` for the argv and cwd in the resolve dialog and nothing else; `tick` for chart axis labels. Give every numeric cell `font-variant-numeric: tabular-nums` (`.cc-num` does it) and right-align it so columns compare down the page.

### Spacing, radius, borders, shadow

A 2/4/6/8 base: `space-2xs` through `space-4xl`. Table cells take `space-md` vertical and `space-lg` horizontal. Panels take `space-xl` inside and `space-2xl` between. The page gutter is `space-2xl` at 1280px and `space-3xl` at 1600px and up; content stops at `size-page`.

Radii stay small and technical: `radius-sm` for chips, `radius-md` for controls, `radius-lg` for panels and the dialog. `radius-pill` only for the phase dot and the product-designer avatar.

Only two shadows exist, `shadow-dialog` and `shadow-pop`, and nothing but the resolve dialog, the chart tooltip and the ⋯ menu may use them. Rows, panels and charts are separated by `line` and space.

### States and focus

Every interactive element needs a visible `:focus-visible` ring: a 2px solid `accent` outline with a 2px offset, never a glow, never removed. Tab order follows reading order; `j`/`k` move the queue selection and `Enter` opens a resolve, with the selected row taking `surface-sel` and a 2px `accent` marker in the gutter.

Four data states are mandatory on every panel — loading, empty, repo error, stale — and they are defined once in the Data states section. Build them before the happy path: at 14 repos one of them is on screen most of the time.

### Motion

Motion signals a change in data and nothing else: a row entering or leaving, an elapsed counter ticking each second, a flag turning STUCK pulsing once. 120ms, `ease-out`, opacity and transform only. No loop, no spinner on the page itself (the Run button is the single exception), no animated graph. Wrap every transition in `@media (prefers-reduced-motion: no-preference)`; under reduced motion the data still changes, instantly.

## Flow and status language

The API's nine task states collapse into five flow buckets for any chart. State chips keep the full state word; only charts bucket.

| Order in the strip | Bucket | States | Token |
|---|---|---|---|
| 1 | Stuck | `ESCALATED`, `BLOCKED` | `flow-stuck` — red |
| 2 | Running | `IN_PROGRESS` | `flow-running` — gold |
| 3 | Awaiting gate | `IMPLEMENTATION_READY` | `flow-gate` — neutral, hatched |
| 4 | Shipped | `MERGED`, `DONE` | `flow-shipped` — mid neutral |
| — | Backlog | `PLANNED`, `READY` | `flow-backlog`, the unfilled track |

Draw the strip in that order every time. Stuck comes first because it is what the eye should hit. Shipped is a dim neutral on purpose: finished work should not be the brightest thing on a board. Backlog is not a hue at all: it is the empty remainder of the track, so a repo with a long backlog reads as a bar that has not filled up. Its count goes in the legend like every other bucket.

`ABANDONED` is in no bucket. It is drawn with `flow-abandoned` under a 45° hatch, excluded from the flow strip's total, and reported as a separate count so a dead end never looks like throughput.

Gate marks use the terminal app's own glyphs, so the two surfaces read alike: `R✓ Q○ S✗` — review, QA, security; `✓` satisfied in `ink`, `✗` failed in `danger`, `○` not run in `ink-faint`. A graph cycle is `↺ TF-09 (cycle)` and a missing dependency is `? WB-99 (missing)`; label them, never crash on them.

## Iconography

**There is no icon set and no logo.** The sources ship neither, so nothing here draws one. Identity is carried by the type, the role shapes and the glyph vocabulary above, plus `▸` before a status, `·` between clauses and `⋯` for the overflow menu. Chart marks are inline SVG drawn from tokens; they are the only SVG in the app. If an icon set is ever adopted, add it here first — do not let a screen introduce one.

## Untrusted text

Agent-written text — task titles, escalation needs, options, repo names, `last_line` — is untrusted. Put it on the page with `textContent` only, never `innerHTML`, and never interpolate it into a selector, a URL or a template string that becomes markup. Truncate with CSS (`.cc-clip`), not by cutting the string, so the title attribute can still carry the whole value.

## Styling under the CSP

`default-src 'self'` covers styles, so the page has no inline `<style>` and no `style=` attribute in markup. All styling lives in one stylesheet. Geometry that depends on data — a bar's height, a strip segment's width, a timeline bar's offset — is set from JS with `el.style.setProperty('--seg', …)`, which CSSOM allows and the CSP does not block; the stylesheet reads the custom property. Every component here follows that pattern, so the previews and the shipped app share their CSS exactly.

## Intentional, not generated

A page looks generated when nobody decided what mattered. These are the decisions, as rules a reviewer can check:

- **One surface change per screen.** `surface-100` marks a container you can act inside — the queue, and the dialog. Every other group is `cc-group`: a heading, a hairline, content. There is no card around a heading and a table. A screen with two panels on it has one too many.
- **No equal thirds, ever.** There is no three-column class in this system. Columns are weighted (`cc-grid--home` is 60/40, `cc-grid--band` is 2:1) because one of them is more important and the layout should say which. Three identical panels in a row is the shape a page takes when that call was never made.
- **No coloured left edge on a card.** A failed read is a line of `danger` text with a rule under it. The two inset 2px markers that remain — keyboard selection, and `STUCK` on a timeline bar — mark one row's state in a list, which is what that device is for.
- **One number, one place.** A figure appears on exactly one screen. Settled spend is on Home; worker minutes are on Agents. A number repeated across panels is filler dressed as a dashboard.
- **No shadow outside the dialog, the tooltip and the menu.** Depth is not decoration here; the three things that float are the three things that are actually above the page.
- **The largest text is a sentence, not a label.** `state-line` carries real counts in a readable clause. No eyebrow above it, no pill, no chip, nothing between it and the top of the content.
- **Motion only where data changed.** No shimmer, no page spinner, no pulsing dot. The elapsed counters tick, a row enters, a new flag pulses once.

Audit per screen, as built: Home, one panel (the queue), one weighted split, no boxes in the right rail. Needs you, one panel (the queue) plus the dialog, which is the single permitted modal. Agents and Repos, no panel at all. If a screen gains a second panel or an equal-thirds row, that is the thing to question first.

## Class names

Classes are flat and prefixed `cc-`, with a `--modifier` suffix: `.cc-row`, `.cc-row--blocking`, `.cc-chip`, `.cc-chip--stuck`. They are the names to ship — port `components/bundle.css` to `static/style.css` unchanged and the previews in this system become the screens.

## Sample data, and the rule it does not break

Every specimen and screen here is drawn from one declared fictional portfolio — 14 repos, 7 agents, 18 open escalations, 14 days of history — set out in full in the Sample portfolio section. Five of its records are the brief's own and are reproduced exactly; the rest is invented so that a specimen shows what a full board looks like.

That is a statement about **this reference**, not a licence for the app. The shipped client still prints no figure that is not in the payload, and renders `—` in `ink-faint` wherever a field is null. The specimens show the loading, stale, unreadable and empty states on real-looking data precisely so that those states can be designed rather than discovered.

## How a specimen is presented

Every component page uses the same frame, so the Components view reads as one document: a `sp__h` heading in the system's own `section` style over a hairline, content under it, and at most one `sp__note` line of prose below. No bespoke labels, no explanation crammed into a heading, no second type scale. A specimen that needs more than one note line needs a shorter specimen or a longer README.
