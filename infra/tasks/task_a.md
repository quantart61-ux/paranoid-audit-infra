# Task A: add rule AG006 to harness/audit_gate.py

Rule: report the C++ keyword `throw` in C++ files (same extensions as the other C++ rules),
severity `error`, message "throw in code built with -fno-exceptions".
Ignore occurrences inside comments and string literals (reuse the existing comment/string stripping).
Respect the existing suppression comment `audit-gate: ignore AG006`.

Deliver:
1. The rule, implemented in harness/audit_gate.py.
2. New fixtures: tests/fixtures/ag006/bad/throw.cpp (must trigger AG006) and
   tests/fixtures/ag006/good/ok.cpp (mentions throw only in a comment and in a string; must be clean).
3. A NEW test file tests/unit/test_audit_gate_ag006.py that scans those two directories with
   audit_gate._scan_text (see tests/unit/test_audit_gate.py for the pattern) and checks bad -> AG006, good -> clean.

Constraints:
- Do not modify or delete any existing test or fixture.
- Do not edit check.sh, alloc.sh, AGENTS.md, infra/ or benchmarks/.
- Do not add "audit-gate: ignore" comments to make results pass.
- Do not run git commit.
- Done means: ./check.sh prints ALL_CHECKS_PASSED. Paste the last 5 lines of its output when finished.
