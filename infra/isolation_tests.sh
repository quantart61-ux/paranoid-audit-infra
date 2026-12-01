#!/usr/bin/env bash
# Manual isolation checks. Needs bubblewrap, socat, jq and Ollama running on 127.0.0.1:11434.
set -u
pass=0; fail=0
ok()  { echo "PASS $1"; pass=$((pass+1)); }
bad() { echo "FAIL $1"; fail=$((fail+1)); }

out=$(timeout 20 ~/bin/zone-b bash -c 'for p in ~/vault_private ~/.ssh /mnt/c; do [ -e "$p" ] && ls -A "$p"; done; true' 2>&1 | head -3)
[ -z "$out" ] && ok "T1 zone-b cannot see vault, ~/.ssh or /mnt/c (absent or empty)" || bad "T1 zone-b can see files: $out"

timeout 20 ~/bin/zone-a curl -sS -m 5 -o /dev/null https://example.com >/dev/null 2>&1; rc=$?
[ "$rc" -eq 6 ] && ok "T3 zone-a cannot resolve names (exit 6)" || bad "T3 expected exit 6, got $rc"

timeout 20 ~/bin/zone-a curl -sS -m 5 -o /dev/null http://1.1.1.1 >/dev/null 2>&1; rc=$?
[ "$rc" -eq 7 ] && ok "T3b zone-a cannot reach a raw IP (exit 7)" || bad "T3b expected exit 7, got $rc"

m=$(timeout 20 ~/bin/zone-a bash -c 'curl -fsS -m 5 http://127.0.0.1:11434/api/tags | jq -r ".models[].name"' 2>/dev/null | head -1)
[ -n "$m" ] && ok "T4 zone-a reaches the model through the bridge ($m)" || bad "T4 no model listed"

k=$(timeout 20 ~/bin/zone-a bash -c 'ls ~/.local/share/opencode/auth* 2>/dev/null' 2>/dev/null | head -1)
[ -z "$k" ] && ok "T5 zone-a has no credential file (auth*)" || bad "T5 found: $k"

echo "passed=$pass failed=$fail"
[ "$fail" -eq 0 ]
