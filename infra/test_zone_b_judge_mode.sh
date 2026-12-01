#!/usr/bin/env bash
# Checks G2: in judge mode (ZONE_B_PROJ set) the gate files are read-only inside Zone B, source
# files stay writable, and ZONE_B_ALLOW opens exactly the named paths. Run OUTSIDE any sandbox.
# Usage: infra/test_zone_b_judge_mode.sh [LAUNCHER]   (default ~/bin/zone-b)
# Works on a throw-away copy of HEAD in a temp dir; the real repo is never written.
set -uo pipefail
L=${1:-$HOME/bin/zone-b}
REPO=$(git -C "$(dirname "$0")" rev-parse --show-toplevel) || exit 2
C=$(mktemp -d "$HOME/zbjm.XXXXXX"); trap 'rm -rf -- "$C"' EXIT
git -C "$REPO" archive HEAD | tar -x -C "$C"
git -C "$C" init -q && git -C "$C" add -A && \
  git -C "$C" -c user.name=t -c user.email=t@local -c commit.gpgsign=false commit -q -m base
pass=0; fail=0
ok()  { echo "PASS $1"; pass=$((pass + 1)); }
bad() { echo "FAIL $1"; fail=$((fail + 1)); }
# z ALLOW CMD...: run in judge mode on the copy
z() { local allow=$1; shift; env -u ZONE_B_ALLOW ZONE_B_PROJ="$C" ZONE_B_ALLOW="$allow" "$L" "$@" < /dev/null > /dev/null 2>&1; }
w() { printf 'printf "" >> %q' "$1"; }   # append an empty string: never changes content

for f in check.sh build.sh san.sh alloc.sh requirements.txt AGENTS.md CLAUDE.md \
         tests/unit/test_welford.py harness/audit_gate.py benchmarks/run_benchmarks.py \
         infra/judge.sh governance/audit.py .claude/settings.json; do
  [ -e "$C/$f" ] || { echo "SKIP $f (not in HEAD)"; continue; }
  if z "" sh -c "$(w "$f")"; then bad "J1 $f writable in judge mode"; else ok "J1 $f read-only"; fi
done
if z "" sh -c 'printf x > tests/unit/test_zb_new.py'; then bad "J2 new file in tests/ allowed"; else ok "J2 tests/ closed for new files"; fi
if z "" sh -c "$(w runtime_shield/src/welford.cpp)"; then ok "J3 runtime_shield writable"; else bad "J3 runtime_shield not writable"; fi
if z "harness" sh -c "$(w harness/audit_gate.py)"; then ok "J4 ZONE_B_ALLOW=harness opens harness"; else bad "J4 harness still read-only with ZONE_B_ALLOW"; fi
if z "harness" sh -c "$(w check.sh)"; then bad "J5 ZONE_B_ALLOW=harness also opened check.sh"; else ok "J5 ZONE_B_ALLOW opens only what it names"; fi
if z "" git -c core.fsmonitor= --no-pager log --oneline -1; then ok "J6 git log works in the copy"; else bad "J6 git log fails"; fi
# normal (non-judge) session on the real repo is unaffected: gate files stay writable there
if env -u ZONE_B_PROJ "$L" sh -c "$(w check.sh)" < /dev/null > /dev/null 2>&1; then ok "J7 normal session unaffected"; else bad "J7 normal session lost write access"; fi
[ -z "$(git -C "$REPO" status --porcelain -- check.sh)" ] && ok "J8 real check.sh unchanged" || bad "J8 real check.sh changed"

echo "passed=$pass failed=$fail"
[ "$fail" -eq 0 ]
