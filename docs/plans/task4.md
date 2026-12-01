# Task 4 evidence (2026-12-01, autonomous run, nothing committed)

Scope used: `governance/engine.py`, new `tests/unit/test_engine_ack_backfill.py`, `docs/plans/`,
three lines of `docs/STATUS_AND_PLAN.md`. Not touched: `docs/runbooks/03-...md` (outside the allowed scope;
its section 8 still lists the two engine items and golden fixtures as open: owner should update it).
Baseline before any change: `./check.sh` -> `=== ALL_CHECKS_PASSED ===`, 279 tests.

## Part A: `acknowledge()` after an audit write failure
Change (`governance/engine.py`, +24/-1): the engine keeps the first unreported failure in memory
(`_write_failure`: wall time, monotonic_ns, reason, kind of the lost event, failure_count). In
`acknowledge()`, if one is pending, it appends `{"kind":"AUDIT_WRITE_FAILED","backfill":true,...}`
BEFORE `HUMAN_ACK`. If that append fails: return "audit write failed", state stays TRIPPED, no
`HUMAN_ACK` attempted, failure info kept (count incremented). On success the info is cleared.
Design choices (mine, not specified): only the first failure is kept plus a count; the wall time
comes from `datetime.now` (not injectable) so tests check type, not value.

Tests: `tests/unit/test_engine_ack_backfill.py`, run before the fix:
`4 failed, 2 passed` (the 2 passing were the no-prior-failure case and Part B, which pass on the
old code by design). One more test added after mutation A2 survived (see below).

Mutations (script run against a copy of the good file, restored and diffed after: `RESTORED`):

| Mutation | Result |
|---|---|
| A1 no back-fill at all | red |
| A2 back-fill failure does not stop `HUMAN_ACK` | first run: STILL GREEN (test could not tell); added `test_backfill_fails_but_human_ack_would_succeed_still_no_human_ack`; second run: red |
| A3 failure info never cleared | red |
| A4 failure never remembered | red |
| A5 `backfill` flag false | red |
| A6 reason empty | red |

## Part B: surviving mutation "already TRIPPED -> refuse"
Test `test_tripped_evaluate_refuses_without_var_es_or_append`: trips the engine, swaps `eng.lib` for a
spy and `audit.append` for a recorder, then calls `evaluate`: asserts 0 `var_es` calls, 0 appends,
the clock not read, and the refusal Result. It passes on the current code (the behaviour exists; the
test was missing). Mutation B1 (branch replaced by `if False:`): red, `1 failed, 6 passed`.

## Part C: golden fixtures for audit v2
Files: `docs/plans/gen_audit_v2_fixtures.py DEST`, `docs/plans/test_audit_v2_golden.py`.
Determinism: `monotonic_ns` and `wall_utc` are replaced by counters while generating. Two runs into
different directories: `sha256sum` lists IDENTICAL (12 files incl. manifest).
All 11 files vs manifest with `audit.verify_chain` (scratch dir, run 2026-12-01):

| File | Expect | Got |
|---|---|---|
| floats_edge | ACCEPT | ok, 2 entries |
| nan_vs_string | ACCEPT | ok, 2 entries |
| tripped_ack_normal | ACCEPT | ok, 3 entries |
| monotonic_above_2p53 | ACCEPT | ok, 1 entries |
| dollar_key | REJECT line 2 | `invalid body: $ key other than ...` |
| one_byte_edit | REJECT line 2 | `entry_hash mismatch` |
| torn_last_line | REJECT line 2 | `torn line: no 0x0A at end` |
| crlf_line | REJECT line 2 | `0x0D byte in line` |
| dup_entry_hash | REJECT line 2 | `entry_hash key inside body` |
| dup_nested_key | REJECT line 2 | `duplicate key 'x'` |
| int_above_2p63 | REJECT line 2 | `integer outside the signed 64-bit range` |

Hand-made lines carry a CORRECT `entry_hash`, so they fail for the stated reason, not a hash error.
Golden test in a scratch tree laid out like the repo (`tests/unit/`, `tests/fixtures/audit_v2/`):
`14 passed`. Mutations of the scratch copy of `audit.py`:

| Mutation | Result |
|---|---|
| G1 duplicate keys allowed | red |
| G2 `$` rule off | red |
| G3 64-bit rule off | red |
| G4 CR check off | red |
| G5 torn check off | red |
| G6 hash check off | red |
| G7 entry_hash-in-body check off | red |
| G9 ints parsed through float | red |
| G8 `parse_float` -> plain `float` (overflow like `1e999` accepted) | STILL GREEN: no such fixture in the step-5 list, so not covered |

## Final gate
`./check.sh` -> `286 passed` (release), `286 passed` (ASan/UBSan), `audit-gate: 0 findings`,
`=== ALL_CHECKS_PASSED ===`.
Files changed: `governance/engine.py`, `tests/unit/test_engine_ack_backfill.py` (new),
`docs/plans/gen_audit_v2_fixtures.py`, `docs/plans/test_audit_v2_golden.py`, `docs/plans/task4.md`
(new), `docs/STATUS_AND_PLAN.md` (3 lines).

## Owner to do
1. `.venv/bin/python docs/plans/gen_audit_v2_fixtures.py tests/fixtures/audit_v2`
2. `cp docs/plans/test_audit_v2_golden.py tests/unit/`
3. `./check.sh`, then update runbook 03 section 8 and mark step 5 done in STATUS_AND_PLAN.
   The generator runs fine from the repo root; the fixtures were only generated into scratch dirs.

## Not verified
- The real `tests/fixtures/audit_v2/` and the copied test were never run inside the repo tree.
- The back-filled record shape (`failure_count`, `lost_event_kind` names) is my choice; Tier 2 does not read it yet.
- Back-fill path was tested with a missing directory and monkeypatched `audit.append`, not with a real full disk or a torn log.
- Wall time in the back-fill is real `datetime.now`; only its type is asserted.
- Engine is still not wired into any real path (G1).
