# Company OS: a first-principles review

*19 Nov 2026. Evidence:*
- *the finos event log (13,172 events, 17 Aug–19 Nov, 290 merged tasks) and company-os's own log;*
- *a full inventory of the repo (71 problems, 11,185 lines in `tools/company`, 24,471 words of agent prompts);*
- *every recorded lesson and correction: 357 LESSON_RECORDED events across 8 repos, about 194 lessons from 223 auto-memory files and every `lessons.md`, and 144 genuine corrections out of 2,636 messages Riyan typed across all sessions.*

*Every number was computed from those sources. Where one can't be computed,
the review says so. Part 3 is what the lessons and corrections added; it
changed several of Part 2's verdicts. Part 4 is the redesign.*

*Revised 20 Nov after an independent Opus critique (`archive/verification/OPUS-CRITIQUE.md`). It corrected the November trend (a denominator artifact), the idle-time framing and the redesign's scope. Corrections are marked **[corrected]**.*

---

## Part 1: The core problem

### What outcome must exist?

> Riyan's portfolio of projects advances, every change is **verified**, and
> his time goes to **decisions**, not scheduling.

NORTH_STAR says the same thing in one sentence. The measure it names is
"how much of Riyan's day is spent deciding, versus scheduling". That is the
outcome. Workers, gates, PMs and officers are proposed solutions to it.

### Facts, constraints, assumptions, decisions

**Facts** (verifiable):

| # | Fact | Evidence |
|---|---|---|
| F1 | An LLM worker is fast and cheap per attempt. | Median worker time on a merged finos task: **0.23 h**. Estimated cost per merge: **$2–6** in Aug–Oct. |
| F2 | Worker output is plausible, not proven. | 18% of gate verdicts fail. 99 gates (14%) ended with no verdict at all. |
| F3 | Only executable signals can be trusted: diffs, exit codes, independent review. | The self-certification incidents in the README. |
| F4 | LLM sessions forget, and sessions die. | Lost the gate_services design after a reboot (today). |
| F5 | Riyan's attention is finite and not continuously available. | Escalation resolution: median 2.1 h, **p90 170 h**. |
| F6 | **Work on a task is mostly waiting.** **[corrected]** | Over 270 merged finos tasks: median lead time **12.1 h**, median worker time **0.22 h**, **median idle share ≈98%**. The tail is long: quartiles are 2.0 / 12.1 / 48.7 h; 21% merge within an hour; 35% are over 99% idle. The first draft said ">99% for every task", which overstated it. |

**Constraints** (must be respected):

- No unverified merge.
- No agent certifies its own work.
- Risky changes get independent review.
- Secrets and production are protected.
- Irreversible actions, spend and real-world actions need Riyan.

**Assumptions** the current design rests on, tested against evidence:

| # | Assumption | Verdict |
|---|---|---|
| A1 | The bottleneck is worker correctness and coordination. | **Contradicted.** Processing is about 2% of lead time at the median (F6). Most of the engineering went into making the 1% safer, which was necessary, and little into the 99%. |
| A2 | An interactive PM session has to drive the loop. | **The likely cause of F6.** Work advances only while a PM session is alive and polling. V3 ("the PM runs the loop") is still unbuilt. |
| A3 | The right abstraction is an org chart: CEO, PM, engineers, officers. | **A design decision, not a constraint.** In practice, a "role" is a permission profile plus a prompt. The metaphor generates prose: 24,471 words of agent prompts, and 6,649 for the PM alone. |
| A4 | More mechanisms produce more reliability. | **Mixed.** The core invariants clearly work. But several mechanisms show **zero** use in the main live repo (Part 2). |
| A5 | Independence from any one vendor is needed now. | **A design decision.** The PM is still Claude-only, and one of the two non-Claude CLIs is parked. |
| A6 | Routing goals over a large catalog of external capabilities adds value. | **Untested.** 81 CAPABILITY_LOADED across all repos (3 in finos, mostly "you know it"), and 0 ROUTE_OUTCOME ever. The catalog is 105 repos, 12 GB, a 25k-line index, and 1,530 words of PM prompt on every turn. |

### The trend that matters **[corrected]**

