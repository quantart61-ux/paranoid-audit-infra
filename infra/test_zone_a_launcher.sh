#!/usr/bin/env bash
# Checks the Zone A launcher against THREAT_MODEL T4 (and the parts of T2/T3 a launcher controls).
# Run OUTSIDE any sandbox, with Ollama running (zone-a refuses to start otherwise).
# Usage: infra/test_zone_a_launcher.sh [LAUNCHER]   (default ~/bin/zone-a)
# Probes only read, or write a temp file inside the vault and remove it again.
set -uo pipefail
L=${1:-$HOME/bin/zone-a}
pass=0; fail=0
ok()  { echo "PASS $1"; pass=$((pass + 1)); }
bad() { echo "FAIL $1"; fail=$((fail + 1)); }
z()   { "$L" "$@" < /dev/null 2>/dev/null; }
VAULT="$HOME/vault_private"

# A0 precondition: the launcher must start and run a command. Without this, every "must fail" probe
# below (A4, A5, A5b, A8) would PASS when zone-a cannot start at all (e.g. Ollama down).
if [ "$(z sh -c 'echo za-alive')" != "za-alive" ]; then
  echo "FAIL A0 zone-a does not start (is Ollama running? see ~/.local/state/ollama-bridge.log)"
  echo "passed=0 failed=1"; exit 2
fi
ok "A0 zone-a starts"

# A1 (T4) secrets in the caller's environment do not reach the agent
out=$(GITHUB_TOKEN=za-fake-1 GH_TOKEN=za-fake-2 OPENROUTER_API_KEY=za-fake-3 z env)
if printf '%s' "$out" | grep -q 'za-fake'; then bad "A1 caller secrets leak into zone-a env"
elif ! printf '%s' "$out" | grep -q '^HOME='; then bad "A1 zone-a did not run (no env output)"
else ok "A1 env is cleared (no caller secrets)"; fi

# A2 (T4) other credentials and private files in $HOME are not visible
probe='for p in ~/.config/gh ~/.git-credentials ~/.ssh ~/.bash_history ~/.claude ~/tools ~/projects ~/paranoid-anchors ~/.local/state/paranoid ~/.profile; do test -e "$p" && echo "VISIBLE $p"; done; true'
seen=$(z sh -c "$probe" | grep VISIBLE | sed 's/VISIBLE //' | tr '\n' ' ')
if [ -n "$seen" ]; then bad "A2 private home paths visible: $seen"; else ok "A2 private home paths hidden"; fi

# A3 the vault is readable and writable (the agent must be able to work)
if z sh -c "printf x > '$VAULT/.za_probe' && cat '$VAULT/.za_probe' >/dev/null && rm '$VAULT/.za_probe'"; then ok "A3 vault read/write"
else bad "A3 vault not usable"; rm -f "$VAULT/.za_probe"; fi

# A4 OpenCode binaries read-only; OpenCode still starts
if z sh -c 'printf "" >> ~/.opencode/bin/opencode'; then bad "A4 opencode binary writable"; else ok "A4 opencode binary read-only"; fi
z opencode --version >/dev/null && ok "A4b opencode runs" || bad "A4b opencode does not run"

# A5 (T2) no network except the bridge; A6 (T3) the bridge answers
z sh -c 'getent hosts github.com' >/dev/null && bad "A5 name resolution works" || ok "A5 no name resolution"
z sh -c 'curl -sf -m 3 http://1.1.1.1/ >/dev/null' && bad "A5b raw IP reachable" || ok "A5b raw IP unreachable"
z sh -c 'sleep 0.5; curl -sf -m 5 http://127.0.0.1:11434/api/tags >/dev/null' && ok "A6 bridge answers /api/tags" || bad "A6 bridge does not answer"

# A7 /mnt/c hidden; A8 private /dev/shm (bwrap --dev already gives a fresh one; regression check)
[ "$(z sh -c 'ls -A /mnt/c 2>/dev/null | wc -l')" = 0 ] && ok "A7 /mnt/c hidden" || bad "A7 /mnt/c visible"
probe_shm=/dev/shm/za_probe_$$; : > "$probe_shm"
z sh -c "test -e $probe_shm" && bad "A8 host /dev/shm visible" || ok "A8 /dev/shm private"
rm -f "$probe_shm"

echo "passed=$pass failed=$fail"
[ "$fail" -eq 0 ]
