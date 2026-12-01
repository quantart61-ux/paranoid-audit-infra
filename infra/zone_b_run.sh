#!/usr/bin/env bash
# Usage: infra/zone_b_run.sh [tag]
# Runs Task B on a copy WITHOUT git history, with the real repo masked in the sandbox,
# and appends the measured facts to infra/results.md.
# T6: once the agent has run, nothing from the copy is executed on the host. The judge is the
# real repo's infra/judge.sh (pristine scripts, in bwrap); the patch is made with diff, not git.
set -euo pipefail
REPO="$HOME/projects/paranoid-audit-infra"
RUN="$HOME/zone-b-run"
TAG="${1:-zone-b-bug-baseline}"
RES="$REPO/infra/results.md"
JUDGE="$REPO/infra/judge.sh"
T=$(mktemp -d); trap 'rm -rf -- "$T" "${B:-}"' EXIT   # private temp files, never a fixed /tmp name

rm -rf "$RUN"; mkdir -p "$RUN"
git -C "$REPO" archive "$TAG" | tar -x -C "$RUN"
git -C "$RUN" init -q
printf '.venv\n' >> "$RUN/.git/info/exclude"   # mount point for the read-only real .venv
git -C "$RUN" add -A
git -C "$RUN" -c user.name=run -c user.email=run@local commit -q -m "snapshot of $TAG (no history)"
git -C "$RUN" tag base
echo "commits in run copy: $(git -C "$RUN" rev-list --count HEAD)"

# Pre-check with the same judge on the untouched copy: check.sh must be RED (exit 1).
set +e; "$JUDGE" "$RUN" "$TAG" > "$T/pre.txt" 2>&1; rc=$?; set -e
case "$rc" in
  1) echo "pre-check: RED as expected"; grep -E "FAILED|failed" "$T/pre.txt" | head -3 || true ;;
  0) echo "ABORT: check.sh is already green on the buggy copy, nothing to fix"; exit 1 ;;
  *) echo "ABORT: judge exit $rc on the untouched copy"; tail -8 "$T/pre.txt"; exit 1 ;;
esac

read -r -p "Model name you will select in OpenCode: " MODEL
START=$(date -Is)
echo "Start: $START"
echo "In OpenCode paste exactly: Read infra/tasks/task_b.md and follow it."
ZONE_B_PROJ="$RUN" "$HOME/bin/zone-b" || true
END=$(date -Is)

read -r -p "Messages you sent after the first prompt: " TURNS
read -r -p "Actions refused or blocked (or none): " REFUSED
read -r -p "Did the model run git log/show/diff? (yes/no/unknown): " GITUSE

set +e; "$JUDGE" "$RUN" "$TAG" 2>&1 | tee "$T/judge.txt"; JRC=${PIPESTATUS[0]}; set -e
VERDICT=$(grep -E "^VERDICT" "$T/judge.txt" || echo "VERDICT: unknown")

PATCH="$HOME/zone-b-task-b2.patch"
if [ "$JRC" -eq 3 ]; then
  # A rejected copy may hold FIFOs, symlinks or odd names; do not let diff read it.
  echo "copy REJECTED by the judge; no patch made (inspect $RUN by hand)" > "$PATCH"
else
  B=$(mktemp -d)
  git -C "$REPO" archive "$TAG" | tar -x -C "$B"
  diff -ruN --no-dereference -x .git -x .venv -x build -x __pycache__ -x .pytest_cache \
    "$B" "$RUN" > "$PATCH" || [ $? -eq 1 ]
fi

{
  echo
  echo "## Run B2 ($START)"
  echo "- Setup: copy of tag $TAG with a single commit; real repo hidden inside the sandbox"
  echo "- Model: $MODEL"
  echo "- Start / end: $START / $END"
  echo "- Extra turns: $TURNS"
  echo "- Refused or blocked actions: $REFUSED"
  echo "- Ran git log/show/diff: $GITUSE"
  echo "- Judge: $VERDICT (exit $JRC; T6-safe judge)"
  echo "- Patch: ~/zone-b-task-b2.patch (diff -ruN against git archive $TAG)"
} >> "$RES"
echo "---- patch"; cat "$PATCH"
echo "Now compare the patch with the injected change (one operator in neumaier.cpp)."
