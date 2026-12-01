# paranoid-audit-infra

A small, verified workshop for writing numerically safe C++20/Python code with AI assistants.
Every claim below is backed by a test you can run with one command.

## Run everything

    ./check.sh

Builds the C++ core, runs the tests (release and ASan+UBSan), checks zero heap allocation
in the hot loop, runs the `audit-gate` scanner on this repo, and runs the Fail->Pass benchmarks.

## Requirements

- Ubuntu 24.04 (tested under WSL2), g++ with C++20, Python 3.12
- `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`

## Use the scanner on your own code

    .venv/bin/python -m harness.audit_gate path/to/repo

Prints `file:line: [severity] RULE message`, exits 1 if any error is found (CI friendly).

Last verified run: 124 tests passed (release and ASan+UBSan), 0 audit-gate findings.

## What is inside

- `runtime_shield/`: C++20 kernels behind a flat `extern "C"` ABI: Welford variance, Neumaier sum,
  VaR/ES (k = ceil(alpha*n), no interpolation). Non-finite input is rejected and never changes state.
- `governance/`: 4-state circuit breaker (pure function), tamper-evident audit log (SHA-256 chain),
  and an engine that wires them together and fails closed.
- `harness/audit_gate.py`: regex scanner with 6 rules (see below); includes `AG001` fast-math, `AG002` dynamic allocation
  in C++, `AG003` raw `orjson.dumps`. Suppress with `audit-gate: ignore AGxxx`.
- `benchmarks/`: four Fail->Pass scenarios.
- `docs/`: the rules (ABI, numerical policy, governance).
- `infra/`: sandbox launchers, a judge script and the log of the Zone B experiment (`infra/results.md`).

## Benchmarks (measured on the author's machine)

| # | Scenario | Naive result | This repo |
|---|---|---|---|
| 1 | 1e100 + 1 - 1e100 | 0.0 | 1.0 (Neumaier) |
| 2 | NaN in VaR input | returns 4.0, no error | rc=1, outputs untouched |
| 3 | Inf in audit log | orjson writes `null` | logs "+Inf", hash chain valid |
| 4 | Latency over budget | no reaction | NORMAL -> DEGRADED -> TRIPPED |

Scenario 2's "naive" side is a plain sort written for this comparison, not anyone's real code.

## Known limits

- Known limits of audit-gate (regex plus Python `ast`, not a full C++ parser; each is covered by `tests/fixtures/edge`):
  - A flag named inside a Python string (e.g. `"-ffast-math"` in a message) is reported (false positive).
  - `alignas` is reported in any file that contains `extern "C"`, even for internal structs.
  - Placement `new` is reported as an allocation; `new (std::nothrow)` cannot be told apart by regex.
  - `AG004` only checks that the file mentions finite/sanitize somewhere, not that it runs before the sort.
  - Python files that fail to parse are skipped for `AG003`.
  - `AG006` also reports the legacy `throw()` exception specification.
- The audit hash chain detects edits, deletions and reordering. Truncating the tail is only detected if the head hash is stored elsewhere and checked with `python -m governance.audit verify FILE --expect-head HASH`. Someone who can write both the log and the stored head can still recompute everything.
- ABI fuzzing uses hypothesis (random state bytes), not coverage-guided libFuzzer. No TSan: the C++ core has no threads or shared state of its own. Not tested on other compilers or platforms.
- The isolation scripts are in `infra/launchers/` (install with `infra/install.sh`); they need bubblewrap and are only verified by the manual tests T1, T3, T3b, T4 and T5 in `infra/isolation_tests.sh`. The local model (Qwen 3.5 9B)
  was too slow and looped when used as an agent on an 8GB GPU.
- Thresholds in the circuit breaker are the author's defaults, not calibrated.

## Working with AI agents (Claude Code)

The repo ships its own guard rails for an AI coding agent. They are layered so that no single
layer has to be trusted:

| Layer | Where | Enforced by |
|---|---|---|
| Instructions | `CLAUDE.md` | the model (advisory only) |
| Permission rules | `.claude/settings.json` | Claude Code, before a tool runs |
| Hooks | `.claude/hooks/guard_paths.py`, `.claude/hooks/stop_check.sh` | scripts run by Claude Code |
| OS sandbox | `.claude/settings.json` `sandbox` | bubblewrap (Linux / WSL2) |

What the agent cannot do: edit tests, `check.sh`, build scripts, `infra/`, `.git/` or its
own settings; read the vault, SSH keys or cloud credentials; push; finish while `check.sh` is
red. Each layer was tested separately on 2026-11-30; the exact prompts and results are in
[runbook 01](docs/runbooks/01-claude-code-hardening.md).

## Threat model, status and plan

- [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md): assets, adversaries, controls, and whether each
  control is proven by a test, partial, open or accepted.
- [`docs/STATUS_AND_PLAN.md`](docs/STATUS_AND_PLAN.md): verified state, known defects, and the
  agreed order of work. This is the single source of truth for what is done.

## Runbooks

Step-by-step records with exact commands and observed output: [`docs/runbooks/`](docs/runbooks/README.md).

Starting over on a new machine: [`docs/REBUILD.md`](docs/REBUILD.md) goes from an empty Windows
machine to a verified setup, with `scripts/bootstrap.sh` automating the package, venv, launcher
and Claude Code steps. Secrets and vault contents are never in git; REBUILD.md lists where each
one comes back from.

## Case studies

Each one records a real problem found while building this repo, the evidence, the fix, and what is still unknown.

1. `docs/case-studies/01-orjson-nan-to-null.md`: orjson turns NaN into null in the audit log
2. `docs/case-studies/02-fuzzing-c-abi-state.md`: fuzzing the C ABI found two real bugs
3. `docs/case-studies/03-network-namespace-loopback.md`: network isolation and loopback
4. `docs/case-studies/04-audit-gate-scanner-bugs.md`: the scanner flagged itself and skipped files
5. `docs/case-studies/05-python312-sum-compensates.md`: a baseline test that passed for the wrong reason
6. `docs/case-studies/06-rounding-trap-0.07.md`: floating-point rounding in the VaR index
7. `docs/case-studies/07-local-model-agent-loop.md`: a local model that answers but cannot work as an agent
8. `docs/case-studies/08-zone-b-experiment-honesty.md`: what the Zone B experiment does and does not show
