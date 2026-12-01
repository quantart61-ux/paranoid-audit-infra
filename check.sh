#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

find tests/fixtures -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
echo "[1/5] Python syntax"
.venv/bin/python -m compileall -q governance tests

echo "[2/5] Release build"
./build.sh

echo "[3/5] Tests (release)"
.venv/bin/pytest -q tests

echo "[4/5] Tests (ASan+UBSan)"
./san.sh | tail -3

echo "[4b] Zero-allocation hot loop"
./alloc.sh

echo "[4c] audit-gate on this repo"
.venv/bin/python -m harness.audit_gate .

echo "[4d] Fail->Pass benchmarks"
./benchmarks/run_benchmarks.sh

echo "[4e] launcher syntax"
for f in infra/launchers/*; do
  if head -1 "$f" | grep -q python; then python3 -I -c 'import ast, sys; ast.parse(open(sys.argv[1]).read())' "$f"
  else bash -n "$f"; fi
done
bash -n infra/install.sh

echo "[5/5] Spec files present"
for f in AGENTS.md docs/MASTER_ARCHITECTURE_SPEC.md docs/ABI_CONTRACT.md \
         docs/NUMERICAL_POLICY.md docs/GOVERNANCE_POLICY.md; do
  [ -f "$f" ] || { echo "MISSING: $f"; exit 1; }
done

echo "=== ALL_CHECKS_PASSED ==="
