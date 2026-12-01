# Task 6 evidence (2026-12-01, autonomous run, nothing committed)

T11: automatic head anchoring for `risk_cli` (`--anchor FILE` on `run`, `ack`, `verify`).

Scope used: `governance/audit.py` (+114 lines: `check_records`, `has_record`, `AnchorError`,
`anchor_append`, `anchor_read`), `governance/risk_cli.py` (+84/-18), `governance/engine.py` (+6/-3:
`note_write_failure`, `record()` now calls it), two NEW test files, `docs/GOVERNANCE_POLICY.md`,
`docs/THREAT_MODEL.md` (T11 row, order-of-work item 5), `docs/STATUS_AND_PLAN.md` (test count,
anchoring row, G1 residual), this file. Not touched: `infra/`, old tests, protected files.
Size: about 205 added lines in governance/ (CLAUDE.md asks for a split proposal above ~100; the task
as given was one unit, I did not split it).
Baseline before any change: `.venv/bin/pytest -q tests` -> 364 passed.

## Red before
`pytest -q tests/unit/test_audit_has_record.py tests/unit/test_risk_cli_anchor.py` before the code:
`31 failed` + `31 failed, 2 passed` (62 failed, 2 passed in total). The 2 that passed are
`test_run_without_anchor_does_not_create_one` and
`test_residual_without_anchor_deleting_both_is_a_fresh_normal` (they describe behaviour that exists
without `--anchor`; they are not evidence for the new code).
Test files: `test_audit_has_record.py` (34 tests incl. parametrized) + `test_risk_cli_anchor.py`
(33) = 67 collected (the mutation round added 4 of them).

## Design choices (mine, not specified)
- Anchor `log` field = `os.path.realpath(LOG)` (absolute). A different symlink path to the same log
  matches by real path; a changed symlink target is a different key (documented limit).
- `check_records` recomputes the hash chain (sha256 on raw bytes, no JSON parse) from line 0 to the
  last wanted seq, in one `open`. So a match at seq S pins the whole prefix, and edits inside the
  prefix are caught. Cost is linear in S per run.
- A missing anchor file = empty (first use). A malformed line anywhere (also for other logs) =
  `AnchorError` = TRIPPED. Same seq with a different head, or seq going backwards, for one log =
  malformed.
- After ANCHOR_MISMATCH / ANCHOR_UNUSABLE nothing is anchored, and `ack` refuses (exit 20, no
  `HUMAN_ACK`). Reason: anchoring the replaced log would launder the mismatch. Consequence: a human
  has to move the anchor file away to restart. Not covered by a procedure yet.
- `verify --anchor`: missing anchor file, or no line for this log, is exit 20 (nothing was verified).
- Anchor write failure: new `Engine.note_write_failure(reason, "ANCHOR")` -> TRIPPED and the failure
  is saved in STATE; the later `ack` back-fills `AUDIT_WRITE_FAILED` (test
  `test_anchor_write_failure_is_exit_20_and_no_head`).
- `anchor_append` opens `O_RDWR|O_APPEND` (O_WRONLY made the tail-byte `pread` fail: found by the
  first test run).

## Mutations (script `mut.py` in the scratchpad, each restored from a copy; suite = both new files + test_risk_cli, test_engine, test_engine_ack_backfill)
First round, 26 mutations: 24 red; survivors:
- M3 (`seq_id`/`prev_hash` of the wanted record not checked) -> added
  `test_record_with_right_hash_but_wrong_seq_id_or_prev_hash_is_refused` (forged log with a
  consistent hash).
- M22 (`verify` tolerates a missing anchor file): same exit code 20 either way (via "no line");
  the test now also asserts the message `not found`.
Second round: M3 and M22 red; no survivor in the final run. After restore: 431 passed.
Mutations: chain hash unchecked, wanted hash ignored, seq/prev unchecked, short log passes, no
short-write check, no torn-tail check, no fsync, no O_APPEND, no flock, head shape unchecked,
monotone check removed, torn anchor accepted, bad anchor skipped, first line used instead of last,
mismatch ignored, mismatch does not trip, anchor write failure does not trip, anchor never appended,
head printed after mismatch, ack ignores mismatch, verify checks only the last line, verify
tolerates a missing file, verify passes with no lines, other logs' lines not filtered,
`note_write_failure` forgets the failure, ANCHOR_MISMATCH record not written.

## Final gate
`./check.sh` -> `431 passed` (release), `431 passed` (ASan+UBSan), `audit-gate: 0 findings`,
`=== ALL_CHECKS_PASSED ===` (364 + 67 new).

## Not verified
- No real power-loss or crash test of the anchor fsync (only that `os.fsync` is called, and the
  directory for a new file).
- No concurrent-run test of the anchor file (flock presence is tested, not contention).
- Only the last anchor line is checked before a run; earlier lines are checked by `verify --anchor`.
- Time cost on a large log was not measured (linear in the anchored seq; hypothesis: fine for the
  log sizes used so far).
- Off-machine anchoring (commit and push the file) is documented, not exercised.
- A human procedure to reset after ANCHOR_MISMATCH does not exist yet.
- Behaviour with the anchor file on a different filesystem or NFS: not tested.
