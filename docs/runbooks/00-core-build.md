# Runbook 00: the core (first 32 commits, 2026-11-28 to 2026-11-30)

Covers everything before runbook 01: the C++ kernels and their ABI, sanitizers, the zero-allocation
check, ABI fuzzing, the circuit breaker, the first audit log, the engine, `audit-gate`, the
benchmarks, `check.sh`, the Zone A/B launchers and isolation tests, and the Zone B experiment.

How this was written (2026-12-02): from the git history (`decd931` .. `3a5f7fc`), the case studies in
`docs/case-studies/`, the specs in `docs/`, and the current code. It was NOT written while those
commits were made. Every "Result" below is either "run 2026-12-02" (re-run for this runbook on
`main` at `82a8e7e`, in a Linux container with g++ and Python 3.12) or "from the record" (taken from
a case study or `infra/results.md`, not re-run). Later changes are pointed to, not repeated.

## 0. Rebuild in one command, then read why
```bash
cd ~/projects/paranoid-audit-infra
./check.sh            # builds, tests, sanitizers, allocation check, audit-gate, benchmarks
```
Result (run 2026-12-02):
```
[1/5] Python syntax
[2/5] Release build            BUILD_OK
[3/5] Tests (release)          554 passed
[4/5] Tests (ASan+UBSan)       554 passed  SANITIZER_OK
[4b] Zero-allocation hot loop  allocations_in_hot_loop=0 var=0.0833333 sum=-1000  ALLOC_OK
[4c] audit-gate on this repo   audit-gate: 0 findings (0 errors)
[4d] Fail->Pass benchmarks     4 x PASS
[4e] launcher syntax
[5/5] Spec files present       === ALL_CHECKS_PASSED ===
```
`check.sh` needs `.venv` (`python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`) and
`g++` with C++20; `scripts/bootstrap.sh` (REBUILD.md section 2) does both.

## 1. C++ kernels and the ABI (`decd931`, `c3308d1`, `0eb8296`, `64fae81`)
Files: `runtime_shield/include/{welford,neumaier,var_es}.h`, `runtime_shield/src/*.cpp`.
- `welford_update` / `welford_variance`: streaming mean and variance.
- `neumaier_add`: compensated summation (keeps the 1 in `1e100 + 1 - 1e100`).
- `var_es`: VaR and Expected Shortfall with `k = ceil(alpha*n)`, no interpolation, a
  caller-allocated work buffer, and validation before the sort.

The contract (`docs/ABI_CONTRACT.md`) is what makes the boundary checkable:
1. flat `extern "C"`, `noexcept`, `int32_t` status; built with `-fno-exceptions -fno-rtti`;
2. no ownership transfer: the caller allocates every struct and buffer; null pointer -> 5;
3. boundary structs start with `uint32 struct_size; uint32 abi_version`, are standard layout,
   and have `static_assert`s on size and offsets; the Python tests compare the layout via ctypes;
4. status codes: 0 OK, 1 NON_FINITE_INPUT, 2 INVARIANT_BREACH, 4 ABI_VERSION_MISMATCH,
   5 INVALID_ARGUMENT (3, 6, 7 reserved);
5. state changes only after every check passed: a rejected input never changes the state.

Numerical rules (`docs/NUMERICAL_POLICY.md`): no `-ffast-math`, `-ffp-contract=off` (no fused
multiply-add changing results between builds), non-finite input is rejected, never skipped.

Build (`build.sh`, release):
```bash
g++ -std=c++20 -O2 -Wall -Wextra -Wpedantic -Werror -fno-exceptions -fno-rtti \
  -ffp-contract=off -fno-fast-math -fPIC -shared -Iruntime_shield/include \
  runtime_shield/src/welford.cpp runtime_shield/src/neumaier.cpp runtime_shield/src/var_es.cpp \
  -o build/libwelford.so
```
Tests (run 2026-12-02, counts from `pytest --co`): `test_welford.py` 10, `test_welford_property.py` 2
(hypothesis), `test_neumaier.py` 8, `test_var_es.py` 17, `test_var_es_tolerance.py` 8,
`test_var_es_pow2.py` 6.

Mistakes on the way, from the record:
- Case study 5: the "naive sum" baseline used Python's `sum()`, which is itself compensated in
  Python 3.12, so the test could not show the difference. Fixed in `0eb8296` with an explicit loop.
- Case study 6: the first claimed rounding trap (`0.95*100`) was false and had not been run. The
  real one is `0.07*100 = 7.000000000000001`. The first tolerance (`1e-9*n`) was later found wrong
  for large n: defect D1, fixed in `ac860e5` (runbook 03 section 2).

## 2. Sanitizers and the zero-allocation check (`5aa6062`, `0b16210`)
`san.sh` rebuilds the library with `-fsanitize=address,undefined,float-divide-by-zero,
float-cast-overflow -fno-sanitize-recover=undefined` and runs the WHOLE Python test suite against it
(`WELFORD_LIB=build/libwelford_san.so`, `LD_PRELOAD` of libasan). Result (run 2026-12-02): 554 passed.

