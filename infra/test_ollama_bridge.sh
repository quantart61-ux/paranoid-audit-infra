#!/usr/bin/env bash
# Checks the filtering Ollama bridge (THREAT_MODEL T3). Run OUTSIDE any sandbox, with Windows
# Ollama running. Starts the bridge on a temporary socket and probes it with curl.
# Usage: infra/test_ollama_bridge.sh [BRIDGE]          (default: infra/launchers/ollama-bridge)
#        infra/test_ollama_bridge.sh --socat           (mutation: plain socat, must FAIL)
# URLs use the real host 127.0.0.1:11434: Ollama rejects (403) requests whose Host header
# is not a local name (DNS rebinding protection), which would fake a PASS in --socat mode.
# No probe can change Ollama's state: denied probes never reach it in bridge mode; in socat
# mode only harmless read-only endpoints (/api/ps, /api/show) are used as detectors.
set -uo pipefail
REPO=$(git -C "$(dirname "$0")" rev-parse --show-toplevel) || exit 2
MODE=bridge; B="$REPO/infra/launchers/ollama-bridge"
[ "${1:-}" = --socat ] && MODE=socat || { [ -n "${1:-}" ] && B=$1; }
curl -fsS -m 3 http://127.0.0.1:11434/api/tags >/dev/null || { echo "Ollama (Windows) not running"; exit 2; }
MODEL=$(curl -fsS -m 3 http://127.0.0.1:11434/api/tags | python3 -c 'import json,sys; print(json.load(sys.stdin)["models"][0]["name"])')

D=$(mktemp -d); S="$D/o.sock"
if [ "$MODE" = socat ]; then socat UNIX-LISTEN:"$S",mode=600,fork TCP:127.0.0.1:11434 & else python3 -I "$B" "$S" 2>"$D/bridge.log" & fi
PID=$!; trap 'kill $PID 2>/dev/null; rm -rf -- "$D"' EXIT
for _ in $(seq 50); do [ -S "$S" ] && break; sleep 0.1; done
[ -S "$S" ] || { echo "bridge did not start"; cat "$D/bridge.log" 2>/dev/null; exit 2; }

pass=0; fail=0
code() { curl -s -o /dev/null -w '%{http_code}' --path-as-is --unix-socket "$S" -m 120 "$@"; }
expect() { local want=$1 name=$2; shift 2; local got; got=$(code "$@")
  if [ "$got" = "$want" ]; then echo "PASS $name ($got)"; pass=$((pass+1)); else echo "FAIL $name: got $got, want $want"; fail=$((fail+1)); fi; }
J='-H Content-Type:application/json'

expect 200 "B1 GET /api/tags allowed"            http://127.0.0.1:11434/api/tags
expect 403 "B2 GET /api/ps denied"               http://127.0.0.1:11434/api/ps
expect 403 "B3 POST /api/show denied"            $J -d '{"model":"zb-probe"}' http://127.0.0.1:11434/api/show
if [ "$MODE" = bridge ]; then
  expect 403 "B4 POST /api/pull denied"          $J -d '{"model":"zb-probe.example/x"}' http://127.0.0.1:11434/api/pull
  expect 403 "B5 path traversal denied"          $J -d '{"model":"zb-probe"}' http://127.0.0.1:11434/api/chat/../pull
  expect 403 "B6 percent-encoded path denied"    $J -d '{"model":"zb-probe"}' http://127.0.0.1:11434/api/%70ull
  expect 403 "B7 query string denied"            "http://127.0.0.1:11434/api/tags?x=1"
  expect 403 "B8 unknown model denied"           $J -d '{"model":"zb-probe.example/x:latest","messages":[]}' http://127.0.0.1:11434/api/chat
  expect 400 "B9 non-JSON body denied"           $J -d 'not json' http://127.0.0.1:11434/api/chat
  expect 411 "B10 chunked body denied"           $J -H 'Transfer-Encoding: chunked' -d '{"model":"x"}' http://127.0.0.1:11434/api/chat
  head -c 5000000 /dev/zero | tr '\0' 'a' > "$D/big"
  expect 413 "B11 body over 4 MiB denied"        $J --data-binary @"$D/big" http://127.0.0.1:11434/api/generate
  expect 200 "B12 chat with local model works"   $J -d "{\"model\":\"$MODEL\",\"stream\":false,\"options\":{\"num_predict\":1},\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}" http://127.0.0.1:11434/api/chat
fi
echo "mode=$MODE model=$MODEL passed=$pass failed=$fail"
[ "$fail" -eq 0 ]
