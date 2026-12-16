#!/bin/sh
# The one way to run company-os's own test suite: the pre-commit hook and
# .company/config/project.yaml `verify` both call this.
#
# It runs the suite with no ambient Company OS identity. A launched worker's
# shell carries COMPANY_ACTOR/COMPANY_TASK/COMPANY_ROOT/...; tests that drive
# `company integrate`, `waive` or `resolve` then hit the inside-a-worker
# refusal and fail. 22 Nov: all four refactor-v3 workers (RF-01/03/04/05)
# finished their code and could not commit — the hook failed 18 such tests.
# Tests that need a COMPANY_* value set it themselves.
#
# git also sets GIT_DIR/GIT_INDEX_FILE/GIT_WORK_TREE for a hook's own commit in
# progress. Several tests run `git init`/`git worktree add` in their own temp
# repos; inheriting those vars points them at this commit's temporary index
# ("index file open failed: Not a directory").
set -e
cd "$(dirname "$0")/.."
# The machine home, read before the COMPANY_* variables are cleared below
# (tools/company/machine.py home()).
TUI_PY="${COMPANY_HOME:-$HOME/.company}/tui-venv/bin/python"
for v in $(env | sed -n 's/^\(COMPANY_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$v"; done
unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
# The guard hooks log a blocked command to $COMPANY_ROOT, or else to the
# .company/ of the repo they run in. ~20 tests drive policy.check_bash from
# this checkout, so every suite run appended fake BRANCH_GUARD_BLOCKED events
# ("dropdb finos", actor "unknown") to the LIVE log: 61 of them by 23 Nov.
# In the integration worktree the same writes created a .company/events/ that
# made test_goals treat it as a real log and fail. Point them at a throwaway.
# Not mktemp -d: on macOS it creates under the per-user /var/folders dir even
# when $TMPDIR says otherwise, and a worker's sandbox denies writes there
# (EPERM; TA-02 then committed with --no-verify). Python honours $TMPDIR and
# falls back to the first writable temp dir.
SCRATCH=$(python3 -c "import tempfile; print(tempfile.mkdtemp(prefix=\"company-test.\"))")
trap 'rm -rf "$SCRATCH"' EXIT
mkdir -p "$SCRATCH/.company/events"
export COMPANY_ROOT="$SCRATCH/.company"
# --smoke: what setup's self-check runs (about 30s): the event log, task
# state, the CLI's JSON, engines, the dependency manifest and onboarding. The
# full suite (2,400+ tests, 6-10 minutes) is for changing Company OS, not
# installing it: setup runs it only with --full-self-test.
if [ "${1:-}" = "--smoke" ]; then
  exec python3 -m unittest -q tests.test_eventlog tests.test_taskstate \
    tests.test_cli_json_contract tests.test_engines tests.test_deps_manifest tests.test_onboard
fi
python3 -m unittest discover -q tests "$@"
# The TUI tests skip themselves under python3, which has no textual: the
# commit hook and `verify` would pass them untested. They run under the
# tui-venv, when there is one. Not when arguments pick tests for the main run.
if [ $# -eq 0 ]; then
  if [ -x "$TUI_PY" ] && "$TUI_PY" -c "import textual" >/dev/null 2>&1; then
    # A checkout without any (a scratch repo in a test) has nothing to run: unittest exits 5.
    if ls tests/test_tui_*.py >/dev/null 2>&1; then
      "$TUI_PY" -m unittest discover -q tests -p "test_tui_*.py"
    fi
  else
    echo "TUI tests were not run: no tui-venv with textual at $TUI_PY"
  fi
fi
