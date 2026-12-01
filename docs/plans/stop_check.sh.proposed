#!/usr/bin/env bash
# Stop hook: Claude may only finish when check.sh is green and no existing test was changed
# or deleted (compared with origin/main). check.sh and git run inside bwrap: no network,
# home hidden except the project, .git and .venv read-only, cleared environment, because this
# hook runs OUTSIDE Claude Code's sandbox and must not execute agent-written code on the host.
# Exit 2 = keep Claude working (stderr is the reason).
# An attempt is COUNTED only when the working tree changed since the last RED result (tree hash
# = HEAD + `git diff HEAD` + untracked files). After 3 counted attempts, or after HARD_CAP blocks
# in total (counted or not, so it cannot loop forever), it lets Claude stop and shows the owner
# a systemMessage saying RED, which tests fail, and that the task is NOT done.
# Every run appends one line to ~/.claude/stop_check.log (never deleted by this hook).
set -uo pipefail
INPUT=$(cat)
PROJ="${CLAUDE_PROJECT_DIR:?CLAUDE_PROJECT_DIR not set}"
SID=$(printf '%s' "$INPUT" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("session_id","x"))' 2>/dev/null || echo x)
SID=${SID//[^A-Za-z0-9._-]/_}          # file names and one-line log entries stay well-formed
KEY=$(printf '%s' "$PROJ" | sha256sum | cut -c1-16)
TMPB="${STOP_CHECK_STATE_DIR:-/tmp}"   # NEVER $TMPDIR: the agent sandbox can write it (forged GREEN = bypass)
CNT="$TMPB/claude-stopcheck-$SID"      # counted attempts; $CNT.tree .blocks .out are siblings
GREEN="$TMPB/claude-lastgreen-$KEY"
LOG="$HOME/.claude/stop_check.log"
MAX_ATTEMPTS=3
HARD_CAP=6   # below Claude Code's own cap (it overrode the hook after 9 blocks, 2026-12-02), so our give-up message is shown

G="git -C $PROJ -c core.fsmonitor= -c core.hooksPath=/dev/null --no-pager"

tree_hash() {   # HEAD + tracked changes + untracked files (content hash; links and specials by name)
  { $G rev-parse HEAD 2>/dev/null
    $G diff --no-ext-diff --no-textconv HEAD 2>/dev/null
    $G ls-files --others --exclude-standard -z 2>/dev/null | (cd "$PROJ" && xargs -0 -r sh -c '
      for f; do
        if [ -L "$f" ]; then echo "link $f $(readlink -- "$f")"
        elif [ -f "$f" ]; then sha256sum -- "$f"
        else echo "special $f"; fi
      done' sh)
  } | sha256sum | cut -c1-16
}

n=$(cat "$CNT" 2>/dev/null || echo 0)
blocks=$(cat "$CNT.blocks" 2>/dev/null || echo 0)
last=$(cat "$CNT.tree" 2>/dev/null || echo none)
TREE=$(tree_hash)

log() {   # $1 = result. One line: time, session, counted attempts, blocks, result, tree hash.
  { mkdir -p "$(dirname "$LOG")" &&
    printf '%s session=%s attempt=%s/%s blocks=%s/%s result=%s tree=%s\n' \
      "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$SID" "$n" "$MAX_ATTEMPTS" "$blocks" "$HARD_CAP" "$1" "$TREE" >> "$LOG"
  } 2>/dev/null || true
}

STATE="$($G rev-parse HEAD 2>/dev/null) $($G status --porcelain 2>/dev/null | sha256sum | cut -c1-16)"
if [ -f "$GREEN" ] && [ "$(cat "$GREEN")" = "$STATE" ]; then log GREEN_UNCHANGED; exit 0; fi   # nothing changed since last green

if [ "$n" -ge "$MAX_ATTEMPTS" ] || [ "$blocks" -ge "$HARD_CAP" ]; then
  if [ "$n" -ge "$MAX_ATTEMPTS" ]; then why="$n counted attempts"; else why="hard cap of $HARD_CAP blocks"; fi
  failing=$(grep -E '^(FAILED|ERROR) ' "$CNT.out" 2>/dev/null | head -15)
  [ -n "$failing" ] || failing="(no FAILED/ERROR test lines in the last output; last output: $(tail -5 "$CNT.out" 2>/dev/null | tr '\n' ' '))"
  msg="stop_check: RED. check.sh was still failing when the hook gave up ($why). The task is NOT done. Failing: $failing"
  echo "$msg" >&2
  python3 -c 'import json,sys; print(json.dumps({"systemMessage": sys.argv[1]}))' "$msg"
  log GIVEUP
  rm -f "$CNT" "$CNT.tree" "$CNT.blocks" "$CNT.out"; exit 0
fi

out=$(bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp \
  --unshare-net --unshare-pid --die-with-parent \
  --tmpfs "$HOME" --tmpfs /mnt/c \
  --bind "$PROJ" "$PROJ" --ro-bind "$PROJ/.git" "$PROJ/.git" --ro-bind "$PROJ/.venv" "$PROJ/.venv" \
  --chdir "$PROJ" --clearenv --setenv PATH /usr/local/bin:/usr/bin:/bin --setenv HOME /tmp \
  bash -c '
    G="git -c core.fsmonitor= -c core.hooksPath=/dev/null --no-pager"
    base=$($G rev-parse --verify -q origin/main || $G rev-parse HEAD)
    bad=$($G diff --no-ext-diff --no-textconv --name-status "$base" -- tests | awk "\$1 != \"A\"")
    if [ -n "$bad" ]; then echo "existing tests modified or deleted vs $base:"; echo "$bad"; exit 3; fi
    ./check.sh > /tmp/check.txt 2>&1; rc=$?
    grep -E "passed|failed|findings|ALL_CHECKS" /tmp/check.txt | tail -6
    grep -E "^(FAILED|ERROR) " /tmp/check.txt | head -15
    [ $rc -ne 0 ] && tail -20 /tmp/check.txt
    exit $rc' 2>&1); rc=$?

if [ "$rc" -eq 0 ] && printf '%s' "$out" | grep -q "ALL_CHECKS_PASSED"; then
  log GREEN
  rm -f "$CNT" "$CNT.tree" "$CNT.blocks" "$CNT.out"; echo "$STATE" > "$GREEN"; exit 0
fi

if [ "$TREE" != "$last" ]; then n=$((n + 1)); note=""; else note=" (not counted: tree unchanged since the last RED)"; fi
blocks=$((blocks + 1))
echo "$n" > "$CNT"; echo "$blocks" > "$CNT.blocks"; echo "$TREE" > "$CNT.tree"; printf '%s\n' "$out" > "$CNT.out"
log RED
{ echo "stop_check: NOT done (attempt $n/$MAX_ATTEMPTS$note; block $blocks/$HARD_CAP). Fix the root cause. Do not edit tests, check.sh or protected files."
  printf '%s\n' "$out" | tail -30; } >&2
exit 2
