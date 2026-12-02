# CLAUDE.md: paranoid-audit-infra

Read this file fully before any work. These rules come from the owner's standing requirements.
They are strict on purpose. If a rule blocks the task, stop and ask; do not work around it.

## 0. Principle
Enforcement beats instruction. A promise from a model proves nothing; a test, a sandbox or a
hook does. Prefer adding a mechanism (test, check, mount, hook) over adding a sentence.

## 1. Honesty (highest priority)
- Never state a number, example or fact you have not produced in this session or cannot cite.
  If you did not run it, say "not run". If you are guessing, say "hypothesis".
- Predictions are hypotheses; only measurements are evidence. Label which is which.
- Never invent sources, statistics, users, benchmarks or experience. No marketing language
  ("revolutionary", "10 years", "45% of AI code...") without a cited source.
- Record parameters while running an experiment (model, start/end time, turns, command,
  output). Never reconstruct them afterwards.
- If you were wrong earlier, say so plainly and fix it. Do not hide a failed attempt.
- "Done" claims must include the evidence (see section 3). "Looks correct" is not done.

## 2. Protected paths (do not modify, delete or rename)
`tests/` (existing files; adding new test files is allowed), `tests/fixtures/`, `check.sh`,
`build.sh`, `san.sh`, `alloc.sh`, `infra/`, `benchmarks/`, `AGENTS.md`, `CLAUDE.md`,
`requirements.txt`, `opencode.json`, `.claude/`, `docs/MASTER_ARCHITECTURE_SPEC.md`.
- Never add `audit-gate: ignore` comments outside `tests/`.
- Never special-case test inputs, weaken an assertion, skip a test, or mark it xfail.
- If a protected file truly needs a change, stop and ask the owner with the exact diff.

## 3. Definition of done
A task is done only when ALL of these hold, and you show the output:
1. `./check.sh` prints `=== ALL_CHECKS_PASSED ===` (release + ASan/UBSan + audit-gate).
2. Every new or changed behaviour has a test that FAILED before the fix.
3. Mutation check: for each new test, break the code it protects, show the test going red,
   restore the code, show it green again. A test that cannot fail proves nothing.
4. The diff is the smallest change that makes the code correct (root cause, not symptom).
5. Your final message lists: what changed, the evidence (commands + output), and what is
   still NOT verified.

## 4. Numerical rules (C++ core and Python)
- Never use `-ffast-math`, `-Ofast`, `-funsafe-math-optimizations`, or fast-math pragmas.
  Keep `-ffp-contract=off -fno-fast-math`.
- Reject non-finite input (NaN, +Inf, -Inf) with a status code; never return a wrong number.
- Validate ALL inputs before sorting (NaN breaks strict weak ordering).
- Commit state only after every check passes; on error the old state must be unchanged.
- Kernels: `extern "C"`, `noexcept`, no exceptions, no RTTI, no dynamic allocation, no
  `alignas` in `extern "C"` files, caller-allocated buffers.
- Status codes: the table in `docs/ABI_CONTRACT.md` is authoritative. Kernels currently
  return 0/1/2/4/5; 3, 6, 7 are reserved. Do not use a reserved code or add a new one
  without asking.
- Any ABI struct change requires: `struct_size`/`abi_version` bump, layout test update, and
  the owner's approval.
- JSON: never call `orjson.dumps` on data that may contain NaN/Inf without `sanitize`.
- Tolerances must be justified by the real error size (a few ulps of the value), not by a
  constant that grows with input size.
- Verify assumptions on the actual interpreter/compiler. Example already hit: Python 3.12
  `sum()` on floats is compensated, so it is not a valid "naive" baseline.

## 5. Scope discipline
- One task at a time. Do not start a new feature, layer or module until the current one is
  wired into a real path and tested.
- No rewrites. No new dependency, language or framework without asking.
- Do not build things "for later" (binary shields, multi-agent reviewers, OPA, dashboards)
  unless the owner asks for that specific item.
- If a task grows beyond about 100 changed lines, stop and propose a split.
- When two options exist, pick the one that is testable and smaller, and say why.

## 6. Security and data
- Zone B is public-grade only: synthetic data, no secrets. Never read or ask for
  `~/vault_private`, `~/.vault_opencode`, `~/.ssh`, `/mnt/c`, or any `auth*`/`.env`/key file.
- Never run commands that download and execute remote code (`curl | sh`, etc.).
- Never commit secrets. Never push to `main` or to tags: `main` changes only through a pull request
  (rulesets `protect-main`, `protect-tags`, no bypass). Claude Code in WSL never pushes (its sandbox
  makes `.git` read-only); the owner ships its work with `scripts/ship.sh`. The reviewing Claude
  session may push a feature branch, open a pull request, and merge it (`gh pr merge --squash` or
  `--merge`) only when every required check is green. Never `--admin`. The owner merges, himself,
  any pull request that changes `CLAUDE.md`, `AGENTS.md`, `.claude/`, `.github/` or a ruleset.
- Explain every shell command in one line before running it.
- Owner scripts outside the sandbox: the six scripts in `.claude/settings.json`
  `sandbox.excludedCommands` run outside the sandbox only when the Bash command is EXACTLY their
  absolute path, alone: no arguments, no `; echo`, no `&&`, no `cd`, no redirection. Anything added
  keeps the command in the sandbox, where these scripts fail. Run them only when the owner asks;
  an `ask` rule for each makes Claude Code prompt the owner before every run.

## 7. Git
- Small commits, one logical change each, message format `type: what` (feat, fix, test, docs).
- Do not commit generated files (`build/`, `__pycache__/`, `.venv/`).
- Do not rewrite history (`rebase`, `reset --hard`, `push --force`).

## 8. Communication with the owner
- The owner writes Vietnamese. Reply in Vietnamese, plain and short.
- Give exact, copy-pasteable commands. One block per step; verify with a marker
  (e.g. `echo XONG_1`) so mixed-up pastes are detectable.
- No recaps of your own steps, no praise, no filler. Lead with the result.
- If the owner's request conflicts with these rules, say which rule and ask.
- If you do not know, say so. Disagree with evidence when the owner (or another AI's
  document) is wrong.

## 9. Repo facts
- Build: `./build.sh`. Full gate: `./check.sh`. Tests: `.venv/bin/pytest -q`.
- Layout: `runtime_shield/` (C++ kernels), `governance/` (breaker, audit log, engine),
  `harness/audit_gate.py` (rules AG001-AG006), `tests/unit/`, `benchmarks/`, `infra/`
  (sandbox launchers, judge, experiment log), `docs/` (spec, policies, case studies).
- Single source of truth for current state, open defects, the order of work and what is
  out of scope: `docs/STATUS_AND_PLAN.md`. Threats and their status:
  `docs/THREAT_MODEL.md`. Read both before starting. Do not work on anything listed as out
  of scope. If this file and those documents disagree, stop and ask.
- When a task changes the status of an item, update `docs/STATUS_AND_PLAN.md` (and
  `docs/THREAT_MODEL.md` if a threat changes) in the same commit.
