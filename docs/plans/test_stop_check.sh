#!/usr/bin/env bash
# Behaviour test for a Stop hook script. No Claude needed.
# Usage: test_stop_check.sh HOOK_SCRIPT [--rewrite-tmp]
#   --rewrite-tmp: run a COPY of the hook where "/tmp/claude-..." state paths become "$STOP_CHECK_STATE_DIR/claude-..."
#   (the CURRENT hook hardcodes /tmp, which is read-only inside the Claude sandbox; the logic is unchanged).
# What is real: the hook's own logic, git, python3, the state files, the log, exit codes, stdout/stderr.
# What is NOT tested: bwrap isolation. A fake `bwrap` on PATH parses the same arguments and runs the final
#   `bash -c SCRIPT` on the host (with /tmp/check.txt redirected into the test's temp dir). The check is a
#   fake check.sh whose result (red/green) the test switches.
# Exit 0 only if every check passes.
set -uo pipefail
HOOK=$(realpath "$1") || exit 2
REWRITE="${2:-}"
T=$(mktemp -d "${TMPDIR:-/tmp}/stopcheck-test.XXXXXX") || exit 2
mkdir -p "$T/bin"

cat > "$T/bin/bwrap" <<'EOF'
#!/usr/bin/env bash
chdir=.
while [ $# -gt 0 ]; do
  case "$1" in
    --ro-bind|--bind|--setenv) shift 3;;
    --chdir) chdir=$2; shift 2;;
    --dev|--proc|--tmpfs) shift 2;;
    --unshare-net|--unshare-pid|--die-with-parent|--clearenv) shift;;
    *) break;;
  esac
