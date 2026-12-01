# Task 5 evidence (2026-12-01, autonomous run, nothing committed)

Scope used: new `governance/risk_cli.py`, `governance/engine.py` (+21 lines), new
`tests/unit/test_risk_cli.py`, `docs/GOVERNANCE_POLICY.md`, `docs/STATUS_AND_PLAN.md` (G1, step 6,
two table rows), this file. Not touched: `infra/`, old tests, `docs/THREAT_MODEL.md` (outside the
allowed scope; T11/T12 rows still say "engine not on a real path": owner should update).
Baseline before any change: `.venv/bin/pytest -q tests` -> 300 passed.
After: `./check.sh` -> `=== ALL_CHECKS_PASSED ===`, 354 passed (release) and 354 passed (ASan+UBSan).

## Design choices (mine, not specified)
- The engine logs only transitions and hard faults, so a green ALLOW run would leave no record.
  "Every decision in the log" is implemented as one `RUN` record per run, written through the new
  `Engine.record()`; if that append fails the breaker goes TRIPPED and nothing is served.
- `Engine.restore()` and `pending_write_failure` (engine, small): the pending audit write failure
  is saved in STATE so a later `ack` can back-fill it (task 4 behaviour across processes).
- A missing STATE is a fresh NORMAL (needed for the first run); unreadable or invalid is TRIPPED.
  The invalid file is replaced by a valid TRIPPED state and the reason goes to the log
  (`STATE_UNREADABLE`).
- `ack` on a state that is not TRIPPED: exit 2, nothing written (the engine would not log it).
- `STATE.lock` (non-blocking flock, busy = exit 20): without it two parallel runs could overwrite
  a TRIPPED state with NORMAL. Not requested; added because it is a fail-open race.
- `verify`: 0 ok, 20 for any failure (including unreadable log), unlike `audit.py verify` (1/2).
- Number format: strict decimal regex, whitespace trimmed; anything else counts as a bad line.

## Red before
`pytest -q tests/unit/test_risk_cli.py` before `risk_cli.py` existed:
`ImportError: cannot import name 'risk_cli' from 'governance'` (collection error: whole file red).
After the code: 50 passed; after the mutation round: 54 passed.

## Mutations (script run against the real files, each restored from a copy, then the suite re-run green)
First round (50 tests): 14 red; survivors M1b (unreadable state -> NORMAL), M5 (O_EXCL -> O_TRUNC),
M7 (head printed after a failed write), M12 (ack ignores a failed write), M13 (failure not forced
to refuse), M15 (state-save error ignored). My first M8 was a syntax error (invalid mutation) and
was redone by hand.
Actions: 4 tests added (`test_log_fails_after_good_history_no_stale_head_no_allow`,
`test_ack_log_failure_after_good_history_prints_no_head`,
`test_state_save_failure_refuses_even_if_evaluation_was_allow`,
`test_unreadable_state_file_is_tripped`); M13 exposed a duplicated line in `cmd_run`, removed.
Second round, all red: M1 and M1b (state -> NORMAL), M2 (bad line skipped), M3 (clean_streak not
saved), M4 (no lock), M5b (temp path = real path), M6 (DEGRADE exits 0), M7, M8 (RUN failure
ignored), M9 (`record()` does not trip), M10 (write_failure not saved), M11 (no alpha check), M12,
M13, M14 (verify always 0), M15, M16 (loose number parsing), M17 (ack when not TRIPPED), M18
(duplicate state keys allowed), M19 (STATE_UNREADABLE not logged).
M5 (`O_EXCL` -> `O_TRUNC` on a fresh temp name) is an equivalent mutant: still green by design.
The rounds were run at different times; the final 54-test suite was not re-run against every
mutation, only the ones that survived round one (M1b, M5, M7, M12, M13, M15, M8).

## Measured
- Kernel latency on this machine: n=100000 -> 2.2 ms, n=1e6 -> 18.9 ms (one run each). With the
  engine's default hard deadline of 10 ms, a file near 1e6 rows will TRIP by latency. Not changed.

## NOT verified
- `ack`/`run` under real concurrency (only a held lock was tested, not two live processes).
- Log write failure as a non-writable directory with chmod (tests use a path whose parent is a
  file or missing, so they also work as root).
- Power loss during the state write; the temp+fsync+rename order is tested only by an injected
  fsync failure.
- `--losses -` with a real pipe (tested with a replaced `sys.stdin`).
- A run with the ASan build of the C library for the CLI subprocess test beyond what `check.sh` ran.

## Owner review fixes (2026-12-01, not committed)
Red before (10 new tests, 7 failed on the old code: F5 x2, F6 x2, F7 x3; the other new tests pass by design: NORMAL restore, empty/absent log). After: 64 tests in `test_risk_cli.py`; `./check.sh` ALL_CHECKS_PASSED, 364 passed (release and ASan+UBSan).
- F5: missing STATE + LOG with bytes -> TRIPPED, `STATE_MISSING` record (run and ack), needs ack; missing STATE + absent or empty LOG -> NORMAL. Any stat error on the log counts as non-empty. `_log_nonempty` in `risk_cli.py`.
- F6: `RUN` has `input_sha256` of the raw bytes read (also with bad bytes); test compares with `sha256sum` and `hashlib`, two inputs give two values.
- F7: checked by running: `Engine.restore()` did NOT set `action` (stayed ALLOW after restoring TRIPPED, DEGRADED, RECOVERY_PENDING). Fixed: `self.action = _action(bs.state)` (imports the private `_action` from `breaker.py`). Test over all 4 states.
Mutations, all red (script run, files restored after): F5a no log check; F5b empty log counts as non-empty; F5c absent log counts as non-empty; F5d/F5e fixed record kind in run/ack; F5f missing state not set to TRIPPED; F6a hash of empty bytes; F6b hash of parsed values; F7 no action in restore.
Not verified: the ack path when the log has bytes but is torn (not run); `evaluate()`'s refused branch still does not set `self.action` (not needed now that `restore` sets it).