| Month | Tasks created | Merged | Est. total spend | Escalations | Riyan events |
|---|---|---|---|---|---|
| Aug | 159 | 143 | $347 | 74 | 56 |
| Sep | 206 | 141 | $878 | 95 | 81 |
| Oct | 32 | 33 | $55 | 39 | 44 |
| Nov (to 19th) | 108 | **11** | $202 | 35 | 34 |

The first draft divided each month's launches and spend by its merges, and
reported a November "spike": 26.1 launches and $18 per merge. That was a
**denominator artifact**. November spent *less* than September. All 11
November merges went into a single integration branch (`m5/phase1-integration`)
while 109 tasks were created, so most of November's work is in flight, not
wasted. Per-month ratios count work in progress as waste.

**What November does show:** big batches and too much work in progress. A
whole milestone accumulates on one integration branch and is gated once at
the end. Merges come in bursts, and lead time is dominated by that batch.
Neither the first draft nor the plan proposed a limit on work in progress. The
right measurement is **per merged task, grouped by the month it was created**
(not per calendar month), with idle time split by what it waits on.

Over the same period, 77 company-os commits went mostly to harnesses,
providers, video, routing and installers, while output became bursty. That
still fits the local-optimization reading, but it's weaker than the first
draft claimed.

### The problem, restated

> **Verified work stalls between steps, because a human-attended session is
> what moves it forward. When it does move, failures caused by the
> environment get re-run at full price instead of stopping the line. And
> what the system *tells* Riyan isn't held to the evidence standard its
> workers are, so he supervises and operates it instead of deciding. Its
> learning loop turns each correction into more prompt text, which doesn't
> hold, rather than into a constraint, which would. Meanwhile, much of its
> growth went into capabilities whose value has never been measured.**

### What the system should be, from first principles

Strip away the metaphor and you get:

1. **A state machine over an event log.** This already exists, and is the
   best part of the design.
2. **A driver that advances every task whose next step is set by policy:**
   - IMPLEMENTATION_READY plus a green run starts the gate.
   - All gates passed starts integration.
   - No verdict gets one retry, then an escalation.

   No LLM is needed to make these decisions.
3. **LLM judgment only where judgment is irreducible:**
   - planning a goal into tasks
   - doing the work
   - reviewing the work
   - triaging a failure the rules can't classify
4. **Riyan only for policy exceptions:** spend, irreversible actions,
   real-world actions, real either/or choices. Escalations are batched.
5. **Four numbers that say whether it's working:**
   - lead time, and its idle share
   - cost per merged task
   - escalations per merged task
   - Riyan's touches per merged task

   Today none of these is computed. I computed them by hand for this review.

That is the guide's "policy-driven automation, exception-driven operations"
level. Today the PM sits at "workflow automation driven by a person": an LLM
reads a 6,649-word rulebook every turn and applies, by judgment, rules that
are mostly deterministic.

---

## Part 2: Every problem, from first principles

Verdict key:
- **Keep**: an invariant; the mechanism is right.
- **Simplify**: the requirement is real, the mechanism is heavier than it needs to be.
- **Redesign**: the requirement is real, the mechanism is the wrong shape.
- **Automate**: currently prose or manual, should be code.
- **Freeze**: no evidence of value yet; stop growing it until there is.
- **Eliminate**: the requirement doesn't hold, or something else already covers it.

### A. Correctness and evidence: the core of the product

