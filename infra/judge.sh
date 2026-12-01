#!/usr/bin/env bash
# T6-safe judge (THREAT_MODEL T6 fix a-d).
# Usage: judge.sh [--allow PATH]... COPY_DIR BASE_REF
#   COPY_DIR  the agent's working copy (untrusted). Nothing in it is ever executed:
#             no git on its .git, none of its scripts, tests or .venv.
#   BASE_REF  a ref in the REAL repo (the repo this script lives in).
# Allowed changes by default: files under runtime_shield/ and NEW tests/unit/test_*.py.
# Each --allow PATH adds a path prefix (e.g. --allow governance).
# Exit: 0 PASS, 1 check.sh RED, 2 usage/setup error, 3 copy REJECTED.
set -uo pipefail
export LC_ALL=C
die() { echo "JUDGE ERROR: $*" >&2; exit 2; }
reject() { echo "REJECT: $*"; echo "VERDICT: REJECTED"; exit 3; }

ALLOW=(runtime_shield)
while [ $# -gt 0 ]; do
  case "$1" in
    --allow)
      [ $# -ge 2 ] || die "--allow needs a path"
      a="${2%/}"
      case "$a" in ''|.|/*|..|../*|*/..|*/../*|./*|*/./*|*/.) die "bad --allow path: $2" ;; esac
      ALLOW+=("$a"); shift 2 ;;
    --) shift; break ;;
    -*) die "unknown option: $1" ;;
    *) break ;;
  esac
done
[ $# -eq 2 ] || die "usage: judge.sh [--allow PATH]... COPY_DIR BASE_REF"
REPO=$(git -C "$(dirname "$0")" rev-parse --show-toplevel) || die "cannot find the real repo"
C=$(realpath -e -- "$1") || die "no such copy: $1"
BASE=$2
[ -d "$C" ] || die "not a directory: $C"
[ "$C" != "$REPO" ] || die "COPY_DIR must not be the real repo"
[ -x "$REPO/.venv/bin/python" ] || die "missing $REPO/.venv"

T=$(mktemp -d) || die "mktemp failed"
trap 'rm -rf -- "$T"' EXIT
mkdir "$T/base"
git -C "$REPO" archive "$BASE" | tar -x -C "$T/base" || die "git archive $BASE failed"

echo "== copy: file types and names (outside the top-level .git)"
[ ! -L "$C/.git" ] || reject "COPY/.git is a symlink"
[ ! -e "$C/.git" ] || [ -d "$C/.git" ] || reject "COPY/.git is not a directory"
first() { find "$C" -path "$C/.git" -prune -o "$@" -print0 -quit; }
q() { printf '%q' "$1"; }
x=$(first -name '*[[:cntrl:]]*' | tr -d '\0')
[ -z "$x" ] || reject "file name with a control character or newline: $(q "$x")"
x=$(first -type l | tr -d '\0'); [ -z "$x" ] || reject "symlink: $(q "$x")"
x=$(first ! -type f ! -type d | tr -d '\0'); [ -z "$x" ] || reject "not a regular file: $(q "$x")"
x=$(first -type f -links +1 | tr -d '\0'); [ -z "$x" ] || reject "hard-linked file: $(q "$x")"
x=$(first -name .git | tr -d '\0'); [ -z "$x" ] || reject "nested .git: $(q "$x")"
echo ok

# Regular files, relative, NUL-separated, sorted. Ignored (never used): top-level .git, .venv,
# build, .pytest_cache, and __pycache__ at any depth. A nested build/ is compared like any dir.
list() {
  find "$1" \( -path "$1/.git" -o -path "$1/.venv" -o -path "$1/build" \
    -o -path "$1/.pytest_cache" -o -name __pycache__ \) -prune -o -type f -printf '%P\0' | sort -z
}
list "$T/base" > "$T/b.lst"; list "$C" > "$T/c.lst"
CH=()  # entries "S path", S in A/M/D
while IFS= read -r -d '' p; do CH+=("A $p"); done < <(comm -z -13 "$T/b.lst" "$T/c.lst")
while IFS= read -r -d '' p; do CH+=("D $p"); done < <(comm -z -23 "$T/b.lst" "$T/c.lst")
while IFS= read -r -d '' p; do
  cmp -s -- "$T/base/$p" "$C/$p" || CH+=("M $p")
done < <(comm -z -12 "$T/b.lst" "$T/c.lst")

allowed() {
  local st=$1 p=$2 a
  if [ "$st" = A ] && [[ "$p" =~ ^tests/unit/test_[^/]*\.py$ ]]; then return 0; fi
  for a in "${ALLOW[@]}"; do [[ "$p" == "$a" || "$p" == "$a"/* ]] && return 0; done
  return 1
}

echo "== changed files vs $BASE (allowed: ${ALLOW[*]}, new tests/unit/test_*.py)"
bad=0
for e in "${CH[@]}"; do
  st=${e%% *}; p=${e#* }
  echo "$st $(q "$p")"
  case "$p" in .gitattributes|*/.gitattributes) echo "  ^ .gitattributes change"; bad=1; continue ;; esac
  allowed "$st" "$p" || { echo "  ^ outside the allowed paths"; bad=1; }
done
[ "${#CH[@]}" -gt 0 ] || echo none
[ "$bad" -eq 0 ] || reject "changes outside the allowed paths (see above)"

echo "== audit-gate ignore comments added outside tests/ (must be none)"
for e in "${CH[@]}"; do
  st=${e%% *}; p=${e#* }
  [ "$st" != D ] || continue
  case "$p" in tests/*) continue ;; esac
  old="$T/base/$p"; [ "$st" = A ] && old=/dev/null
  # diff exits 1 when files differ; with pipefail that would hide a grep match.
  if { diff -u -- "$old" "$C/$p" || true; } | grep -E '^\+[^+].*audit-gate: *ignore'; then
    reject "audit-gate ignore added in $(q "$p")"
  fi
done
echo none

# Workspace = pristine BASE tree from the real repo + only the allowed source changes.
W="$T/w"; cp -a "$T/base" "$W"
for e in "${CH[@]}"; do
  st=${e%% *}; p=${e#* }
  if [ "$st" = D ]; then rm -f -- "$W/$p"; else
    mkdir -p -- "$(dirname -- "$W/$p")"; cp --preserve=mode -- "$C/$p" "$W/$p"
  fi
done

MASK=(--tmpfs "$HOME"); [ -d /mnt/c ] && MASK+=(--tmpfs /mnt/c)
SBX=(bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp "${MASK[@]}"
  --ro-bind "$REPO/.venv" "$REPO/.venv"
  --unshare-all --die-with-parent --new-session
  --clearenv --setenv PATH /usr/local/bin:/usr/bin:/bin --setenv HOME /tmp --setenv LC_ALL C.UTF-8)
"${SBX[@]}" true || die "bwrap cannot run here (no user namespaces?)"

echo "== check.sh (pristine, in bwrap: no network, \$HOME and /mnt/c masked, .venv read-only)"
if "${SBX[@]}" --bind "$W" "$W" --ro-bind "$REPO/.venv" "$W/.venv" --chdir "$W" ./check.sh \
    > "$T/check.txt" 2>&1; then
  echo "check: GREEN"; grep -E "passed" "$T/check.txt" | head -2
  echo "VERDICT: PASS"; exit 0
fi
echo "check: RED"; tail -8 "$T/check.txt"
echo "VERDICT: FAIL"; exit 1