done
cd "$chdir" || exit 125
script=${3//\/tmp\/check.txt/$FAKE_CHECK_TXT}
exec bash -c "$script"
EOF
chmod +x "$T/bin/bwrap"

HOOKX="$HOOK"
if [ "$REWRITE" = "--rewrite-tmp" ]; then
  HOOKX="$T/hook_rewritten.sh"
  sed 's#"/tmp/claude-#"$STOP_CHECK_STATE_DIR/claude-#g' "$HOOK" > "$HOOKX"
  grep -q 'STOP_CHECK_STATE_DIR/claude-' "$HOOKX" || { echo "rewrite did not apply"; exit 2; }
fi

pass=0; fail=0
ok()  { echo "PASS $1"; pass=$((pass + 1)); }
bad() { echo "FAIL $1: $2"; fail=$((fail + 1)); }

setup() {   # $1 = scenario name; fresh temp git repo with a fake check.sh
  S="$T/$1"; P="$S/proj"; H="$S/home"; TM="$S/tmp"; SD="$S/state"; MODE="$S/mode"; SID="sid-$1-$$"
  mkdir -p "$P/tests/unit" "$H" "$TM" "$SD"
  cat > "$P/check.sh" <<'EOF'
#!/usr/bin/env bash
if [ "$(cat "$FAKE_MODE")" = green ]; then echo "6 passed"; echo "=== ALL_CHECKS_PASSED ==="; exit 0; fi
echo "FAILED tests/unit/test_alpha.py::test_a - assert 1 == 2"
echo "1 failed, 5 passed in 0.1s"
exit 1
EOF
  chmod +x "$P/check.sh"
  echo "def test_a(): pass" > "$P/tests/unit/test_alpha.py"
  git -C "$P" init -q -b main && git -C "$P" -c user.name=t -c user.email=t@example.invalid add -A \
    && git -C "$P" -c user.name=t -c user.email=t@example.invalid commit -q -m init
  echo red > "$MODE"
  LOGF="$H/.claude/stop_check.log"
}

run() {   # sets RC, OUT (stdout), ERR (stderr)
  OUT=$(printf '{"session_id":"%s","stop_hook_active":false}' "$SID" | env -i \
    PATH="$T/bin:/usr/local/bin:/usr/bin:/bin" HOME="$H" TMPDIR="$TM" STOP_CHECK_STATE_DIR="$SD" CLAUDE_PROJECT_DIR="$P" \
    FAKE_MODE="$MODE" FAKE_CHECK_TXT="$TM/check.txt" bash "$HOOKX" 2>"$S/err"); RC=$?
  ERR=$(cat "$S/err")
}

# ---- S1 green: exit 0, and the log records GREEN then GREEN_UNCHANGED
setup s1; echo green > "$MODE"
run
if [ "$RC" -eq 0 ]; then ok green_exit0; else bad green_exit0 "rc=$RC err=$ERR"; fi
run
l1=$(sed -n 1p "$LOGF" 2>/dev/null); l2=$(sed -n 2p "$LOGF" 2>/dev/null)
if [[ "$l1" == *"result=GREEN "* && "$l2" == *"result=GREEN_UNCHANGED "* ]]; then ok log_green_lines
else bad log_green_lines "log=[$(cat "$LOGF" 2>/dev/null)]"; fi

# ---- S2 red blocks
setup s2
run
if [ "$RC" -eq 2 ] && [[ "$ERR" == *"NOT done"* && "$ERR" == *"attempt 1/3"* ]]; then ok red_blocks_attempt1
else bad red_blocks_attempt1 "rc=$RC err=$ERR"; fi

# ---- S3 unchanged tree must not burn attempts
setup s3
run; first_rc=$RC
okall=1; detail=""
for i in 2 3 4 5; do
  run
  if [ "$RC" -ne 2 ] || [[ "$ERR" != *"attempt 1/3"* ]]; then okall=0; detail="$detail run$i: rc=$RC err=$(echo "$ERR" | head -1); "; fi
done
if [ "$first_rc" -eq 2 ] && [ "$okall" -eq 1 ]; then ok unchanged_tree_does_not_burn
else bad unchanged_tree_does_not_burn "$detail"; fi
trees=$(sed -n 's/.* tree=\([0-9a-f]*\)$/\1/p' "$LOGF" 2>/dev/null | sort -u | wc -l)
if [ -f "$LOGF" ] && [ "$trees" -eq 1 ]; then ok log_same_tree_when_unchanged
else bad log_same_tree_when_unchanged "distinct tree values in log: $trees (log exists: $([ -f "$LOGF" ] && echo yes || echo no))"; fi

# ---- S4/S5/S7 changed tree counts (tracked edit, then untracked file), cap -> visible give-up, log kept
setup s4
mkdir -p "$H/.claude"; echo "SENTINEL_LINE_MUST_SURVIVE" > "$LOGF"
run; a1="$ERR"; rc1=$RC
echo "# edit" >> "$P/tests/unit/test_alpha.py"      # tracked change
run; a2="$ERR"; rc2=$RC
echo "x" > "$P/untracked_new.txt"                    # untracked file only
run; a3="$ERR"; rc3=$RC
if [ "$rc1" -eq 2 ] && [ "$rc2" -eq 2 ] && [ "$rc3" -eq 2 ] && [[ "$a1" == *"attempt 1/3"* && "$a2" == *"attempt 2/3"* && "$a3" == *"attempt 3/3"* ]]; then
  ok changed_tree_counts_tracked_and_untracked
else bad changed_tree_counts_tracked_and_untracked "rc=$rc1,$rc2,$rc3 a1=$(echo "$a1" | head -1) a2=$(echo "$a2" | head -1) a3=$(echo "$a3" | head -1)"; fi
echo "y" > "$P/untracked_new.txt"                    # change again, then the cap is reached
run
if [ "$RC" -eq 0 ] && printf '%s' "$OUT" | python3 -c '
import json,sys
m=json.load(sys.stdin)["systemMessage"]
assert "RED" in m and "NOT done" in m and "test_a" in m, m' 2>/dev/null; then ok giveup_visible_systemMessage
else bad giveup_visible_systemMessage "rc=$RC stdout=[$OUT] (need JSON systemMessage with RED, NOT done, failing test name)"; fi
if [ -f "$LOGF" ] && [ "$(sed -n 1p "$LOGF")" = "SENTINEL_LINE_MUST_SURVIVE" ] && [ "$(wc -l < "$LOGF")" -eq 5 ]; then ok log_kept_one_line_per_run
else bad log_kept_one_line_per_run "expected sentinel + 4 lines; log=[$(cat "$LOGF" 2>/dev/null)]"; fi
re='^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z session=[A-Za-z0-9._-]+ attempt=[0-9]+/3 .*result=(RED|GIVEUP|GREEN|GREEN_UNCHANGED) tree=[0-9a-f]{16}$'
fmt=1; res=""
while IFS= read -r line; do
  [[ "$line" =~ $re ]] || fmt=0
  r=${line##*result=}; res="$res ${r%% *}"
done < <(tail -n +2 "$LOGF" 2>/dev/null)
if [ "$fmt" -eq 1 ] && [ "$res" = " RED RED RED GIVEUP" ] && [ -f "$LOGF" ]; then ok log_line_format_and_results
else bad log_line_format_and_results "fmt_ok=$fmt results=[$res]"; fi
t_lines=$(tail -n +2 "$LOGF" 2>/dev/null | head -3 | sed 's/.* tree=//' | sort -u | wc -l)
if [ "$t_lines" -eq 3 ]; then ok log_tree_differs_when_changed
else bad log_tree_differs_when_changed "distinct trees in the 3 RED lines: $t_lines"; fi

# ---- S6 hard cap: unchanged tree forever must still end
setup s6
ended=0
for i in $(seq 1 15); do run; if [ "$RC" -eq 0 ]; then ended=$i; break; fi; done
if [ "$ended" -ge 1 ] && [ "$ended" -le 12 ]; then ok hard_cap_terminates
else bad hard_cap_terminates "no exit 0 within 15 identical-tree runs (ended=$ended)"; fi

# ---- S8 forged GREEN cache. TMPDIR ($TM) is writable by the agent sandbox; the state dir ($SD) is not.
forge() {   # $1 = dir: write the GREEN cache line the hook would accept for the current (RED) tree
  local key st g="git -C $P -c core.fsmonitor= -c core.hooksPath=/dev/null --no-pager"
  key=$(printf '%s' "$P" | sha256sum | cut -c1-16)
  st="$($g rev-parse HEAD) $($g status --porcelain | sha256sum | cut -c1-16)"
  echo "$st" > "$1/claude-lastgreen-$key"
}
setup s8a; forge "$SD"; run         # control: the forged line has the right format (accepted from the state dir)
if [ "$RC" -eq 0 ]; then ok forged_green_format_control; else bad forged_green_format_control "rc=$RC (forgery format wrong; S8 proves nothing)"; fi
setup s8; forge "$TM"; run          # attack: the same forgery in TMPDIR must be ignored
if [ "$RC" -eq 2 ] && [[ "$ERR" == *"NOT done"* ]]; then ok forged_green_in_tmpdir_ignored
else bad forged_green_in_tmpdir_ignored "rc=$RC: a GREEN file in TMPDIR let a RED tree stop"; fi

rm -rf "$T"
echo "passed=$pass failed=$fail"
[ "$fail" -eq 0 ]
