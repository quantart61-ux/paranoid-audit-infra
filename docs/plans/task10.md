# Task 10 evidence (2026-12-01, owner decision option A, nothing committed)

T11 recovery: `risk_cli rebaseline` and `risk_cli rebind`, plus the anchor-file rule that lets a `seq`
go back on a `rebaseline` line, and `verify --anchor` over every segment.

Scope: `governance/audit.py` (+89/-15: `anchor_append(prev=)`, `_anchor_parse`, `anchor_segments`,
`check_segments`), `governance/risk_cli.py` (+151/-7), NEW `tests/unit/test_risk_cli_rebaseline.py`
(59 collected) and `tests/unit/test_risk_cli_rebind.py` (21 collected), docs (`GOVERNANCE_POLICY.md`,
runbook 05 section 1.4, `STATUS_AND_PLAN.md`, `THREAT_MODEL.md` T11, this file). Not touched:
protected files, old tests. Size: about 240 added lines in `governance/`, above the 100-line split
limit of CLAUDE.md section 5; the owner specified it as one task and I did not split it.
Baseline before any change: `.venv/bin/pytest -q tests` -> 456 passed.

## Decision taken during the task (owner answered, option 1 plus one rule)
Found by running the tests, not by reading: `rebaseline` is allowed only when the anchor check of L
FAILS, so the last anchor line of the old log never matches the old log. `verify --anchor` therefore
cannot run `check_records` on an old segment (it would be red after every rebaseline). Owner chose:
an old segment is reached through record 0 of the next log; `prev_anchor` must equal the old segment's
last line; if `old_log` was not null the file must exist next to L with exactly `old_log_sha256`, else
verify FAILS (deleting or editing the evidence is tampering); "not verifiable" only when `old_log` was
null at rebaseline time. Tests for both cases exist (see below).
Not done from that answer: the message does not print how many older anchor lines still match the old
log (I judged it informational and left it out).

## Other interpretations of the task text (mine)
- Refused with exit 2 when STATE is missing or unusable (a corrupt STATE loads as TRIPPED, I do not
  treat that as a TRIPPED to rebaseline), when STATE is bound to another anchor, when the anchor file
  is unusable (the last line to reference cannot be read), and when the anchor has no line for L
  (the check passes, so `use ack`).
- `rebaseline` saves STATE with the binding like `ack` does, so an unbound STATE becomes bound to A.
- `old_log` in the REBASELINE record is the file NAME (same directory as L), not a path.
- The old name is claimed with `os.link` (never overwrites; `n` counts up), then unlinked. If it fails
  half-way nothing is rolled back (documented).
- `rebind` requires NEW to exist and to have a line for L (an empty NEW would defeat anchoring).
- Lines of OTHER logs in the anchor file are only shape-checked (as before); their rebaseline `prev` is
  not compared with anything.

## Red before
Both test files on the unchanged code (`rebaseline`/`rebind` unknown, argparse exits 2):
`53 failed, 17 passed`. The 17 that passed are NOT evidence for the new code: they are "must refuse /
must stay malformed" tests that argparse's exit 2 or the old `anchor_read` already satisfied
(`test_anchor_read_rejects_*`, `..._still_rejects_a_backward_seq_without_the_rebaseline_flag`, ...).
My first version of the refusal tests also passed for the wrong reason (argparse exit 2); I added a
required message fragment to every refusal test before writing any code (`not TRIPPED`, `use ack`,
`--confirm-history-lost`, `does not exist`, `unusable`, `already bound`, ...).
After the code: 73 passed, then 80 after the survivor tests (see below).

## Mutations (script `mut10.py` in the scratchpad; each restored and checked with `cmp`)
Suite for each: the two new files + `test_risk_cli_anchor.py`, `test_risk_cli_anchor_bound.py`,
`test_audit_anchor.py`, `test_risk_cli.py`. 42 mutations on the final code: all red.
First round: 39 of 42 red; survivors and what fixed them:
- A11 (`old_log` null with a sha accepted) -> `test_verify_fails_when_old_log_is_null_but_a_sha_is_recorded`
- A12 (`old_log` not a plain file name) -> `test_verify_fails_when_old_log_is_not_a_plain_file_name`
  (4 names: `sub/old.jsonl`, `../x.jsonl`, empty, `/etc/hostname`; the forged chain is hash-valid)
- R10 (write failure not remembered in STATE) -> `test_write_failures_are_remembered_in_state_for_the_back_fill`
Second round, only those three: all red.
Mutated: prev not checked / seq only / as first line; plain backward seq accepted; flag truthy; prev keys;
`anchor_append` without prev; sha not compared; prev_anchor not compared; last segment not checked;
segments not split; missing old log tolerated; old segment not followed; no confirm check; state need
not be TRIPPED; anchor check passing allowed; unusable anchor allowed; rename overwrites; sha not
computed; old name not recorded; old log not removed from its name; rebaseline line without prev;
write failure not tripping / exit 0; binding not enforced; empty by/reason (both commands);
REBASELINE prev_anchor wrong; rebind: unbound allowed, same anchor allowed, empty NEW allowed,
mismatch ignored, NEW never anchored, binding saved wrong (success and failure), no REBIND record,
old/new swapped, failure exits 0; verify using the old whole-file check; rebaseline saving NORMAL.

## Shown by running (scratch dir, real CLI; transcript in runbook 05 section 1.4.1 and 1.4.2)
cut log -> `ack` exit 20; `rebaseline` without the flag exit 2; with it: head printed, the old log is
`log.rebaseline-20261201T173212Z-1`; `run` still TRIPPED; `ack` -> RECOVERY_PENDING; `verify --anchor`
`ok, 3 anchored records; 2 segments; anchor lines: 5`; a second `rebaseline` exits 2 (not TRIPPED);
`rebind` to a copy of the anchor file works, `run` with the old anchor is refused, `verify` against the
new one is ok.

## Final gate
`./check.sh` -> `536 passed` (release), `536 passed` (ASan+UBSan), `audit-gate: 0 findings`,
4 benchmarks PASS, `=== ALL_CHECKS_PASSED ===` (456 + 80).

## NOT verified
- No power-loss test of the rename/link/unlink sequence or of its directory fsync (no test fails if
  `_fsync_dir` is removed from `_move_log_aside`).
- No concurrent-run test (the STATE lock is used, contention is not tested).
- `rebind` does not check L against the OLD anchor, and does not compare older NEW lines with L.
- `verify` does not compare older anchor lines of an old segment with the old log (by design, see above);
  an edit of such a line other than the last one is not detected.
- Symlinked L: `os.link` links the symlink itself; not tested.
- Hardlinks unsupported on the filesystem: `rebaseline` would fail with exit 20; not tested.
- Anchor file or log on another filesystem / NFS: not tested.