`alloc.sh` builds `tests/alloc/alloc_test.cpp`, which replaces `operator new`/`new[]` with a counting
version and counts only while the hot loop runs. Result (run 2026-12-02): `allocations_in_hot_loop=0`.

## 3. ABI fuzzing (`3a8f009`, case study 2)
`tests/unit/test_fuzz_abi.py` (14 tests, hypothesis) feeds random bytes as the state struct. It found
two bugs that the hand-written tests and the sanitizers missed, because the public API could not
produce those states:
- `welford_variance` returned OK with a negative variance for count = 2^56 and a tiny negative m2;
- `neumaier_add` with count = 2^64-1 wrapped the counter to 0 and returned OK.
Fix: corrupt state -> INVARIANT_BREACH; counter saturation rejected. Lesson: test the boundary with
inputs the API "cannot" produce, because another caller (or memory corruption) can.

## 4. Circuit breaker (`1f1459e`)
`governance/breaker.py`: `step(state, event, now_ns)` is a pure function with an injected clock.
- Any hard fault (HARD_DEADLINE, NON_FINITE, INVARIANT_BREACH, ABI_MISMATCH, AUDIT_WRITE_FAILED)
  -> TRIPPED, from every state.
- NORMAL -> DEGRADED when `slow_n` of the last `window_m` events were SOFT_SLOW.
- DEGRADED -> NORMAL after `clean_k` clean events in a row.
- TRIPPED stays TRIPPED; only HUMAN_ACK moves it to RECOVERY_PENDING.
- RECOVERY_PENDING -> NORMAL after `clean_k` clean events; one SOFT_SLOW sends it back to TRIPPED.
Actions: NORMAL ALLOW, DEGRADED CAP_EXPOSURE, TRIPPED NO_NEW_EXPOSURE. Tests: `test_breaker.py` 25
(count run 2026-12-02).

## 5. Audit log v1 (`85b1524`, `5b2d0c3`, `7004722`) and why it was replaced
JSONL with a SHA-256 chain (`prev_hash`, `entry_hash`), `seq_id`, `flock`, `O_APPEND`, `fsync`.
Case study 1: `orjson.dumps(float("inf"))` gives `null` with no error, so the record of WHY the
breaker tripped is silently lost while the chain still verifies. v1 encoded NaN/Inf as strings;
`5b2d0c3` injected disk-full and fsync failures (`test_audit_failures.py`, 3 tests); `7004722` added
`--expect-head` anchoring and the `head`/`verify` CLI.
v1 had defects D2-D4, H1, H2 (whole-file reread per append, NaN vs "NaN" ambiguity, raw exceptions,
torn tail, no directory fsync). All fixed by audit log v2: runbook 03 section 6, `da080c9`.

## 6. Engine (`ee99898`)
`governance/engine.py` wires `var_es` + breaker + audit log. `evaluate` refuses when TRIPPED, maps
the kernel status, non-finite output and latency to a breaker event, appends it to the audit log, and
returns `var`/`es` only if the resulting action is ALLOW or CAP_EXPOSURE; a failed audit write is
AUDIT_WRITE_FAILED, which trips the breaker, so nothing is served without a record (fail-closed). Tests: `test_engine.py` 8.
The real entry point came later: `risk_cli` (runbook 04, G1).

## 7. audit-gate (`f344400`, `5061dd3`, `0e1030e`, `71f0e4f`, `0830e3e`, case study 4)
`python -m harness.audit_gate PATH`: a static scanner, run by `check.sh` on the whole repo.
| Rule | Severity | Flags |
|---|---|---|
| AG001 | error | fast-math flags or pragmas (they disable NaN/Inf detection) |
| AG002 | warning | dynamic allocation in C++ (check it is not in a hot path) |
| AG003 | error | `orjson` used without the sanitizer (Python `ast`, not regex) |
| AG004 | error | sort/select with no isfinite/isnan/isinf/sanitize call EARLIER in the SAME function (`extern "C"` and `namespace` blocks are transparent); matches names only, it does not prove the same array was checked |
| AG005 | warning | `alignas` in an `extern "C"` struct |
| AG006 | error | `throw` in code built with `-fno-exceptions` (written by a free model in Zone B, hardened by hand) |
`# audit-gate: ignore` on a line suppresses it; every use is a deliberate, reviewed exception.
Case study 4: the first regex version flagged its own comments and strings, and skipped any path
containing `fixtures`, so it reported 0 findings while scanning nothing; it also read `__pycache__`.
Fix: strip comments and string literals before matching, `ast` for AG003, edge fixtures.
Tests: `test_audit_gate.py` 4, `test_audit_gate_edge.py` 3, `test_audit_gate_ag006.py` 2,
`test_audit_gate_ag006_edge.py` 12. Limit: it is a lint, not a proof (T9).

