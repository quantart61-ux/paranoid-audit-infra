# Task 7 evidence (2026-12-01, nothing committed)

T11 gap: `risk_cli run`/`ack` without `--anchor` bypassed the anchor (STATUS 3b, runbook 05 section 1.4).

Scope: `governance/risk_cli.py` (+56/-20), NEW `tests/unit/test_risk_cli_anchor_bound.py` (23 tests),
docs (`STATUS_AND_PLAN.md`, `THREAT_MODEL.md`, this file). Not touched: protected files, old tests.
Baseline before any change: `pytest -q tests` -> 431 passed.

## Behaviour
- STATE gets an optional key `anchor` = `os.path.realpath(--anchor)`, written by `save_state` in the same
  atomic save as the state (binding only on a successful state write). Old STATE without the key stays valid.
  A present key must be an absolute-path string, else STATE is corrupt (TRIPPED, as before for any bad shape).
- `_binding()` runs inside the lock, before the engine is built and before anything is written. Bound and
  (no `--anchor` or another real path) -> stderr names the bound path, exit 2, no log record, no state
  write, no anchor line. `verify` untouched. `load_state` and `save_state(path, bs, wf)` keep their old
  signature/return (new `load_state_bound`, optional `anchor` argument).
- Unbind/rebind via CLI: none (open item, owner procedure to decide).

## Red before the fix
`pytest -q tests/unit/test_risk_cli_anchor_bound.py` on the unchanged code: `10 failed, 13 passed`.
The 13 that passed before are NOT evidence for the new code: the "does not bind" tests (crash, failed
save, failed os.replace, bad alpha) are trivially true when nothing binds; the malformed-`anchor`-value
tests pass because an unknown key was already corrupt; verify, relative spelling, no-state run and
unbound-old-STATE tests describe behaviour that must not change. They are guards, kept on purpose; the
mutations below show which of them can fail.

## Mutations (script in scratchpad, each restored byte-identical, checked with `cmp`)
| # | Mutation | Result on the new file |
|---|---|---|
| M1 | check removed in `ack` | RED, 3 failed |
| M2 | check removed in `run` | RED, 4 failed |
| M3 | compare the raw `--anchor` string instead of the real path | RED, 2 failed (symlink, relative) |
| M4 | bind before the state write (early `save_state` in `run`) | RED, 1 failed (`test_a_crash_during_the_run_does_not_bind`) |
| M5 | `ack` saves without the binding | RED, 2 failed |
| M6 | `run` saves without the binding | RED, 2 failed |
| M7 | `anchor` value in STATE not validated | RED, 5 failed |
| M8 | refusal only for a different path, not for a missing `--anchor` | RED, 5 failed |
| M9 | `save_state` never writes the key | RED, 10 failed |
Mistake of mine: the first M4 was badly built (`*load_state()` passed too many arguments, 18 failed
with TypeError), so that result was discarded; M4 above is the corrected rerun.

## Shown by running (scratch dir)
bound `run` rc 0; `run` without `--anchor` rc 2 with `error: STATE is bound to anchor D/anc; got no
--anchor; nothing done`; after removing the `anchor` key from STATE by hand, `run` without `--anchor` rc 0.

Follow-up (docs only, no code or test change): runbook 05 sections 1.2 and 1.4 and `docs/GOVERNANCE_POLICY.md` exit-code table updated for exit 2 and the FIXED status.

## Final gate
`./check.sh` -> `454 passed` (release), `454 passed` (ASan+UBSan; check.sh printed the line twice: 454 and 454), `audit-gate: 0 findings`, `=== ALL_CHECKS_PASSED ===` (431 + 23).

## Decisions and NOT verified
- Binding also happens when the first call with `--anchor` ends TRIPPED because that anchor is
  unusable (the STATE is saved, so the write succeeded). Hypothesis: harmless; not discussed with the owner.
- Not covered: hand-editing, deleting or corrupting STATE removes the binding (STATUS 3b, residual).
- The lock file `STATE.lock` is still created by a refused call (it is the pre-existing lock, not a record).
- No concurrent-run test of the binding; no test with the anchor file on another filesystem.
- The task text I received was cut off after "new residual: hand-editing"; I read it as hand-editing STATE.
