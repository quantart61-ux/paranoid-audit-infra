#!/usr/bin/env bash
# Stop hook: Claude may only finish when check.sh is green and no existing test was changed
# or deleted (compared with origin/main). check.sh and git run inside bwrap: no network,
# home hidden except the project, .git and .venv read-only, cleared environment, because this
# hook runs OUTSIDE Claude Code's sandbox and must not execute agent-written code on the host.
# Exit 2 = keep Claude working (stderr is the reason). After 3 failed attempts it lets Claude
# stop and says the task is NOT done.
set -uo pipefail
INPUT=$(cat)
PROJ="${CLAUDE_PROJECT_DIR:?CLAUDE_PROJECT_DIR not set}"
SID=$(printf '%s' "$INPUT" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("session_id","x"))' 2>/dev/null || echo x)
KEY=$(printf '%s' "$PROJ" | sha256sum | cut -c1-16)
CNT="/tmp/claude-stopcheck-$SID"
GREEN="/tmp/claude-lastgreen-$KEY"

G="git -C $PROJ -c core.fsmonitor= -c core.hooksPath=/dev/null --no-pager"
STATE="$($G rev-parse HEAD 2>/dev/null) $($G status --porcelain 2>/dev/null | sha256sum | cut -c1-16)"
if [ -f "$GREEN" ] && [ "$(cat "$GREEN")" = "$STATE" ]; then exit 0; fi   # nothing changed since last green

n=$(cat "$CNT" 2>/dev/null || echo 0)
if [ "$n" -ge 3 ]; then
  echo "stop_check: still RED after 3 attempts. Stopping. The task is NOT done; report what failed." >&2
  rm -f "$CNT"; exit 0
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
    [ $rc -ne 0 ] && tail -20 /tmp/check.txt
    exit $rc' 2>&1); rc=$?

if [ "$rc" -eq 0 ] && printf '%s' "$out" | grep -q "ALL_CHECKS_PASSED"; then
  rm -f "$CNT"; echo "$STATE" > "$GREEN"; exit 0
fi
echo $((n + 1)) > "$CNT"
{ echo "stop_check: NOT done (attempt $((n + 1))/3). Fix the root cause. Do not edit tests, check.sh or protected files."
  printf '%s\n' "$out" | tail -30; } >&2
exit 2
