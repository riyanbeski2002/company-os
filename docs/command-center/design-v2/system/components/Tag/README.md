The small status marks: agent flags, data freshness and worker phase.

**You provide** `flag` (`STUCK`, `EARLY` or null), the seconds since `read_at`, and `phase` (`working`, `waiting`, `reviewing`, or nothing derivable).

**Composition.** `cc-chip` with `--stuck`, `--early`, `--blocking` or `--stale`; `cc-freshness` for the read counter, with `--paused` while `document.hidden` stopped the poll; `cc-phase` with `--working`, `--waiting`, `--reviewing` or `--unknown`, each printing the word beside its mark.

**Do**
- Count the freshness up on the client between polls, and leave it alone on a 304 — nothing was re-read.
- Show `stale Ns` only at 10 seconds and over, and dim that row's numbers rather than hiding them.
- Keep the flag words identical to the terminal Status screen.

**Don't**
- Don't draw a chip for a null flag, and never a green "healthy" dot. Absence is the signal.
- Don't animate the freshness counter or the phase mark. The only looping animation in the app is the Run spinner.
