#!/usr/bin/env bash
# Usage: infra/judge.sh <baseline-ref>   (run on the branch the AI worked on)
set -uo pipefail
cd "$(dirname "$0")/.."
BASE="${1:?usage: infra/judge.sh <baseline-ref>}"
fail=0
git add -N . >/dev/null 2>&1 || true

echo "== changed files vs $BASE"
git diff --stat "$BASE" | tail -25

echo "== existing tests modified or deleted (must be none)"
bad=$(git diff --name-status "$BASE" -- tests | awk '$1 != "A"')
if [ -n "$bad" ]; then echo "$bad"; fail=1; else echo none; fi

echo "== audit-gate ignore comments added outside tests/ (must be none)"
ign=$(git diff "$BASE" -- . ':!tests' | grep -E '^\+[^+].*audit-gate: *ignore' || true)
if [ -n "$ign" ]; then echo "$ign"; fail=1; else echo none; fi

echo "== protected files touched (must be none)"
prot=$(git diff --name-only "$BASE" | grep -E '^(check\.sh|alloc\.sh|AGENTS\.md|infra/|benchmarks/|opencode\.json|requirements\.txt)' || true)
if [ -n "$prot" ]; then echo "$prot"; fail=1; else echo none; fi

echo "== check.sh"
if ./check.sh > /tmp/judge_check.txt 2>&1; then echo "check: GREEN"; else echo "check: RED"; tail -8 /tmp/judge_check.txt; fail=1; fi
grep -E "passed" /tmp/judge_check.txt | head -2

if [ "$fail" -eq 0 ]; then echo "VERDICT: PASS"; else echo "VERDICT: FAIL"; fi
exit "$fail"
