#!/usr/bin/env bash
# anchor_push.sh: copy a risk_cli anchor file to an off-machine git repo (THREAT_MODEL T11).
# Usage: scripts/anchor_push.sh ANCHOR [--check] [--clone DIR]
#   default clone: ~/paranoid-anchors (a clone of a repo whose default branch blocks force pushes
#   and deletion). The copy is anchors/<16 hex of sha256(real path of ANCHOR)>.jsonl.
# Rule: the anchor file only ever grows. The off-machine copy (after pulling) must be a byte PREFIX
#   of the local file; anything else (lines edited, removed, file missing) is an ALERT, exit 3, and
#   nothing is pushed, so the remote keeps the evidence.
# --check: compare only, never commit or push.
# Exit: 0 pushed or up to date, 3 ALERT, 20 git/pull/push failure, 2 bad invocation.
set -uo pipefail
ANCHOR=""; CHECK=0; CLONE="$HOME/paranoid-anchors"
while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK=1; shift;;
    --clone) CLONE=${2:-}; shift 2;;
    -*) echo "anchor_push: unknown option $1" >&2; exit 2;;
    *) [ -z "$ANCHOR" ] || { echo "anchor_push: one ANCHOR only" >&2; exit 2; }; ANCHOR=$1; shift;;
  esac
done
[ -n "$ANCHOR" ] && [ -n "$CLONE" ] || { echo "usage: anchor_push.sh ANCHOR [--check] [--clone DIR]" >&2; exit 2; }
[ -d "$CLONE/.git" ] || { echo "anchor_push: $CLONE is not a git clone" >&2; exit 2; }
G=(git -C "$CLONE" -c core.fsmonitor= -c core.hooksPath=/dev/null --no-pager)

REAL=$(realpath -m -- "$ANCHOR")
ID=$(printf '%s' "$REAL" | sha256sum | cut -c1-16)
REL="anchors/$ID.jsonl"; COPY="$CLONE/$REL"

"${G[@]}" pull -q --ff-only 2>/dev/null || { echo "anchor_push: git pull failed in $CLONE" >&2; exit 20; }

if [ -e "$COPY" ]; then
  if [ ! -f "$REAL" ]; then
    echo "ALERT: $REAL is missing but the off-machine copy $REL has $(wc -l < "$COPY") lines" >&2; exit 3
  fi
  rs=$(stat -c %s "$COPY"); ls_=$(stat -c %s "$REAL")
  if [ "$ls_" -lt "$rs" ] || ! cmp -s -n "$rs" -- "$COPY" "$REAL"; then
    echo "ALERT: $REAL is not an extension of the off-machine copy $REL (lines edited or removed)" >&2; exit 3
  fi
  if [ "$ls_" -eq "$rs" ]; then echo "anchor_push: up to date ($REL, $(wc -l < "$COPY") lines)"; exit 0; fi
elif [ ! -f "$REAL" ]; then
  echo "anchor_push: $REAL does not exist and has no off-machine copy yet; nothing to do" >&2; exit 2
fi

if [ "$CHECK" -eq 1 ]; then echo "anchor_push: local has new lines not yet pushed ($REL)"; exit 0; fi
mkdir -p "$CLONE/anchors"
cp -- "$REAL" "$COPY.tmp" && mv -- "$COPY.tmp" "$COPY" || { echo "anchor_push: copy failed" >&2; exit 20; }
n=$(wc -l < "$COPY"); last=$(tail -n 1 "$COPY" | python3 -c 'import json,sys; d=json.loads(sys.stdin.read()); print(d["seq"], d["head"][:16])' 2>/dev/null || echo "?")
"${G[@]}" add -- "$REL" && \
"${G[@]}" -c user.name="${ANCHOR_PUSH_NAME:-anchor-push}" -c user.email="${ANCHOR_PUSH_EMAIL:-anchor-push@localhost}" \
  commit -q -m "anchor $ID: $n lines, last seq/head $last" -m "source: $REAL" && \
"${G[@]}" push -q origin HEAD 2>/dev/null || { echo "anchor_push: commit or push failed (remote may have refused)" >&2; exit 20; }
echo "anchor_push: pushed $REL ($n lines, last $last)"