| # | Underlying need | Classification | Verdict | Why |
|---|---|---|---|---|
| 1 | "Done" needs proof | Constraint | **Keep** | The whole product. 1,891 TEST_RUNs in finos. |
| 2 | No self-approval | Constraint | **Keep + fix** | Open gap: a worker can append raw lines to `events.jsonl`. That breaks the constraint, so it's a fix, not a feature. Make the log writable only through the CLI, e.g. sandbox `denyWrite`. |
| 3 | A pass must review something new | Constraint | **Keep + close the gap** | The SHA check works, but 5 lessons show passes on unchanged code anyway: a relaunched worker reports IMPLEMENTATION_READY against the HEAD it started from, and TEST_RUN overwrites earlier evidence. |
| 4 | A silent gate must not be silently re-paid | Fact (incident) | **Redesign** | Detection works: 99 events. But detection isn't prevention; turn it into stop-the-line (see E). Worse, a *refused* launch prints `ok:true` and emits nothing: 13 lessons across 6 repos. A gate that never ran is invisible. |
| 5 | Placeholder evidence | Constraint | Eliminate (scope) | It covers board notes only, and the board has zero uses (C31). It goes with the board. |
| 6 | Merge must not trust the worker | Constraint | Keep | |
| 7 | Already-red repos | Fact | Keep | Correct "no worse than baseline" framing. |
| 8 | A verify command must be able to fail | Constraint | Keep | |
| 9 | Repo fit to work on | Constraint | Keep | Preflight is cheap and catches real problems. |
| 10 | Progress is evidence, not a feeling | Constraint | Keep | |
| 11 | "Shipped" ≠ "worked" | Real need, untested mechanism | **Freeze** | 0 GOAL_DEFINED events in finos. Right idea, 530 lines, no usage. |
| 12 | Gates need real services | Fact (today) | Keep | Fixed today (82dc3ef). |
| 13 | Rendered media quality | Domain need | Keep (domain plugin) | Belongs to the video product, not the core (see I). |

### B. Isolation and security

| # | Underlying need | Classification | Verdict | Why |
|---|---|---|---|---|
| 14–15 | Workers stay in scope | Constraint | **Keep, simplify the layering** | Three layers (hook, OS sandbox, merge-time glob check). The OS sandbox and the merge check are the ones that can't be talked around; the hook mainly gives fast feedback. 193 ownership blocks in finos show it fires. Keep the hook as the feedback layer, not the security boundary. |
| 16 | No destructive or exfiltrating commands | Constraint | **Simplify** | The README itself says command-string patterns are easy to route around. The sandbox is the real control; keep a minimal pattern list as a speed bump only. Data gap: 560 BRANCH_GUARD_BLOCKED events with an empty reason, so whether they were real catches or friction is **unknown**. Record the reason. |
| 17 | Secrets stay out of transcripts | Constraint | Keep | |
| 18 | Guards in every session | Constraint | Keep | |
| 19 | Guards for non-Claude CLIs | Follows from A5 | **Freeze** | It only matters if multi-vendor is real (see I). |
| 20 | Hostile code under review | Constraint | Keep | |
| 21 | Third-party model data exposure | Follows from A5 | Freeze | Same reason as 19. |
| 22 | Pen-testing only authorized targets | Constraint | **Keep the rule, move the product** | The authorization check is core. The 43 MB pen_test skill and its 1,744-word agent are a separate product (VAPT) inside the delivery OS. It should be its own plugin, depending on core's authorization file. |
| 23 | Changes to governance get reviewed | Constraint | Keep | Extended today to `project.yaml`. |
| 24 | Read-only roles can't write | Constraint | Keep | Gap: a persona inlined for another CLI loses its frontmatter. Freeze along with A5. |

### C. Coordination and concurrency

| # | Underlying need | Classification | Verdict | Why |
|---|---|---|---|---|
| 25 | One consistent state under concurrency | Constraint | **Keep** | The event log is the best decision in the system. |
| 26 | A task isn't built twice | Fact (incident: 26.5% of tokens) | Keep | |
| 27–29 | No file collisions; contracts before dependents | Constraint | Keep | |
| 30 | Two PMs on one checkout | Fact (incidents) | **Redesign** | Today: 1,248 words of PM etiquette (announce, SendMessage bugs, tmux ping, tool-propagation caveats), read on every PM turn. The real need is "one orchestrator per checkout", and a **lock** enforces that in about 20 lines. Etiquette is what you write when the design permits a state that shouldn't exist. Keep `session announce` for inline edits; delete most of the prose. |
| 31 | Fan-out subagents don't duplicate work | Assumption | **Eliminate or freeze** | **0 BOARD_NOTE events** in either log. 217 lines plus PM prose. |
| 32–33 | Concurrency cap; stop/pause | Constraint | Keep | |
| 34 | Background work survives the PM's turn | A workaround for A2 | **Redesign** | `--detach` exists because the loop lives in a session. With a driver (Part 3 #1), every launch outlives everything by construction. |

### D. Staffing and risk routing

