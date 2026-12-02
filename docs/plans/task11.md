# Task 11 evidence (2026-12-01, nothing committed)

T11 gap: the off-machine copy (`scripts/anchor_push.sh`) was run by hand; between pushes the anchor was local only.

Scope: `governance/risk_cli.py` (+124/-27 by `git diff --numstat`; above the 100-line limit of CLAUDE.md
section 5, the owner gave the task as one piece), NEW `tests/unit/test_risk_cli_anchor_push.py` (33 tests, 451 lines), docs
(`GOVERNANCE_POLICY.md`, runbook 05 1.5, `STATUS_AND_PLAN.md` 3b, `THREAT_MODEL.md` T11, `REBUILD.md` line 1
status). Not touched: protected files, old tests. Baseline before any change: `pytest -q tests` -> 554 passed.

## Behaviour
- `--anchor-push CLONE_DIR` on `run`, `ack`, `rebaseline`, `rebind`; without `--anchor` -> exit 2, nothing written.
- After a successful anchor write: `_PUSH_SCRIPT` (absolute, from `__file__`) `ANCHOR --clone CLONE`, Popen with a
  list (no shell), own session, `communicate(timeout=60)`, on timeout `killpg(SIGKILL)`.
  exit 0 nothing; exit 3 -> breaker forced TRIPPED + `ANCHOR_PUSH_ALERT {detail}` + command exit 20;
  anything else (exit 20, other code, cannot start, timeout) -> `ANCHOR_PUSH_FAILED {exit, detail}` (exit null
  on timeout), warning on stderr, breaker and exit code unchanged.
- STATE key `anchor_push` (absolute path string, only valid with `anchor`), real path of the clone, stored in the
  first successful save made with the option (also when that push failed). `_push_binding()` runs inside the lock
  before anything is written: bound and (no option or another real path) -> exit 2. Old STATE stays valid.
- `load_state_bound` now returns 5 values (was 4); no caller outside `risk_cli.py`.

## Red before the code
I wrote the code first and the tests second (against the rule "red first"); I then put the HEAD version of
`risk_cli.py` back in place (copy kept, restored with `cmp` identical) and ran the new file: `33 failed`.
Including guards that fail only because the option does not exist yet (`test_verify_is_unchanged` uses `run`
with the option); they are not evidence of the new behaviour on their own, the mutations below are.

## Mutations (script in scratchpad, each restored byte-identical, checked with `cmp`)
All 33 RED on the new test file (counts are failed tests):
M1 run never pushes 13 | M2 ack never pushes 3 | M3 rebaseline never pushes 2 | M4 rebind never pushes 2 |
M5 exit 3 not an alert 4 | M6 alert does not trip 3 | M7 alert not logged 2 | M8 alert returns False 4 |
M9 ack ignores alert exit 1 | M10 rebaseline ignores alert exit 1 | M11 rebind ignores alert exit 1 |
M12 failed push trips 5 | M13 failed push not logged 4 | M14 no warning 4 | M15 failed push changes exit code 31 |
M16 ok push logged 5 | M17 no timeout 1 | M18 timeout kills only the script, not its child 1 |
M19 script from PATH 15 | M20 shell=True 14 | M21..M24 binding check removed in run/ack/rebaseline/rebind 3/1/1/1 |
M25 raw clone string compared 1 | M26 missing option allowed 5 | M27 key never written 12 | M28 save_state drops key 12 |
M29 key value not validated 5 | M30 key without `anchor` accepted 1 | M31 key not allowed 14 |
M32 `--anchor-push` without `--anchor` accepted 1 | M33 bind before the state write 5.
M17/M18 take about 30 s (they wait for the 30 s fake sleep): that is the failure showing, not a test slowness.

## Tests use
Real git, local bare repo with `receive.denyNonFastForwards` and `receive.denyDeletes`, real `anchor_push.sh`, no network.
Refused push: a `pre-receive` hook in the bare repo. Pull failure: bare repo removed. ALERT: an old anchor line
rewritten (last line intact, so risk_cli's own check passes). Timeout: fake script and `_PUSH_TIMEOUT=1` by monkeypatch.

## NOT verified
- No run against the real GitHub repo `quantart61-ux/paranoid-anchors` (no network use).
- ALERT in `rebind` is only reachable when NEW already has a different off-machine copy; the test builds that.
- `ANCHOR_PUSH_*` records are appended after the anchor line was written, so they are not anchored until the next write.
- If the log write of an `ANCHOR_PUSH_FAILED` record itself fails, the breaker trips (pre-existing audit-failure rule).
- The push runs while STATE.lock is held: a slow push (up to 60 s) blocks other runs, which see "state busy" (exit 20).
- Concurrent-run test and a test with the clone on another filesystem: none.
