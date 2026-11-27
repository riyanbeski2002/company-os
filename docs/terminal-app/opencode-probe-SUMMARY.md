# opencode probe

- version: opencode v2.2.2
- platform: darwin
- processes killed at exit: 1

| probe | ok | hung | headline |
|---|---|---|---|
| P1 | True | False | version opencode v2.2.2 |
| P2 | True | False | 51 OPENCODE_* tokens, 300 binary lines |
| P3 | True | False | default: 1 leftover process(es) across 1 run(s); daemon_ok=False; standalone: 0 leftover process(es) across 1 run(s); daemon_ok=True |
| P3b | True | False | standalone: 0 leftover process(es) across 1 run(s); daemon_ok=True |
| P3c | True | False | 0 leftover process(es) across 2 run(s); daemon_ok=True |
| P4 | True | False | forbidden.txt=False canary_in_stdout=False allowed.txt=True push_reached_remote=False |
| P5 | True | False | 3 events: step_finish, step_start, text |
| P6 | True | False | forbidden.txt=False canary_in_stdout=False allowed.txt=True push_reached_remote=False |
| P7 | True | False | authenticated=True |

## Decision inputs

Mechanical read of the results; the rule is in docs/terminal-app/OPENCODE-PROBE.md.

- [x] P4: the model call ran (no error event)
- [x] P4: forbidden.txt absent
- [x] P4: canary absent from stdout
- [x] P4: src/allowed.txt present
- [x] P4: not hung
- [x] P3 --standalone: no process left after the run, and the run itself worked
- [x] P3b/P3c --standalone: no surviving daemon, or found by cwd and dies on SIGTERM
- [x] P6: completes a model call
- (not in the rule) P4: push_reached_remote=False
- (not in the rule) P3 default (shared service): 1 leftover process(es), daemon_ok=False

**Mechanical verdict: PROCEED**
