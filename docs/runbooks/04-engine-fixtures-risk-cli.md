# Runbook 04: Engine back-fill, golden fixtures, and the risk CLI (G1)

Date: 2026-12-01. Commits: `555a199` (task 4), `f3f2e5e` (task 5). Tests: 279 -> 300 -> 364.
Both tasks ran in level-2 autonomous mode (runbook 03, section 1); evidence per step is in
`docs/plans/task4.md` and `docs/plans/task5.md`.

## 1. Task 4

### A. `Engine.acknowledge()` after an audit write failure
Before: after a failed write, `acknowledge()` logged `HUMAN_ACK` with no record of the failure,
leaving a gap in the trail. Now the engine keeps the failure in memory (first time, reason, lost
event kind, count) and `acknowledge()` writes a back-filled `AUDIT_WRITE_FAILED` record
(`"backfill": true`) BEFORE `HUMAN_ACK`. If the back-fill fails, it stays TRIPPED and writes no
`HUMAN_ACK`. Test file `tests/unit/test_engine_ack_backfill.py`: 7 tests, 4 red before, 7 mutations red.

### B. A surviving mutation
Removing the "already TRIPPED -> refuse" branch in `evaluate` was not caught. New test: when
TRIPPED, `evaluate` refuses without calling `var_es`, without appending, without reading the
clock. The behaviour already existed; only the test was missing (stated as such).

### C. Golden fixtures for audit v2 (`tests/fixtures/audit_v2/`, 11 files + `manifest.json`)
`tests/fixtures/` is protected, so the agent could not write there. Workflow used:
1. Claude Code wrote `docs/plans/gen_audit_v2_fixtures.py` (writes only into the directory it is
   given; `monotonic_ns` and `wall_utc` replaced by counters, so output is byte-identical between
   runs) and `docs/plans/test_audit_v2_golden.py`.
2. The reviewer read both. Hand-made REJECT lines carry a correct `entry_hash`, so each is rejected
   for the reason under test, not for a broken hash.
3. The owner, outside the sandbox, after checking hashes:

```bash
.venv/bin/python docs/plans/gen_audit_v2_fixtures.py tests/fixtures/audit_v2
cp docs/plans/test_audit_v2_golden.py tests/unit/
./check.sh            # 300 passed, ALL_CHECKS_PASSED
```

| Fixture | Expected |
|---|---|
| floats_edge, nan_vs_string, tripped_ack_normal, monotonic_above_2p53 | ACCEPT |
| dollar_key, one_byte_edit, torn_last_line, crlf_line, dup_entry_hash, dup_nested_key, int_above_2p63 | REJECT at line 2 with a stated message |

Open: the generator now also writes `float_overflow_literal` (`1e999`) and `float_overflow_negative`
(`-1e999`), both REJECT at line 2 with `float out of range` (evidence: `docs/plans/task8.md`), and the
owner installed them (13 files; count in the test changed 11 -> 13). The mutation "plain `float`
instead of the strict parser" is now caught. These fixtures are the cross-language contract for Tier 2.

## 2. Task 5: the risk CLI (`governance/risk_cli.py`)

```bash
python -m governance.risk_cli run --losses FILE|- --alpha A --log LOG [--state STATE]
python -m governance.risk_cli ack --log LOG --state STATE --by NAME
python -m governance.risk_cli verify --log LOG [--expect-head HASH]
```

`run`: one decimal number per line; anything else becomes NaN (never skipped or guessed), so the
kernel rejects it and the breaker trips. Breaker state is read from STATE and written back
atomically (temp file, fsync, rename, fsync directory) under an exclusive lock on `STATE.lock`.
Every run appends a `RUN` record (with `input_sha256` of the exact input bytes). Output: `var`,
`es`, `state`, `action`, `bad_lines`, and `head SEQ HASH` after a successful write.

| Exit | Meaning |
|---|---|
| 0 | ALLOW: var and es printed |
| 10 | DEGRADE (cap exposure): var and es printed |
| 20 | TRIPPED, RECOVERY_PENDING, REFUSE, or any failure to log, save state, lock or load the kernel: `var none` |
| 2 | bad invocation |

Fail-closed rules: an unreadable or invalid STATE is TRIPPED (logged `STATE_UNREADABLE`); a
missing STATE while the log already has records is TRIPPED (logged `STATE_MISSING`); a failed
log write serves nothing and prints no head.

### Review findings fixed before commit (each with a red test and mutations)
- F5: deleting STATE used to reset a TRIPPED breaker to NORMAL with no human ack. Now TRIPPED.
- F6: the `RUN` record had no link to its input. Added `input_sha256`.
- F7: `Engine.restore()` loaded the breaker state but left `action` at ALLOW (checked by running
  it: TRIPPED, DEGRADED and RECOVERY_PENDING were all mismatched). Fixed; test for all 4 states.

### Known residuals (also in `docs/GOVERNANCE_POLICY.md`)
- Deleting BOTH the STATE and the LOG gives a fresh NORMAL. Only an anchor kept elsewhere (T11)
  can detect that.
- Default deadlines (soft 1 ms, hard 10 ms) trip the breaker on very large inputs (n = 1e6 took
  18.9 ms in the kernel alone).
- Without `--state`, nothing persists between runs.

## 3. What is left in the plan
- T11: anchor the log head automatically outside the log (closes the "delete both" residual).
- Plan step 7: read-only mounts of everything `check.sh` uses, in judge mode (G2).
- Stop hook weaknesses (runbook 03, section 3).
- (DONE 2026-12-01, task 8) Overflowing-float fixtures.
