# Task 8 evidence (2026-12-01, nothing committed)

Gap: no golden fixture for an overflowing float literal such as `1e999` (STATUS 3b; runbook 04 "Open";
`docs/plans/task4.md` mutation G8 "STILL GREEN").

Scope: `docs/plans/gen_audit_v2_fixtures.py` (+10 lines: 2 REJECT fixtures), docs (`STATUS_AND_PLAN.md`,
runbook 04, this file). Not touched: `tests/` (protected), `docs/plans/test_audit_v2_golden.py`, `governance/`.
All scratch work in `$TMPDIR`-style scratchpad `.../scratchpad/` (step2, genA, genB, mut, ctl).

## 1. Does the golden test iterate the manifest?
Yes for the per-file check: `test_fixture_matches_manifest` is parametrized over `sorted(_load())`, so new
manifest entries are tested with no change. NO for the count: `test_manifest_lists_exactly_the_fixture_files`
has `assert len(files) == 11`. With 2 new fixtures the manifest has 13 and that test fails (shown in step 4A).
A test change is therefore needed: `== 11` -> `== 13`, in `tests/unit/test_audit_v2_golden.py` (protected)
and in its source copy `docs/plans/test_audit_v2_golden.py`. Not done by me; the owner applies it (exact diff
in the final message).

## 2. Current verifier on 1e999 / -1e999 with a correct entry_hash (scratch, generator helpers, nothing in repo)
Line 2 `{"kind":"B","n":1e999}` with hash computed by `audit._hash_bytes` over the raw body:
```
pos verify_chain -> (False, 'line 2: invalid body: float out of range: 1e999')
neg verify_chain -> (False, 'line 2: invalid body: float out of range: -1e999')
```
Rejected by the number parser (`_finite_float`), not by `entry_hash mismatch`.

## 3. Fixtures added
`float_overflow_literal.jsonl` (`1e999`) and `float_overflow_negative.jsonl` (`-1e999`); line 1 valid via
`audit.append`, line 2 hand-made with `append_raw`; manifest: REJECT, line 2, `python_message_contains`
= `float out of range`.
- Two generations into two scratch dirs: `diff -r genA genB` -> identical.
- Each of the 11 old `.jsonl`: `cmp` against `tests/fixtures/audit_v2/` -> identical (all 11 "same").
- Manifest diff old vs new: only the two added entries.
- Generator sha256: `0017df2c50692018b2fd9064f9ab0286c86336fd2b2d2409f48e151bb21b196d`.

## 4. Mutation (scratch copy: governance/ + test + genA fixtures; repo untouched)
Mutation: `parse_float=_finite_float` -> `parse_float=float` in `parse_body` (`governance/audit.py:115`).
| Run | Result |
|---|---|
| A. no mutation, test as is (`== 11`), 13 fixtures | 1 failed (`test_manifest_lists_exactly_the_fixture_files`, `13 == 11`), 15 passed |
| B. no mutation, scratch test edited to `== 13` | 16 passed |
| C. MUTATED, scratch test `== 13`, 13 fixtures | 2 failed, 14 passed: exactly `test_fixture_matches_manifest[float_overflow_literal.jsonl]` and `[float_overflow_negative.jsonl]` ("must be rejected", `assert True is False`) |
| ctl. MUTATED, 11 old fixtures, test as is | 14 passed: the mutation survives without the new fixtures (control) |
| Restore | `cmp` scratch `audit.py` against the original and against `governance/audit.py`: identical; 16 passed |
Mistakes of mine: (1) my first run printed a header "D" for a control that I had not run; I then ran the
control properly (row ctl). (2) `cp -r tests/fixtures/audit_v2 ...` was blocked by a deny rule; I did not work
around it: the control fixtures were built from genA (11 files `cmp`-identical to the repo's) with the 2 new
manifest entries removed, so the control equals the old fixtures only through that `cmp` argument.

## Not verified
- The real `tests/fixtures/audit_v2/` still has 11 files (owner step pending); `./check.sh` result is in the
  final message.
- The Tier 2 (C++/other) verifier is not part of this task.

## Owner step (2026-12-01)
Ran `owner_fixtures.sh` outside Claude Code: generator hash checked, 11 old fixtures `cmp`-identical,
2 new fixtures + manifest copied, count 11 -> 13 in both test copies. Result of `./check.sh`: see the commit's PR.
