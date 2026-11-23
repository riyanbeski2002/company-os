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
for v in $(env | sed -n 's/^\(COMPANY_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$v"; done
unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
exec python3 -m unittest discover -q tests "$@"
