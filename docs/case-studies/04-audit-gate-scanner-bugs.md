# Case study 4: the static scanner that flagged itself and skipped its own tests

## Context
`harness/audit_gate.py` scans the repo for rules AG001-AG006 (fast-math flags, allocation, orjson without sanitize, sort without a finite check, alignas in extern "C", throw).

## What went wrong
1. The first version was pure regex. It matched forbidden words inside comments and strings, so it flagged the repo's own docs and rule definitions.
2. `iter_files` skipped any path containing the word `fixtures`. When the scanned directory itself sat under such a path, it scanned nothing and reported 0 findings.
3. A later test read `__pycache__` directories as source.

## Fix
- C++: `_cpp_code_lines` strips comments and string literals before matching.
- Python: `_orjson_info` uses `ast`, so only real calls count.
- Skipping uses `relative_to(root).parts`, so only parts below the scan root are excluded.
- Tests use `p.is_file()`; `check.sh` removes pycache first.
- Explicit escape hatch: `audit-gate: ignore AGxxx`.

## Lesson
A scanner that reports 0 findings is not proof of anything until you have shown it reports >0 on bad input. That is why `tests/fixtures/{bad,good,edge,ag006}` exist.

## Interview Q&A
- **Why not just grep?** Grep cannot tell code from comments. False positives train people to ignore the tool.
- **How do you know the gate is not silently skipping files?** Bad fixtures must produce the expected rule IDs; a skipped directory would fail those tests.
- **Known limit?** Regex on C++ is not a parser. It can miss obfuscated forms (see README "Known limits").