| # | Underlying need | Classification | Verdict | Why |
|---|---|---|---|---|
| 35–36 | Nobody has to remember security review | Constraint | **Keep** | Deterministic table, add-only. Exactly right. |
| 37–41 | Goal → the right tools and agents | **Real need, failing mechanism** | **Redesign** *(was "Freeze"; Riyan's corrections overturned it)* | Riyan corrected staffing 8 times, e.g. "a lot of backend-engineer is staffed at places a specific agent should be staffed" and "also you didn't use these?". So the need is real. The mechanism isn't meeting it: 3 loads in finos, and keyword routing where Riyan asked for context-aware routing 4 times ("we did this long back – is this implemented or dropped?"). Move the routing out of the PM prompt into a command run at plan time. Make it context-aware and judge it by ROUTE_OUTCOME. Don't grow the catalog until routing works. |
| 40 | Clarify vague goals before building | Fact | Keep | Cheap, prevents rework. |
| 42 | Expertise the PM lacks | Real need | **Keep, as plugins** | Finance, legal, video and design are products with their own customers. Installed by default, they add prompt mass and catalog surface to every repo that will never use them. |

### E. Cost and efficiency

The cost mechanisms optimize **cost per launch** (tool lists, model per
tier, packet budgets), and that worked: trimming tool definitions cut each
launch's cost by roughly 83%. **[corrected]** The first draft said launches
per merge "grew 12×" in November. That figure was the denominator artifact
described in Part 1. Total spend fell. The cost question that's still open is
**rework per merged task**, measured by creation cohort, and it hasn't been
measured yet.

| # | Underlying need | Classification | Verdict | Why |
|---|---|---|---|---|
| 43 | Notice overspend | Constraint | **Redesign the metric** | Report **cost and launches per merged task, by creation cohort** (never per-month ratios, see Part 1) in `company status`, with a trend. Per-actor tables don't surface rework loops. |
| 44, 50 | Accurate telemetry | Constraint | Keep | |
| 45–47 | Cheap per launch | Fact | **Keep + close the leak** *(not "done")* | Effective for `company run`. But `staffing.yaml` doesn't govern the Agent tool, which inherits Opus: 9 lessons across 4 repos, plus Riyan's "no no, no opus" and "opus is being used for long-running background build". A policy with a bypass isn't a policy. |
| 48 | Gates cost too much | Fact | Keep | Batch at the milestone. |
| 49 | Small worker context | Fact | Keep | |
| 51 | Runaway or stalled workers | Constraint | Keep | |
| — | **Environment failures re-run at full price** | **Missing** | **Add: stop-the-line** | 26 UNVERIFIED gate failures and 99 no-verdicts. 100 of 380 task+role pairs had their gate launched more than once (max 9). When a gate fails for an *environment* reason (can't reach DB, Docker denied, missing tool), the next launch will fail the same way. Classify the failure, block relaunch, raise one escalation. This is jidoka. Escalations already block relaunches (`blocking_escalation_for_task`); environment verdicts don't. |
| — | **The PM's own cost** | **Missing** | Measure | The longest-running agent isn't in any event: its 6,649-word prompt plus tool definitions, every turn. Cost: **unknown**. |
| 52 | Per-goal spend | Follows from #11 | Freeze | Same as goals. |

### F. Memory and knowledge

| # | Underlying need | Classification | Verdict | Why |
|---|---|---|---|---|
| 53 | Corrections persist | Fact (F4) | **Keep, close the loop** | 194 lessons in finos. Do lessons reduce repeat failures? Unmeasured. `skills_needing_a_patch` is the right feedback loop; check that it ever fires. |
| 54 | Test data in the real log | Fact | **Eliminate the cause** | Tests must never write the real log: run them against a temp root. Then quarantine is no longer needed (291 lessons in company-os's own log, mostly test pollution). |
| 55 | Don't lose the source of truth | Constraint | **Automate** | Backup exists but nothing runs it. Put it on the driver's schedule. |
| 56 | Don't re-solve settled work | Fact | Keep | ADRs are still unbuilt; the escalation records already serve as a decision log. |
| 57 | Find external tools | Assumption A6 | **Eliminate from the default install** | 105 cloned repos, 12 GB, a 25k-line generated index, sync/pin/repoint scripts. Usage: 81 loads across all repos, 3 in finos. Fetch lazily on first real use. |
| 58 | New skills get reviewed | Constraint | Keep | Small. |
| 59 | Recurring work | Real need | **Automate or eliminate** | `routine fire --due` exists, but nothing calls it. A schedule that never fires is a promise. It belongs on the driver. |

### G. Human interface

| # | Underlying need | Classification | Verdict | Why |
|---|---|---|---|---|
| 60 | Ask Riyan precisely, only when needed | Constraint | **Redesign** | 232 escalations against 290 merges. **74 are `human_action`**, mostly environment work: credentials, sessions, setup. Requirement: Riyan *decides*; he shouldn't be the environment. Each recurring kind of `human_action` is a missing preflight or a missing integration; eliminate the class, not the instance. Also batch: one daily digest of decisions, not a stream. |
| 61 | Outcomes, not activity | Constraint | Keep | |
| 62 | Watching runs | Preference | Keep (small) | |
| 63 | PM acts instead of handing Riyan a runbook | Constraint | Keep | |
| 64 | Expertise nobody owns: architecture, exposure, spend, delivery | Real need, **broken promise** | **Automate or stop claiming** | NORTH_STAR says officers "run unprompted". In practice they run only when invoked: 1 CTO launch in finos, 7 findings ever. Either the driver runs them on a schedule or on triggers (e.g. CFO when cost per merge doubles), or the claim comes out of the docs. A promise the system doesn't keep is worse than no promise: Riyan believes something is watching. |
| 65 | Machine-readable CLI | Constraint | Keep | |

### H. Survival and lifecycle

| # | Underlying need | Classification | Verdict | Why |
|---|---|---|---|---|
| 66 | Session death loses nothing | Constraint | **Keep** | Replay works, and it's the reason the gate_services work was recoverable today. |
| 67–68 | Worktrees and zombies | Constraint | **Keep + automate** *(recurs)* | Riyan: "laptop heating up again", "storage is full again, there was a past session on storage clean up" (Oct 20 → Nov 18). Cleanup exists, but nothing runs it. Put it on the driver. |

### I. Vendor independence

| # | Underlying need | Classification | Verdict | Why |
|---|---|---|---|---|
| 69–71 | Not locked into one CLI | **Decision (A5), not a constraint** | **Freeze** | About 1,100 lines, M0–M5, 2 adapters, one of them parked, and the PM, the component with the deepest lock-in, is still Claude-only. Keep the normalized result format (cheap, already paid for). Stop building until a concrete trigger exists: a price change, an outage, a model that's clearly better at a role. `consult` (#70) is worth keeping on its own merits, because it puts Tier-1 judgments in the event log. |

---

## Part 3: What every lesson and correction adds

Three independent sources were each clustered on their own:
- the system's recorded lessons (357)
- auto-memory and `lessons.md` files (about 194 lessons)
- Riyan's own corrections, typed in session (144 genuine)

They converge. Below are the problems they add, with the evidence for each.

### The finding above all others: the learning loop turns failures into prose

| Source | Remedies that are only words an LLM must read and obey | Enforced by code, config or tooling |
|---|---|---|
| Recorded lessons (357) | **~90%** (an LLM clustering estimate, not a measured count) | ~7% |
| Memories and lesson files (~194) | **~94%** (all 60 `feedback` memories) | ~12 lessons |

The prose doesn't hold. The same lesson is recorded again and again,
often in the same words:

| Lesson | Recorded | Repos | Months |
|---|---|---|---|
| Gate once per PR, not per task (Riyan has said it himself since 19 Oct) | ~19 times | 4 | Aug → Nov |
| A gate launch silently never runs | 13 times | 6 | Sep → Oct |
| The PM states things it hasn't checked | 28 times | 7 | 3 |
| Worktrees missing what verify needs | 13 times | 6 | Aug → Nov |
| The Agent tool inherits Opus | 9 times | 4 | Aug → Nov |

`skills_needing_a_patch` shows **49 lessons against the PM itself**: 34 in
finos, 10 in resolve-os and 5 in company-os. The threshold for "this needs
a real patch" is 2. Its only visible firing produced a prompt edit, i.e. more
prose.

**Why it can't close, structurally:**

1. **Lessons go to the PM, not to the actor that repeats the mistake.** A worker's packet is title, globs and `--why`.
2. **Lessons are scoped per repo.** A company-os defect gets rediscovered in each repo where it bites: 6 repos for the silent gate launch.
3. **Nothing ties a lesson to the code change that fixed it,** or retires it when that change lands. The glob-bracket workaround was still being recorded after two code fixes.
4. **Memory is scoped to the folder path.** 21 ht-workspace memories exist twice (~/Documents and ~/dev), and scorecard's two copies contradict each other.

First principles: **a correction is a missing constraint.** The lasting
fix is the narrowest *enforced* change that makes the mistake impossible
or loud:
- a test
- a check in `doctor`
- a CLI refusal
- a sandbox or settings deny
- a policy in config

Prose is the fallback, and it should be flagged as debt, not filed as a
fix. Some lessons can't be enforced (taste, domain judgment). Those belong
in the actor's packet at the right scope, with an expiry.

### New problem statements

Ranked by frequency × severity across all three sources.

| # | Problem (the underlying failure) | Evidence | Root cause | Category |
|---|---|---|---|---|
| N1 | **Claims are made without checking.** The PM and inline sessions assert facts, results, "fixed", "filed", "pushed" without evidence. | 28 PM lessons. 17 memory lessons on trusting success signals (exit 0, `ok:true`, HTTP 200). In Riyan's corrections: 16 wrong assumptions stated as fact, 10 success claims he found broken, 13 UI or visual outputs handed over unchecked. About half of all his corrections are this one failure. | The Evidence Rule binds *workers' DONE* only. The channel Riyan actually reads (PM reports, inline work, briefs, escalations) is exempt. | A, new |
| N2 | **Riyan is the system's terminal operator.** | Asked to decide or do things the assistant could have checked itself: 20. Handed commands that failed (empty clipboard, wrong host, placeholder left in, missing step): 15. Pasted terminal output back: 31. Asked for the command again: 10. | Commands aren't dry-run or checked for which machine they run on, and access isn't checked before asking. This directly contradicts the north star: deciding, not scheduling. | G, new |
| N3 | **No authorization tiers for outward or irreversible actions** (push, merge, deploy, live write, spend, messages). | 15 memories across 9 projects, re-learned per project. Memories also contradict each other on autonomy: "full auto" in one project, "ask before relaunching anything" in another, with nothing saying which wins. | "Authorized to build" is read as "authorized to ship". Only destructive *shell strings* are guarded (#16). | B, new |
| N4 | **Isolation covers files, not services.** Shared local DBs, migration numbers, actor names and `detached.json` collide across worktrees and sessions. | DB wiped repeatedly (finos, 4× in 48 h, then again when the PM's own packet authorised `db reset`). Real user data lost. Tier-1 subagents run destructive commands with no OS sandbox: 9 lessons. | Worktrees isolate the tree, nothing else. Tier-1 Agent-tool subagents bypass the sandbox entirely. | B/C, new |
| N5 | **Work starts in a wrong or incomplete environment.** Stale base branch, no `node_modules`, no Docker, no gitignored assets. | Stale base: 10 lessons, including "an entire wave was built and gated against a tree missing Waves 1-6". Unhydrated worktrees: 13. Verify not covering CI or risk: 11. | Worktrees are cut from local main and never hydrated. The verify command is detected once and never re-checked. | E, new |
| N6 | **Gates check soundness, not intent.** Code passes review but doesn't do what was decided, or works in tests and fails in the real journey. | 8 lessons on fidelity (*"three independent gates… all passed it anyway"*), 12 on green-but-broken (*"publish was broken while 1778 tests passed"*), 6 shallow-substitute corrections from Riyan (*"I want the actual skill – not just instructions"*). | Acceptance criteria are optional ("(none declared)" in every packet). Gates never see the escalation or decision a task came from. Evidence means unit-test exit codes. | A, new |
| N7 | **Task metadata can't be amended after staffing** (globs, acceptance criteria, gate group, base). | 15 lessons, 5 repos. | There's no amend event, and re-emitting TASK_CREATED resets status. So the PM implements things itself, outside the evidence rule. | C, new |
| N8 | **Knowledge is at the wrong scope, and has no freshness.** | Machine facts (iCloud git hangs, Zscaler CA, no `timeout`, gh account switching) rediscovered in 5–9 projects. Global preferences (dense HTML not prose, browser only with permission) re-learned in 4–6. 16 cases of stale written state being trusted, e.g. *"This repo ran with no baseline review gate for roughly five weeks while believing the fix was live."* 10 sets of contradicting memories. | One scope (project or path) for three kinds of truth: global/user, machine, project. No verify date, no invalidation. | F, new |
| N9 | **Scope creep and misread intent.** | 12 corrections on over-engineering or unwanted changes, 9 on misread briefs, 2 on deferring the hard part (*"no – let's solve the supabase issue"*). | No minimum-change discipline, and the goal isn't restated against the source-of-truth document before building. | D, new |
| N10 | **Shipped systems die silently.** | 7 memories: a cron dead 15 days, an email intake silent for a month, *"nobody polled company status for 64 hours"*. | Liveness is watched for workers (#51), not for what they ship. | G/H, new |
| N11 | **Rework findings don't reach the relaunched worker.** *(Partly fixed: today's finos packets carry a PM handoff section.)* | 7 lessons: *"Every detailed brief I wrote today reached no one."* | The failed verdict's findings aren't injected automatically. They depend on the PM remembering `--why`. | A, new |
| N12 | **The work location is implicit.** | 3 lessons: running the CLI from a worktree forks `events.jsonl` silently. 8 memories of work landing in the wrong root. | The repo is resolved from the current directory, and the call still returns `ok:true`. | C, new (breaks #25) |
| N13 | **Tasks aren't sized against the time caps.** | 8 lessons. | The packet budget checks the diff, not the workload. | E, new |
| N14 | **Messages between sessions can't be verified.** | 5 memories, and today's relayed "Riyan approved". | Coordination happens over untrusted text. | C (extends #30) |

### What the corrections say about the core problem

Part 1 found that **work waits**: about 98% of a task's lead time at the median is idle.
The corrections add the second half: **when the system does speak or act,
Riyan can't trust it without checking, so he checks.** That's why he pastes
terminal output, re-asks for commands, and catches "fixed" claims that
aren't true. Both halves land on the same metric: his time goes to
supervising and operating, not deciding. The north star fails from both
directions.

---

## Part 4: The redesign **[corrected: cut to five, measurement first]**

The first draft listed 10 changes, and the plan built from it grew to about
40 items, several of them new subsystems. That repeats the failure this
review names (A4: growth in mechanisms). The critique also showed that the
diagnosis rests on numbers that weren't measured, or were normalised wrongly.
So: **five things, then stop and measure.**

### Do now

| # | Change | Why first | Size |
|---|---|---|---|
| 1 | **Measure, and commit the script.** Lead time per merged task by creation cohort, with idle time **split by what it waits on: Riyan (an open escalation), a dependency (DEPENDENCY_WAITING), or nothing**. Rework per merged task. Escalations and Riyan touches per merge. Every number in this review must be reproducible from that script. | Everything below is prioritized on these numbers, and today they're hand-computed and partly wrong (Part 1). | Small |
| 2 | **Stop irreversible harm.** A settings-level deny, with **no project override**, for destructive database operations and outward actions (push, deploy, external messages). Each worktree gets its own database name. | The worst harm in the evidence: real user data wiped repeatedly (N4). It's the only harm that's irreversible and fell on real people. | Small–medium |
| 3 | **Close two holes in code:** pen_test refuses any target not in `authorized-targets.yaml` (today the check exists only in the prompt), and the branch guard blocks `git push --delete`. | An unenforced legal boundary, and an unblocked irreversible action. Both small. | Small |
| 4 | **Make live reproducible:** a separate live worktree pinned to `main`, *then* merge the live branch and push. | Today any `git checkout` in the folder changes production for every session (T-200). It also makes later branch surgery safe. | Small |
| 5 | **Enforce "gate per milestone" in the CLI, and cap work in progress per milestone.** The CLI refuses a per-task gate launch on a grouped task, and refuses new tasks above the cap. | The most-repeated lesson (~19 times, still prose), and November's real problem: batch size and WIP (Part 1). | Small–medium |

### #1, first run (20 Nov): `tools/lead_time.py`

Per merged task, by creation cohort. Share of lead time spent waiting on Riyan,
with the lower bound counting only escalations that name the task, and the upper
bound adding untagged blocking escalations against every task:

| Repo | Busy | Waiting on Riyan (lower → upper) | Dependency | Nobody (upper → lower) |
|---|---|---|---|---|
| finos (Aug–Nov cohorts) | 0.7–5.9% | 0–3% → 0–97% | ≤0.6% | 94–99% → 0–94% |
| resolve-os | 0.2–2.5% | 0% → 2–15% | 0% | 97–99% → 82–98% |
| eden | 5–8% | 0–6% → 34–92% | ≤0.3% | 89–91% → 0–61% |

**What it settles:**
- Dependencies are never the wait.
- Workers run 1–8% of the time.
- In resolve-os at least 82% of lead time waits on *nobody*, which is the case for a driver.

**What it can't settle yet:** finos and eden. Only 28% of finos escalations (68 of 243) name the task they block, while 118 are marked blocking, so the
system can't tell "waiting on Riyan" from "waiting on nobody".

**New first fix, ahead of the driver decision:** a blocking escalation must
name the tasks it blocks, or declare itself project-wide. Then rerun this.

### Deferred until #1 has data

Each of these waits on what measurement shows, and none is built on
assumption:

| Deferred change | Do it only if the data shows… |
|---|---|
| A driver (`company tick`) that advances policy steps | Idle time is mostly waiting on *nobody*. If it's waiting on Riyan or dependencies, a driver won't move lead time. **Open decision:** may a driver launch paid workers unattended? Today spend means "ask". A narrow `tick` for backups, cleanup and never-started launches is safe to do any time. |
| Stop-the-line on environment failures; hydrated worktrees | Rework per merged task is significant and mostly environmental. |
| Lessons become enforced changes | Keep the disposition idea (`enforced:<commit>` or `prose-debt`). **[corrected]** A recurring prose lesson files a *task for the code owner*, never an escalation. Escalating adds Riyan touches, the metric being minimised. |
| Evidence for every claim | Only with an actual validator that rejects uncited claims. Without one it's more prompt text. |
| Intent travels with the task; amendable tasks | Gate failures on fidelity remain frequent. |
| Knowledge at three scopes | Contradictions keep causing corrections after ESC-015 is answered. |
| Prose to code; PM prompt to judgment only; one orchestrator lock | First measure the PM's own cost, so the cut has a baseline. |
| Core vs products; freeze unused surface | Zero use continues for one more cohort. |

Every deferred item needs a **success threshold** before it starts (e.g. "idle
share under 80%"). "Falls vs baseline" passes trivially.

### What must not change

These are the system's invariants, and the evidence supports every one:
- events are truth
- no agent certifies its own work
- evidence before DONE
- table-driven, add-only risk gates
- enforced ownership
- survives session death
- never quietly lowers the bar

The redesign removes work *around* them. It weakens none of them. Per the
guide: minimum complexity is not minimum components. The gates and the
sandbox look expensive in normal operation, and they're the reason a
security blocker was caught today.

---

## Part 5: Limits of this review

- **Idle time isn't attributed.** About 98% idle at the median doesn't say
  whether the wait is on Riyan (escalation p90 is 170 h, and decisions are the
  largest escalation class), on a dependency (164 DEPENDENCY_WAITING), or on
  nobody. Change #1 records that split. Until then, A2 is a hypothesis.
- **[corrected] The first draft's November "spike" was wrong** (Part 1).
  November is bursty, not expensive. Re-check by creation cohort after M5
  closes.
- **Duplicate exit events** (mostly 3 per session) don't inflate any headline
  number here: launches count WORKER_STARTED, and only one exit per session
  carries a cost.
- **This review's numbers were hand-computed** and aren't yet reproducible.
  #1 fixes that.
- **Costs are client-side estimates**, not bills. Both the PM's own cost and
  the cost of Riyan's time are unknown.
- **"Zero use" in finos** doesn't mean zero value elsewhere. Freezing
  (rather than deleting) is the deliberate hedge.
- "Corrections per session" is an offline review metric only; it's LLM-classified, so it doesn't belong in `company status`.
- The correction counts come from an LLM classifier reading message tails
  (±10%), and the regex pre-filter can miss corrections phrased without
  trigger words. They undercount, if anything.
- This is one reviewer's synthesis. The guide's last rule applies to it too:
  challenge this proposal as hard as the design it challenges.
