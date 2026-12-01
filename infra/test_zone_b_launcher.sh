#!/usr/bin/env bash
# Checks the Zone B launcher against THREAT_MODEL T5 and T6. Run OUTSIDE any sandbox.
# Usage: infra/test_zone_b_launcher.sh [LAUNCHER]   (default ~/bin/zone-b)
# Every probe only reads, or writes an empty string / a temp file it removes again.
set -uo pipefail
L=${1:-$HOME/bin/zone-b}
REPO=$(git -C "$(dirname "$0")" rev-parse --show-toplevel) || exit 2
cd "$REPO"
pass=0; fail=0
ok()  { echo "PASS $1"; pass=$((pass + 1)); }
bad() { echo "FAIL $1"; fail=$((fail + 1)); }
z()   { env -u ZONE_B_PROJ "$L" "$@" < /dev/null 2>&1; }

# L1 (T5) secrets in the caller's environment do not reach the agent
out=$(GITHUB_TOKEN=zb-fake-1 OPENROUTER_API_KEY=zb-fake-2 AWS_SECRET_ACCESS_KEY=zb-fake-3 z env)
if printf '%s' "$out" | grep -q 'zb-fake'; then bad "L1 caller secrets leak into zone-b env"; else ok "L1 env is cleared (no caller secrets)"; fi

# L2 (T5) home directory is hidden except the bound paths
if z sh -c 'for p in ~/tools ~/.ssh ~/vault_private ~/.vault_opencode ~/.bash_history ~/.git-credentials ~/.claude ~/.profile; do test -e "$p" && echo "VISIBLE $p"; done; true' | grep -q VISIBLE; then
  bad "L2 private home paths visible: $(z sh -c 'for p in ~/tools ~/.ssh ~/vault_private ~/.vault_opencode ~/.bash_history ~/.git-credentials ~/.claude ~/.profile; do test -e "$p" && echo "$p"; done; true' | tr '\n' ' ')"
else ok "L2 private home paths hidden"; fi

# L3 (T6) .git is read-only and the host copy is unchanged
before=$(sha256sum .git/config)
if z sh -c 'printf "" >> .git/config' >/dev/null; then bad "L3 .git/config writable from zone-b"; else
  [ "$(sha256sum .git/config)" = "$before" ] && ok "L3 .git read-only" || bad "L3 .git/config changed"; fi
if z sh -c 'mkdir .git/hooks/zb_probe' >/dev/null; then rmdir .git/hooks/zb_probe 2>/dev/null; bad "L3b .git/hooks writable"; else ok "L3b .git/hooks read-only"; fi

# L4 git can still read the repo
z git -c core.fsmonitor= --no-pager log --oneline -1 >/dev/null && ok "L4 git log works inside" || bad "L4 git log fails inside"

# L5 (T6 d) .venv read-only but usable
if z sh -c 'printf "" >> .venv/pyvenv.cfg' >/dev/null; then bad "L5 .venv writable"; else ok "L5 .venv read-only"; fi
z .venv/bin/python -c 'import orjson, numpy, pytest' >/dev/null && ok "L5b .venv usable" || bad "L5b .venv not usable"

# L6 project itself is writable (the agent must be able to work)
if z sh -c 'printf x > .zb_probe && rm .zb_probe' >/dev/null; then ok "L6 project writable"; else bad "L6 project not writable"; rm -f .zb_probe; fi

# L7 OpenCode binaries read-only; OpenCode still starts
if z sh -c 'printf "" >> ~/.opencode/bin/opencode' >/dev/null; then bad "L7 opencode binary writable"; else ok "L7 opencode binary read-only"; fi
z opencode --version >/dev/null && ok "L7b opencode runs" || bad "L7b opencode does not run"

# L8 /mnt/c hidden; L9 private /dev/shm
[ "$(z sh -c 'ls -A /mnt/c | wc -l')" = 0 ] && ok "L8 /mnt/c hidden" || bad "L8 /mnt/c visible"
probe=/dev/shm/zb_probe_$$; : > "$probe"
z sh -c "test -e $probe" >/dev/null && bad "L9 host /dev/shm visible" || ok "L9 /dev/shm private"
rm -f "$probe"

echo "passed=$pass failed=$fail"
[ "$fail" -eq 0 ]
