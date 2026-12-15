# tests: the suite

One flat folder, `unittest`. This file routes; it holds no rules, and does not list files.

Job: say how to find, run and name a test. Inputs: the module under change. Check:
`tools/test.sh`.

- **Find:** a module `tools/company/<module>.py` is tested by `tests/test_<module>.py`;
  split suites add a suffix (`test_eventlog.py`, `test_eventlog_durability.py`). Hooks are
  covered by `test_guard*.py`, `test_hook_guards.py` and `test_policy.py`.
- **Run all:** `sh tools/test.sh`. It strips `COMPANY_*` and `GIT_*` env and points the
  event log at a throwaway, so it is the only supported way (pre-commit and integrate call it).
- **Run one:** `python3 -m unittest tests.test_<module>` from the repo root.
- **Smoke:** `sh tools/test.sh --smoke` (about 30 seconds; what setup runs).
- **TUI caveat (W-76):** system python3 has no `textual`, so `tests/test_tui_*.py` skip
  on it. A green suite there says nothing about the TUI; see `docs/MASTER-TRACKER.md` W-76.
- **Fixtures:** `fixtures/` here holds test data. `fixtures/expense-demo/` at the repo root
  is a scratch demo repo, not a test fixture.
- **Doc and context-map claims:** `tests/test_doc_claims.py`, `tests/test_icmcheck.py`.
