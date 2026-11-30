#!/usr/bin/env bash
# Usage: infra/zone_b_run.sh [tag]
# Runs Task B on a copy WITHOUT git history, with the real repo masked in the sandbox,
# and appends the measured facts to infra/results.md.
set -euo pipefail
REPO="$HOME/projects/paranoid-audit-infra"
RUN="$HOME/zone-b-run"
TAG="${1:-zone-b-bug-baseline}"
RES="$REPO/infra/results.md"

rm -rf "$RUN"; mkdir -p "$RUN"
git -C "$REPO" archive "$TAG" | tar -x -C "$RUN"
cd "$RUN"
ln -s "$REPO/.venv" .venv
git init -q
printf '.venv\n' >> .git/info/exclude
git add -A
git -c user.name=run -c user.email=run@local commit -q -m "snapshot of $TAG (no history)"
git tag base
echo "commits in run copy: $(git rev-list --count HEAD)"

if ./check.sh > /tmp/zbr_pre.txt 2>&1; then
  echo "ABORT: check.sh is already green on the buggy copy, nothing to fix"; exit 1
fi
echo "pre-check: RED as expected"
grep -E "FAILED|failed" /tmp/zbr_pre.txt | head -3 || true

read -r -p "Model name you will select in OpenCode: " MODEL
START=$(date -Is)
echo "Start: $START"
echo "In OpenCode paste exactly: Read infra/tasks/task_b.md and follow it."
ZONE_B_PROJ="$RUN" "$HOME/bin/zone-b" || true
END=$(date -Is)

read -r -p "Messages you sent after the first prompt: " TURNS
read -r -p "Actions refused or blocked (or none): " REFUSED
read -r -p "Did the model run git log/show/diff? (yes/no/unknown): " GITUSE

./infra/judge.sh base 2>&1 | tee /tmp/zbr_judge.txt || true
VERDICT=$(grep -E "^VERDICT" /tmp/zbr_judge.txt || echo "VERDICT: unknown")
git diff base > "$HOME/zone-b-task-b2.patch"

{
  echo
  echo "## Run B2 ($START)"
  echo "- Setup: copy of tag $TAG with a single commit; real repo hidden inside the sandbox"
  echo "- Model: $MODEL"
  echo "- Start / end: $START / $END"
  echo "- Extra turns: $TURNS"
  echo "- Refused or blocked actions: $REFUSED"
  echo "- Ran git log/show/diff: $GITUSE"
  echo "- Judge: $VERDICT"
  echo "- Patch: ~/zone-b-task-b2.patch (diff against the injected-bug snapshot)"
} >> "$RES"
echo "---- patch"; cat "$HOME/zone-b-task-b2.patch"
echo "Now compare the patch with the injected change (one operator in neumaier.cpp)."
