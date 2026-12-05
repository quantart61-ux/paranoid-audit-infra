# paranoid-audit-infra

Running AI coding agents on numerically sensitive code without trusting them.

The rule of this repo is *enforcement beats instruction*: a promise from a model proves nothing,
so every guarantee below is a kernel boundary, a test, a hook or a hash, and every claim points to
the test or the record that backs it. Where something is not proven, it says so.

It has three parts:

1. **A small numerical core** (C++20 behind a flat C ABI, Python governance on top) that refuses to
   return a wrong number: NaN/Inf rejected, no fast-math, VaR/ES with a fixed rounding rule, a
   4-state circuit breaker, a tamper-evident audit log anchored off the machine.
2. **Containment for the agents that write it** (Claude Code and OpenCode): OS sandboxes,
   permission rules, hooks, a judge that runs agent work without letting it touch the host, and a
   threat model where every control is marked proven, partial, open or accepted.
3. **A record of what broke**: case studies and runbooks with the exact commands and output,
   including attacks that worked against earlier versions of these controls.

## Run everything

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./check.sh
```
Ubuntu 24.04 (tested on WSL2), g++ with C++20, Python 3.12. `check.sh` builds the core, runs the
test suite twice (release, then ASan+UBSan), checks that the hot loop allocates nothing, runs the
`audit-gate` scanner on the repo and runs the Fail->Pass benchmarks. Last run (2026-12-05, `d8c8b29`, a cloud
container with Python 3.13, not the WSL2 setup above): 602 tests passed in both builds, `allocations_in_hot_loop=0`, 0 audit-gate findings. CI runs the same
script on every pull request; `main` only changes through a pull request with that check green.

## Agent failures found by running them, not by reasoning

Each of these was reproduced, fixed, and is now covered by a test. Details and output are in the
runbooks.

| What happened | Where it was | Why it matters | Fixed by | Record |
|---|---|---|---|---|
| An agent-written `.git/config` (`core.fsmonitor`, a diff `textconv` driver) runs code **on the host** when the judge runs `git status`/`git diff`; `git -c` flags do not cover all paths | in use (first judge) | the "safe" judge was the escape route | `git archive` from the real repo, plain `diff`/`cmp`, pristine `check.sh` inside bwrap | runbook 02 |
| In a judge session the agent could create `conftest.py`, `pytest.ini`, `json.py` or `sitecustomize.py` at the repo root; pytest loads a root `conftest.py` | in use (deny-list launcher) | the agent could change how its own work is graded | judge mode mounts the copy read-only and opens only an allow-list (32/32 checks; the deny-list launcher failed 18) | runbook 05 §2.3 |
| `check.sh` could not run green inside a judge session at all (`compileall` on a read-only `tests/`) | in use | an agent could never see an honest green | `PYTHONPYCACHEPREFIX=/tmp/pycache` in judge mode | runbook 05 §2.3 |
| Cut the log and delete the bound anchor file: treated as "no anchor yet" | in use (since anchors were added) | `run` and `verify` passed on a cut log | a bound STATE with a missing anchor is TRIPPED | `docs/plans/task10.md` |
| Claude Code ends a turn after 9 consecutive Stop-hook blocks, above the hook's own cap of 10 | in use (seen in a live session) | the hook's "task is NOT done" message was never shown | hook cap lowered to 6 | `docs/plans/task9.md` |
| A proposed Stop hook kept its "last green" cache in `$TMPDIR`, which the agent sandbox can write | caught in review, never installed | a forged cache file let the agent stop on a red tree without running `check.sh` | state in a fixed directory the sandbox cannot write; a test forges the file | `docs/plans/task9.md` |
| A proposed `rebind` accepted a forged anchor; a normal `ack` then recovered a cut log without the history-loss flag | caught in review, never merged | one recovery path bypassed the safeguards of the other | `rebind` requires the old anchor to verify too | `docs/plans/task10.md` |
| A test asserted a killed child was gone with `kill(pid, 0)`; where PID 1 does not reap, the zombie looks alive | caught in review | a test that passes only on some machines | a zombie counts as dead (`/proc/<pid>/stat`) | PR #15 |

Two more from building the core: `orjson` writes NaN as `null` with no error, so the reason the
breaker tripped is silently lost (case study 1); random state bytes at the C ABI found two bugs the
hand-written tests and the sanitizers missed (case study 2).

## The numerical core and its governance

- `runtime_shield/`: Welford variance, Neumaier sum, VaR/ES (`k = ceil(alpha*n)`, no
  interpolation). `extern "C"`, `noexcept`, no exceptions or RTTI, no allocation, caller-owned
  buffers, `-ffp-contract=off`, no fast-math. Rejected input never changes state.
  Contract: [`docs/ABI_CONTRACT.md`](docs/ABI_CONTRACT.md), [`docs/NUMERICAL_POLICY.md`](docs/NUMERICAL_POLICY.md).
- `governance/breaker.py`: NORMAL / DEGRADED / TRIPPED / RECOVERY_PENDING as a pure function with an
  injected clock. Any hard fault trips it; only a human acknowledgement leaves TRIPPED.
- `governance/audit.py` (log v2): JSONL with a SHA-256 chain computed over the raw bytes (never
  re-serialized), a strict parser (no duplicate keys, exact 64-bit integers, no overflowing floats),
  non-finite values as `{"$nf": "NaN"}` so they cannot be confused with the string `"NaN"`, fsync of
  the file and its directory. 13 golden fixtures in `tests/fixtures/audit_v2/` are the contract for a
  second implementation in another language.
- `governance/risk_cli.py`: the real entry point.
  ```bash
  python -m governance.risk_cli run --losses FILE --alpha 0.95 --log LOG --state STATE \
      --anchor ANCHOR --anchor-push ~/paranoid-anchors
  ```
  Exit 0 allow, 10 degrade, 20 refuse or any failure to log, 2 bad invocation. Each write is anchored
  in a separate file bound to STATE, and the anchor is pushed to a public repo whose rules forbid
  deletion and force pushes; a local anchor that is no longer an extension of the pushed copy trips
  the breaker. `rebaseline` and `rebind` are the only ways out of a broken anchor, both logged.
  [`docs/GOVERNANCE_POLICY.md`](docs/GOVERNANCE_POLICY.md).
- `harness/audit_gate.py`: a static scanner (rules AG001-AG006: fast-math, allocation, raw
  `orjson.dumps`, sort without a finite check, `alignas` at the C boundary, `throw` under
  `-fno-exceptions`). Run it on any repo: `.venv/bin/python -m harness.audit_gate PATH`
  (exits 1 on an error finding).

Benchmarks (`benchmarks/run_benchmarks.sh`, run 2026-12-02):

| # | Case | Default | This repo |
|---|---|---|---|
| 1 | `1e100 + 1 - 1e100` | 0.0 | 1.0 (Neumaier) |
| 2 | NaN in VaR input | 4.0, no error | rc = 1, outputs untouched |
| 3 | Inf in the audit log | orjson writes `null` | `{"$nf": "+Inf"}`, chain valid |
| 4 | latency over budget | no reaction | NORMAL -> DEGRADED -> TRIPPED |

Case 2's "default" side is a plain sort written for the comparison, not anyone's real code.

## Containing the agents

| Layer | Where | Enforced by |
|---|---|---|
| Instructions | `CLAUDE.md`, `AGENTS.md` | the model (advisory only) |
| Permission rules | `.claude/settings.json` | Claude Code, before a tool runs |
| Hooks | `.claude/hooks/guard_paths.py` (protected paths), `.claude/hooks/stop_check.sh` (cannot stop while `check.sh` is red) | scripts run by Claude Code |
| OS sandbox | Claude Code sandbox; `infra/launchers/zone-a`, `zone-b` | bubblewrap |
| Judge | `infra/judge.sh`, `infra/zone_b_run.sh` | a fresh one-commit copy, pristine gate, read-only allow-list |
| Merge | GitHub ruleset on `main` and on tags | a pull request with CI `check` and `infra` green; no deletion or force push |

Zone A is an offline vault for private work: no network namespace route out, the local model reached
only through a filtering Unix-socket bridge. Zone B is for cloud agents on public-grade code: empty
`$HOME`, cleared environment, read-only `.git`, `.venv` and agent binaries.

Claude Code on the owner's machine writes code but never pushes; the owner commits and pushes its
work with one command (`scripts/ship.sh`), which refuses protected paths unless told otherwise and
never runs agent-written code on the host. A separate reviewing Claude session may push a feature
branch, open a pull request and merge it once every required check is green; the owner alone merges
changes to `CLAUDE.md`, `AGENTS.md`, `.claude/`, `.github/` or a ruleset (`CLAUDE.md` section 6).

## What is not proven

- Same-user attacks are out of reach of any local control: someone with the owner's account can
  delete the log, STATE and the local anchor together; only the off-machine copy shows it, and
  lines written after the last push are only local.
- `--anchor-push` costs about 3 s per call (git pull + push, measured) and holds the STATE lock
  meanwhile; concurrent callers are refused.
- `audit-gate` is a lint (regex plus Python `ast`), not a proof; its known false positives and
  misses are listed in `tests/fixtures/edge`.
- ABI fuzzing uses hypothesis, not coverage-guided fuzzing; no other compiler or platform tested;
  power loss is only simulated (dm-flakey `drop_writes`, ext4, one machine: 20/20 runs clean on
  2026-12-03, see T14). No run produced a torn tail, so that path is covered only by the dry mode
  and the SIGKILL tests.
- Breaker thresholds are defaults, not calibrated.
- The Zone B experiment is one run of one model on one task: not a success rate
  (case study 8, `infra/results.md`).
- Status of each threat: [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md) (17 threats: 13 mitigated,
  T8 and T14 with stated limits; 1 partial, T9; 3 accepted). Current state and open items: [`docs/STATUS_AND_PLAN.md`](docs/STATUS_AND_PLAN.md).

## Records

- Runbooks with exact commands and observed output, from the first commit:
  [`docs/runbooks/`](docs/runbooks/README.md) (00 core, 01 Claude Code hardening, 02 the T6 judge
  fix, 03 zones and audit log v2, 04 risk CLI, 05 anchoring, judge mode, CI and branch protection).
- Rebuild from an empty machine: [`docs/REBUILD.md`](docs/REBUILD.md) and `scripts/bootstrap.sh`.
- Case studies, each with the evidence, the fix and what is still unknown:
  1. [orjson turns NaN into null in the audit log](docs/case-studies/01-orjson-nan-to-null.md)
  2. [fuzzing the C ABI found two real bugs](docs/case-studies/02-fuzzing-c-abi-state.md)
  3. [network isolation and loopback](docs/case-studies/03-network-namespace-loopback.md)
  4. [the scanner flagged itself and skipped files](docs/case-studies/04-audit-gate-scanner-bugs.md)
  5. [a baseline test that passed for the wrong reason](docs/case-studies/05-python312-sum-compensates.md)
  6. [floating-point rounding in the VaR index](docs/case-studies/06-rounding-trap-0.07.md)
  7. [a local model that answers but cannot work as an agent](docs/case-studies/07-local-model-agent-loop.md)
  8. [what the Zone B experiment does and does not show](docs/case-studies/08-zone-b-experiment-honesty.md)
