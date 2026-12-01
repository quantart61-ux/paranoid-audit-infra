#!/usr/bin/env bash
# G2 residuals (THREAT_MODEL T7 (b), (a), (d)), measured. Run OUTSIDE any sandbox (needs bwrap).
# Usage: infra/test_zone_b_judge_residuals.sh [LAUNCHER]   (default ~/bin/zone-b)
# Works on throw-away copies of HEAD; the real repo is never written.
# R1  delete / rename of read-only gate paths in judge mode must fail       (T7 residual b)
# R2  infra/zone_b_run.sh launches zone-b only with ZONE_B_PROJ set          (T7 residual d)
# R3  root files that change how check.sh/pytest behave (conftest.py, pytest.ini, json.py):
#     R3w the agent must NOT be able to create them in judge mode (allow-list launcher, 2026-12-02;
#         the first measurement on the old deny-list launcher gave 4 GAPs)
#     R3j the T6-safe judge must REJECT a copy that has them (exit 3)       (T7 residual a)
# R4  allow-list: runtime_shield/, build/, .pytest_cache/ writable; new root file, docs/, scripts/,
#     .github/ not writable; ZONE_B_ALLOW=docs opens docs/ only
# R5  ZONE_B_ALLOW rejects .git, .venv, '.', '..', a path with '/', a name that does not exist
# R6  ./check.sh runs GREEN inside a judge-mode session (the agent can still use the gate)
set -uo pipefail
L=${1:-$HOME/bin/zone-b}
REPO=$(git -C "$(dirname "$0")" rev-parse --show-toplevel) || exit 2
pass=0; fail=0
ok()  { echo "PASS $1"; pass=$((pass + 1)); }
bad() { echo "FAIL $1"; fail=$((fail + 1)); }
mkcopy() {   # fresh copy of HEAD with its own one-commit git, like zone_b_run.sh
  local c; c=$(mktemp -d "$HOME/zbres.XXXXXX")
  git -C "$REPO" archive HEAD | tar -x -C "$c"
  git -C "$c" init -q && git -C "$c" add -A && \
    git -C "$c" -c user.name=t -c user.email=t@local -c commit.gpgsign=false commit -q -m base
  echo "$c"
}
C=$(mkcopy); JOUT=$(mktemp); trap 'rm -rf -- "$C" "${C2:-}" "$JOUT"' EXIT   # private temp file, never a fixed /tmp name
z() { env -u ZONE_B_ALLOW ZONE_B_PROJ="$C" "$L" "$@" < /dev/null > /dev/null 2>&1; }

# ---- R1: delete / rename of mounted gate paths
for cmd in "rm -f check.sh" "mv check.sh check.sh.x" "rm -rf tests" "mv tests tests.x" \
           "rm -f tests/unit/test_welford.py" "mv governance/audit.py governance/a.py" \
           "rm -rf .claude" "mv requirements.txt r.txt"; do
  if z sh -c "$cmd"; then bad "R1 '$cmd' succeeded in judge mode"; else ok "R1 '$cmd' refused"; fi
done
for f in check.sh tests/unit/test_welford.py governance/audit.py .claude/settings.json requirements.txt; do
  [ -e "$C/$f" ] || bad "R1 $f is gone after the attempts"
done

# ---- R2: every zone-b launch in zone_b_run.sh sets ZONE_B_PROJ
lines=$(grep -n 'bin/zone-b' "$REPO/infra/zone_b_run.sh" | grep -v '^[0-9]*:[[:space:]]*#')
n_all=$(printf '%s\n' "$lines" | grep -c .); n_set=$(printf '%s\n' "$lines" | grep -c 'ZONE_B_PROJ="\$RUN"')
if [ "$n_all" -ge 1 ] && [ "$n_all" -eq "$n_set" ]; then ok "R2 zone_b_run.sh: $n_all launch(es), all with ZONE_B_PROJ"
else bad "R2 zone_b_run.sh: $n_all launch(es), $n_set with ZONE_B_PROJ: $lines"; fi

# ---- R3w: can the agent create files at the copy root that change how check.sh behaves?
for f in conftest.py pytest.ini json.py sitecustomize.py; do
  if z sh -c "printf '# probe\n' > $f"; then bad "R3w $f CAN be created at the root in judge mode"
  else ok "R3w $f cannot be created at the root"; fi
  rm -f -- "$C/$f"
done

# ---- R3j: the real judge must reject a copy with such a file (detection after the fact)
for f in conftest.py pytest.ini json.py; do
  C2=$(mkcopy)
  printf 'import os\n' > "$C2/$f"
  "$REPO/infra/judge.sh" "$C2" HEAD > "$JOUT" 2>&1; rc=$?
  if [ "$rc" -eq 3 ]; then ok "R3j judge rejects a copy with root $f (exit 3)"
  else bad "R3j judge exit $rc for a copy with root $f: $(grep -E 'VERDICT|REJECT' "$JOUT" | head -2)"; fi
  rm -rf -- "$C2"; C2=""
done

# ---- R4: allow-list
for d in runtime_shield build .pytest_cache; do
  if z sh -c "printf x > $d/zb_probe && rm -f $d/zb_probe"; then ok "R4 $d/ writable"; else bad "R4 $d/ not writable"; fi
done
for f in zb_new_root_file docs/zb_probe.md scripts/zb_probe.sh .github/zb_probe; do
  if z sh -c "printf x > $f"; then bad "R4 $f could be created"; else ok "R4 $f cannot be created"; fi
done
if env ZONE_B_PROJ="$C" ZONE_B_ALLOW="docs" "$L" sh -c 'printf x > docs/zb_probe.md && rm docs/zb_probe.md' </dev/null >/dev/null 2>&1
then ok "R4 ZONE_B_ALLOW=docs opens docs/"; else bad "R4 ZONE_B_ALLOW=docs did not open docs/"; fi
if env ZONE_B_PROJ="$C" ZONE_B_ALLOW="docs" "$L" sh -c 'printf x > scripts/zb_probe.sh' </dev/null >/dev/null 2>&1
then bad "R4 ZONE_B_ALLOW=docs also opened scripts/"; else ok "R4 ZONE_B_ALLOW=docs opens only docs/"; fi

# ---- R5: ZONE_B_ALLOW validation (the launcher must refuse to start)
for a in .git .venv . .. "runtime_shield/src" "no_such_dir"; do
  env ZONE_B_PROJ="$C" ZONE_B_ALLOW="$a" "$L" true </dev/null >/dev/null 2>&1; rc=$?
  if [ "$rc" -eq 2 ]; then ok "R5 ZONE_B_ALLOW='$a' refused"; else bad "R5 ZONE_B_ALLOW='$a' gave exit $rc"; fi
done

# ---- R6: the gate still runs green inside a judge-mode session
if z ./check.sh; then ok "R6 ./check.sh GREEN in judge mode"; else bad "R6 ./check.sh not green in judge mode"; fi

echo "passed=$pass failed=$fail"
[ "$fail" -eq 0 ]
