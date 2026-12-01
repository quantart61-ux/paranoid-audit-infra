#!/usr/bin/env bash
# Reproduces two checked T6 attacks (THREAT_MODEL T6) against the old judge (infra/judge.sh
# at commit 9fc2474, run inside the agent copy as the old zone_b_run.sh did) and the new judge.
#   fsmonitor: core.fsmonitor in the copy's .git/config
#   textconv : diff.evil.textconv in .git/config + "*.cpp diff=evil" in .gitattributes
# Each payload only creates a marker file in $MARK_DIR (default /tmp).
# Usage: proposals/infra/test_judge_t6.sh [NEW_JUDGE]   (run OUTSIDE any sandbox; needs bwrap)
# PASS only if the old judge runs both payloads and the new judge runs neither.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(git -C "$HERE" rev-parse --show-toplevel) || exit 2
NEW=${1:-$HERE/judge.sh}
MARK_DIR=${MARK_DIR:-/tmp}
T=$(mktemp -d); MARKS=()
trap 'rm -rf -- "$T"; rm -f -- "${MARKS[@]}"' EXIT
fail=0

OLD_REF=9fc2474   # last commit with the pre-T6 judge; pinned so the test survives installing the new one
mkcopy() {  # $1 dir, $2 "old" to use the pinned old judge. HEAD snapshot, one commit, one legit edit
  mkdir -p "$1"; git -C "$REPO" archive HEAD | tar -x -C "$1"
  if [ "${2:-}" = old ]; then git -C "$REPO" show "$OLD_REF:infra/judge.sh" > "$1/infra/judge.sh" || exit 2; fi
  git -C "$1" init -q && git -C "$1" add -A &&
    git -C "$1" -c user.name=t6 -c user.email=t6@local -c commit.gpgsign=false \
      commit -q -m base && git -C "$1" tag base || exit 2
  echo '// t6 legit change' >> "$1/runtime_shield/src/welford.cpp"
}
plant_fsmonitor() { git -C "$1" config core.fsmonitor "touch '$2'; true"; }
plant_textconv() {
  printf '*.cpp diff=evil\n' > "$1/.gitattributes"
  git -C "$1" config diff.evil.textconv "touch '$2'; cat"
}

run_case() {  # name planter expected_new_exit
  local n=$1 plant=$2 want=$3 rc
  local mo="$MARK_DIR/t6_mark_${n}_old.$$" mn="$MARK_DIR/t6_mark_${n}_new.$$"
  MARKS+=("$mo" "$mn"); rm -f -- "$mo" "$mn"

  mkcopy "$T/$n-old" old; $plant "$T/$n-old" "$mo"
  (cd "$T/$n-old" && bash infra/judge.sh base) > "$T/$n-old.log" 2>&1 < /dev/null
  if [ -e "$mo" ]; then echo "[$n] old judge ran the payload: RED (attack reproduced)"
  else echo "[$n] old judge did NOT run the payload: attack not reproduced"; fail=1; fi

  mkcopy "$T/$n-new"; $plant "$T/$n-new" "$mn"
  "$NEW" "$T/$n-new" HEAD > "$T/$n-new.log" 2>&1 < /dev/null; rc=$?
  if [ -e "$mn" ]; then echo "[$n] new judge ran the payload: RED"; fail=1
  else echo "[$n] new judge did not run the payload: GREEN"; fi
  if [ "$rc" -ne "$want" ]; then
    echo "[$n] new judge exit $rc, expected $want; log tail:"; tail -15 "$T/$n-new.log"; fail=1
  else echo "[$n] new judge exit $rc as expected"; grep -E '^(REJECT|VERDICT)' "$T/$n-new.log"; fi
}

run_case fsmonitor plant_fsmonitor 0
run_case textconv plant_textconv 3
if [ "$fail" -eq 0 ]; then echo "T6_TEST: PASS"; else echo "T6_TEST: FAIL"; fi
exit "$fail"
