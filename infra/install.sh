#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/launchers"
mkdir -p "$HOME/bin"
for f in zone-a zone-b omniroute-run ollama-bridge; do
  install -m 755 "$f" "$HOME/bin/$f"
  echo "installed ~/bin/$f"
done
echo "Next: install bubblewrap socat jq, then run the isolation tests in docs/."
