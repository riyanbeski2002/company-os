# Web command center v2: the design (source of truth for the build)

Made by Riyan in Claude Design (`/design`), exported 16 Dec 2026, from the brief in
`../DESIGN-BRIEF.md`. Direction: Mission Control (ESC-038). Builders port it; they do not
restyle it.

- `system/`: the visual system. `README.md` holds the rules (colour, layout, type, motion,
  flow buckets, untrusted text, CSP styling). `tokens.css` and `components/bundle.css` ship
  as the app's stylesheet. `api/components/*.md` documents each component's inputs;
  `components/*/preview.html` shows it. `identity.md` covers agent avatars, `charts.md` the
  charts, `states.md` the loading, empty, error and stale states, `sample.md` the declared
  sample data.
- `system/fonts/`: IBM Plex Sans and Mono (woff2), under the SIL Open Font License 1.1
  (`OFL.txt`). Ship the licence with the fonts.
- `screens/`: the artboards (Home dark and light, Needs you, Agents, Repos). View them with
  `python3 -I -m http.server` in this folder. `_runtime/` is Claude Design's viewer only;
  nothing in it ships.

The sample data in these files is a declared fiction for the reference. The app prints only
figures from the API, and `—` where a field is null.
