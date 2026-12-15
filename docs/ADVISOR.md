# Advisor (ESC-039)

## What it is

Claude Code's advisor lets a worker model consult a stronger model mid-task
for a second opinion (`claude --advisor opus`;
<https://code.claude.com/docs/en/advisor>). company-os launches implementers
(`backend-engineer`, `frontend-engineer`, `video-editor`) with an opus advisor
on top of whatever model their staffing row names, usually sonnet. Rules:

- The advisor must rank at or above the worker's model (haiku < sonnet < opus),
  and haiku cannot advise. An invalid pairing, e.g. a sonnet advisor on an
  opus rebuild, is dropped at launch with a `company: dropping advisor ...`
  note on stderr. The launch still runs, without an advisor.
- Gates (`code-reviewer`, `qa-engineer`, `security-reviewer`) never get one,
  even if listed or passed on the command line: a verdict is only worth
  something as an independent judgment.
- Only the `claude` harness has the flag (`advisor_flag`, defaulting to
  `--advisor` for a `binary: claude` entry); other harnesses ignore it.
- A resumed launch (`--resume`) carries the advisor like a fresh one.

## Configuration

`config/staffing.yaml`, top-level block (`.company/config/staffing.yaml` is
the same file here, and `company doctor` checks they match):

```yaml
advisor:
  model: opus
  roles: [backend-engineer, frontend-engineer, video-editor]
```

`staffing.advisor_for(config, role)` reads it.

The model is validated wherever it enters (the staffing.yaml copy and
`company run --advisor`): only an alias (`fable`, `opus`, `sonnet`, `haiku`) or
a model id matching `^claude-[a-z0-9.-]+$` is accepted. Anything else — a
leading `-`, spaces, a non-string — is dropped with a stderr note and the
launch continues without an advisor; it never fails the launch.

## Turning it off

- Per repo: `advisor: null` in that repo's `.company/config/staffing.yaml`. A
  copy that omits the key inherits the plugin default, so an old copy gets the
  advisor; write `advisor: null` to opt out.
- Per launch: `company run T-1 --role backend-engineer --advisor off`.
  `--advisor MODEL` turns it on, or changes it, for that launch only.

## Recording

Every `WORKER_STARTED` carries `advisor`: the model, or `null` when there was
none (gate, opted out, dropped pairing, harness without the flag). That is the
field `company costs` and `company metrics` can group by.

## Measurement plan (10 tasks)

The claim to check: an advised implementer costs about the same per task and
fails its gates less often.

1. Over the next 10 implementer tasks, alternate the advisor: odd tasks run as
   configured, even tasks run with `company run --advisor off`. Compare
   tasks of similar size and tier, not whichever came first.
2. From `.company/events/events.jsonl`, take each task's `WORKER_STARTED`
   (`advisor`, `model`, `model_reason`) for the implementer launches.
3. Cost per task: sum the worker cost for all of a task's implementer launches
   (`company costs`), grouped by whether `advisor` was set. Count rebuilds,
   because a rebuild after a failed gate is a cost the advisor should avoid.
4. Gate-failure rate: for each task, count `REVIEW_FAILED`, `QA_FAILED` and
   `SECURITY_REVIEW_FAILED` against gate verdicts of any kind, again grouped
   by `advisor`.
5. Keep it on if advised tasks cost no more than ~10% extra per task, or fail
   fewer gates. Otherwise set `advisor: null` and record why in the decisions
   log. Ten tasks is a sanity check, not a significance test. A large gap
   either way is a signal, a small one is noise.
