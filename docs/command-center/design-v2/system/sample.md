# The sample portfolio

Every specimen and screen in this system is drawn from one declared dataset, so the same repo, the same agent and the same escalation appear with the same numbers wherever you meet them. **It is sample data, not a reading of anyone's machine.** The shipped app still obeys the rule in the brand book: it prints no figure that is not in the payload, and renders `—` where a field is null.

Five records in it are the brief's own and are reproduced exactly — the `finos` repo summary, the agent `Mira` on `TF-07`, escalation `ESC-038`, pipeline node `WB-03`, and the 15 December history row for `company-os` (6 done, 9 started, 14 gate passes, 4 fails, $12.80 settled, 412 worker minutes). Everything else below is invented to fill the shape.

## The portfolio

14 repos registered; 7 have been read.

| Repo | Live tasks | Agents | Blocking | Open | Today | State |
|---|---|---|---|---|---|---|
| finos | 68 | 2 | 4 | 7 | $3.42 | read 2s ago |
| company-os | 83 | 2 | 0 | 3 | $12.80 | read 1s ago |
| atlas-ui | 46 | 2 | 1 | 5 | $6.95 | read 3s ago |
| webcc | 16 | 1 | 1 | 1 | $1.64 | read 1s ago |
| ledger-sync | 47 | 1 | 0 | 2 | $2.10 | read 2s ago |
| orc-runner | — | — | — | 2 | $0.88 last good | unreadable, stale 8m |
| mktg-site | — | — | — | — | — | not onboarded |

Totals: **6 blocking, 18 open, 7 agents running, 1 stuck, $27.79 settled today.** Those are the figures the Home state line and the tab badge are built from; if you change one row, change them too.

## The agents

Seven running, sorted the way the app sorts them — STUCK, then EARLY, then longest elapsed.

| Name | Role | Repo | Task | Phase | Elapsed | Flag |
|---|---|---|---|---|---|---|
| Reva | code-reviewer | webcc | WB-09 | reviewing | 49:56 | STUCK |
| Pike | security-reviewer | ledger-sync | LS-12 | reviewing | 03:57 | EARLY |
| Tess | product-designer | atlas-ui | AU-19 | working | 37:20 | — |
| Mira | backend-engineer | company-os | TF-07 | working | 24:22 | — |
| Osmo | frontend-engineer | atlas-ui | AU-21 | working | 18:25 | — |
| Juno | backend-engineer | finos | FN-45 | working | 12:40 | — |
| Dalia | qa-engineer | finos | FN-44 | waiting | 06:58 | — |

The seven names cover all six roles, which is why the set is seven: a specimen that shows role colour has to show every role. Elapsed times are measured from `read_at`, not from the wall clock.

## The queue

Seven items shown of 18 open: six blocking, ranked oldest first, then `ESC-038`.

| Rank | Repo | Id | Kind | Age | Need |
|---|---|---|---|---|---|
| 1 | finos | ESC-035 | approval | 2h 14m | Approve dropping the legacy costs table before FN-38 merges |
| 2 | finos | ESC-036 | decision | 1h 52m | FN-39 and FN-40 both touch the ranker; pick which lands first |
| 3 | atlas-ui | ESC-041 | decision | 1h 27m | Two gates disagree on AU-17; pick the verdict that stands |
| 4 | finos | ESC-039 | approval | 48m | Approve the schema migration on FN-40 before merge |
| 5 | webcc | ESC-040 | decision | 32m | WB-09 has stalled 50 min; keep waiting or reassign |
| 6 | finos | ESC-037 | question | 24m | Which branch should FN-42 target |
| 7 | company-os | ESC-038 | decision | 1h 9m | Pick the web command center v2 direction |

The age bar is a rank, not a clock: the oldest open item fills it, and everything else is a fraction of that. `ESC-035` at 2h 14m is the full bar.

## The history

Fourteen days to 15 December, portfolio-wide. The 7-day median settled spend is **$14.25**, and six of the fourteen days ran above it.

| Day | Done | Started | Pass | Fail | Settled | Worker min |
|---|---|---|---|---|---|---|
| 12-02 | 6 | 9 | 13 | 3 | $11.40 | 318 |
| 12-03 | 9 | 7 | 17 | 2 | $14.60 | 402 |
| 12-04 | 4 | 11 | 11 | 5 | $12.25 | 355 |
| 12-05 | 12 | 9 | 22 | 4 | $19.80 | 520 |
| 12-06 | 2 | 3 | 5 | 0 | $4.15 | 126 |
| 12-07 | 1 | 2 | 2 | 0 | $2.90 | 61 |
| 12-08 | 10 | 14 | 20 | 7 | $21.35 | 604 |
| 12-09 | 7 | 6 | 15 | 2 | $13.60 | 388 |
| 12-10 | 14 | 12 | 26 | 5 | $24.20 | 668 |
| 12-11 | 9 | 10 | 19 | 3 | $16.45 | 471 |
| 12-12 | 6 | 7 | 13 | 4 | $11.95 | 330 |
| 12-13 | 4 | 3 | 8 | 2 | $6.30 | 205 |
| 12-14 | 8 | 9 | 17 | 5 | $14.25 | 408 |
| 12-15 | 11 | 16 | 26 | 7 | $27.79 | 712 |

The two low days, 12-06 and 12-07, are a weekend. They are in the set on purpose: a throughput chart that never dips teaches the wrong thing about the shape of this data.

## The pipeline

`webcc`, eight tasks, including the two cases the real graph produces and a viewer must survive.

```
WB-01  Server, verbs, Host and Origin checks        DONE   R✓ Q✓ S✓
  WB-02  Client core: shell, nav, polling           DONE   R✓ Q✓ S✓
    WB-03  Web command center screens               DONE   R✓ Q○ S✓
      WB-07  Agent identity: avatars and role colours   READY
      WB-05  Flow strip and throughput sparkline    IMPLEMENTATION_READY  R✓ Q✗
        WB-09  Pipeline tree collapses done subtrees  BLOCKED   ? WB-12 (missing)
  WB-04  History endpoint folds the event log by day  IN_PROGRESS  R✗
    WB-08  Accessibility pass across every chart    PLANNED   ↺ WB-08 (cycle)
```

`WB-12` is named as a dependency and is not in the task list. `WB-08` depends on itself. Both are drawn, labelled and stepped over.

## Changing it

The dataset lives in one place per surface: the specimens are generated from it, and the screens carry it inline. If you add a repo or an agent, update the totals above in the same edit — a state line that disagrees with its own board is worse than no state line.