## 8. Fail->Pass benchmarks (`5bbc8ec`)
`benchmarks/run_benchmarks.sh`: each row shows the default behaviour failing and ours passing.
Result (run 2026-12-02):
| # | Case | Default | Ours |
|---|---|---|---|
| 1 | `1e100+1-1e100` | naive = 0.0 | neumaier = 1.0 |
| 2 | NaN in VaR input | naive_var = 4.0, no error | rc = 1, outputs untouched |
| 3 | Inf in the audit log | orjson `{"loss":null}` | `{'$nf': '+Inf'}`, chain ok |
| 4 | tail latency | no reaction | NORMAL -> DEGRADED -> TRIPPED |

## 9. Zones and isolation (`71f0e4f`, case studies 3 and 7)
- Zone A (`~/bin/zone-a`): private local assistant for the vault. No network namespace route to the
  internet; reaches Ollama on Windows only through a Unix-socket bridge.
- Zone B (`~/bin/zone-b`): cloud agents (OpenCode) on public-grade code only.
Case study 3: the first design (`unshare -r -n`) cut Ollama off too, because each network namespace
has its own loopback; hence the socket bridge (since 2026-12-01 a filtering bridge, runbook 03 sec. 5).
Case study 7: Qwen3.5 9B in Zone A answers, but OpenCode's agent loop with it did not work reliably
(43 s first answer in thinking mode; `/v1` ignores `num_ctx`, use `OLLAMA_CONTEXT_LENGTH=8192`).

`infra/install.sh` copies `infra/launchers/*` to `~/bin`. Isolation checks (needs bwrap, socat, jq
and Ollama; owner's WSL, not run for this runbook):
```bash
infra/isolation_tests.sh      # passed=5 failed=0 on 2026-11-30 (owner)
```
| Test | Expects |
|---|---|
| T1 | Zone B cannot see the vault, `~/.ssh` or `/mnt/c` (absent or empty) |
| T3 | Zone A cannot resolve names (curl exit 6) |
| T3b | Zone A cannot reach a raw IP (curl exit 7) |
| T4 | Zone A reaches the model through the bridge |
| T5 | Zone A has no OpenCode credential file |
Later hardening of both launchers: runbook 03 sections 4-5, runbook 05 section 2 (judge mode).

## 10. Zone B experiment (`ab5e7da`, `0830e3e`, `3a5f7fc`, case study 8, `infra/results.md`)
A free cloud model in Zone B got a task; `infra/judge.sh` decided.
- Task A (add rule AG006): judge PASS, 10/10 hidden cases; 4-line diff; its own test was weak and
  was hardened by hand. Model, turns and time were NOT recorded.
- Task B (fix an injected Neumaier bug): PASS but inconclusive: the injection commit was in the git
  history, so the answer was readable.
- Run B2 (2026-11-30, from `infra/results.md`): copy with a single commit, real repo hidden, model
  DeepSeek V4.1 Flash Free, about 2m47s, 0 extra turns, judge PASS, patch exactly reverts the
  one-operator change. One run, one model: not a success rate.
The judge itself was later found unsafe (T6, an agent-written `.git/config` runs on the host) and
was rewritten: runbook 02.

### Rebuild gap found while writing this runbook, closed the same night
`infra/zone_b_run.sh` needs the tag `zone-b-bug-baseline`; case study 8 also names `zone-b-baseline`
and `zone-b-baseline-b`. On 2026-12-02 the GitHub repo had NO tags, and Task B's prompt file
`infra/tasks/task_b.md` is not on `main`, so the experiment could not be re-run from the repo alone.
The owner pushed the tags (2026-12-02):
```bash
git push origin --tags
git ls-remote --tags origin
# ab5e7daa16eee504da1e13a8c7f6e32524a3f81e  refs/tags/zone-b-baseline
# 0830e3eacb5f8264ffecf9a4fd314721affcdfa6  refs/tags/zone-b-baseline-b
# 9547b126f5edb8f30967df1dda33935a97af9bbc  refs/tags/zone-b-bug-baseline
```
`zone-b-bug-baseline` points to `9547b12` ("chore: inject Neumaier branch bug and task B"), which is on
no branch and contains `infra/tasks/task_b.md`; `zone_b_run.sh` takes the copy from that tag, so the
prompt file comes with it. Tags are not covered by the branch ruleset `protect-main`, so a second ruleset protects every tag
from deletion and from being moved:
```bash
gh api -X POST repos/quantart61-ux/paranoid-audit-infra/rulesets --input - <<'JSON'
{"name":"protect-tags","target":"tag","enforcement":"active",
 "conditions":{"ref_name":{"include":["~ALL"],"exclude":[]}},
 "rules":[{"type":"deletion"},{"type":"non_fast_forward"},{"type":"update"}]}
JSON
gh api repos/quantart61-ux/paranoid-audit-infra/rulesets --jq '.[] | [.name, .target, .enforcement] | @tsv'
# expected: protect-main  branch  active  /  protect-tags  tag  active
```

## 11. What to read next
Runbook 01 (Claude Code hardening), 02 (T6-safe judge), 03 (level-2 work, zones, audit v2),
04 (engine back-fill, fixtures, risk CLI), 05 (T11 anchoring, G2, CI, branch protection).
