#!/usr/bin/env bash
# ship.sh: the OWNER's one command to turn Claude Code's finished work into a pull request.
# Usage: scripts/ship.sh BRANCH "type: what" [--allow-protected]
#   type is feat|fix|test|docs (CLAUDE.md section 7).
# Does NOT run check.sh or any repo script on the host (agent-written code; CI runs it on GitHub).
# git runs with fsmonitor and hooks disabled (THREAT_MODEL T6). Refuses protected paths unless
# --allow-protected (the owner has read and approved those changes).
set -euo pipefail
BR=${1:-}; MSG=${2:-}; ALLOW=${3:-}
[ -n "$BR" ] && [ -n "$MSG" ] || { echo "usage: scripts/ship.sh BRANCH \"type: what\" [--allow-protected]" >&2; exit 2; }
[[ "$MSG" =~ ^(feat|fix|test|docs):\ .+ ]] || { echo "ship: message must start with feat:|fix:|test:|docs: " >&2; exit 2; }
[[ "$BR" =~ ^[A-Za-z0-9._/-]+$ && "$BR" != main && "$BR" != -* ]] || { echo "ship: bad branch name" >&2; exit 2; }
[ -z "$ALLOW" ] || [ "$ALLOW" = --allow-protected ] || { echo "ship: unknown option $ALLOW" >&2; exit 2; }
cd "$(git rev-parse --show-toplevel)"
G=(git -c core.fsmonitor= -c core.hooksPath=/dev/null --no-pager)

cur=$("${G[@]}" branch --show-current)
[ "$cur" = main ] || [ "$cur" = "$BR" ] || { echo "ship: on branch '$cur', not '$BR'" >&2; exit 2; }

changes=$("${G[@]}" status --porcelain --untracked-files=all)
[ -n "$changes" ] || { echo "ship: nothing to commit" >&2; exit 2; }
echo "Changes:"; printf '%s\n' "$changes"

# Protected: anything under these, plus any MODIFIED/DELETED/RENAMED file under tests/ (new tests are fine).
prot=$(printf '%s\n' "$changes" | awk '{st=substr($0,1,2); f=substr($0,4)}
  f ~ /^(infra\/|\.claude\/|\.github\/|check\.sh$|build\.sh$|san\.sh$|alloc\.sh$|CLAUDE\.md$|AGENTS\.md$|requirements\.txt$)/ {print; next}
  f ~ /^tests\// && st != "??" && st !~ /A/ {print}')
if [ -n "$prot" ]; then
  echo; echo "Protected paths changed:"; printf '%s\n' "$prot"
  [ "$ALLOW" = --allow-protected ] || { echo "ship: refused. Review them, then re-run with --allow-protected." >&2; exit 3; }
fi

if [ "$cur" = main ]; then "${G[@]}" switch -c "$BR"; fi   # only after every check passed
"${G[@]}" add -A
"${G[@]}" commit -q -m "$MSG"
"${G[@]}" push -q -u origin "$BR"
if url=$(gh pr view "$BR" --json url -q .url 2>/dev/null) && [ -n "$url" ]; then
  echo "ship: pushed to the existing pull request: $url"
else
  gh pr create --fill --base main --head "$BR"
fi
