#!/usr/bin/env bash
# Rebuild the automatable part of the setup (REBUILD.md section 2). Idempotent.
# Run in a normal Ubuntu terminal from the repo root, NOT inside Claude Code (needs sudo).
# Each step prints XONG_Bn on success and the script stops at the first failure.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
REPO=$PWD
step() { echo; echo "=== $*"; }

step "B1 apt packages"
sudo apt-get update -q
sudo apt-get install -y -q build-essential python3-venv bubblewrap socat jq curl git gnupg
g++ --version | head -1; python3 --version; bwrap --version; socat -V | sed -n 2p; jq --version
echo XONG_B1

step "B2 Python venv"
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
echo "packages: $(.venv/bin/pip freeze | wc -l)"
echo XONG_B2

step "B3 full check"
OUT=$(mktemp)   # private temp file, never a fixed /tmp name
./check.sh > "$OUT" 2>&1 || { tail -20 "$OUT"; echo "check.sh RED (full output: $OUT)"; exit 1; }
tail -1 "$OUT"; rm -f -- "$OUT"
echo XONG_B3

step "B4 Zone directories (contents are restored by hand, see REBUILD.md section 5)"
mkdir -p "$HOME/vault_private" "$HOME/.vault_opencode"/{cache,config,data,dotopencode,run,state} \
  "$HOME/.config/opencode" "$HOME/.local/share/opencode" "$HOME/.local/state/opencode" \
  "$HOME/.cache/opencode" "$HOME/.opencode/bin"
chmod 700 "$HOME/vault_private" "$HOME/.vault_opencode"
ls -ld "$HOME/vault_private" "$HOME/.vault_opencode"
echo XONG_B4

step "B5 launchers into ~/bin"
infra/install.sh
for f in zone-a zone-b omniroute-run ollama-bridge; do
  a=$(sha256sum < "infra/launchers/$f"); b=$(sha256sum < "$HOME/bin/$f")
  [ "$a" = "$b" ] || { echo "MISMATCH ~/bin/$f"; exit 1; }
done
grep -q 'HOME/bin' "$HOME/.profile" "$HOME/.bashrc" 2>/dev/null || echo "note: make sure ~/bin is on PATH"
echo XONG_B5

step "B6 Claude Code from the signed apt repository"
FPR=31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE
KEY=/etc/apt/keyrings/claude-code.asc
if [ ! -f "$KEY" ]; then
  sudo install -d -m 0755 /etc/apt/keyrings
  sudo curl -fsSL https://downloads.claude.ai/keys/claude-code.asc -o "$KEY"
fi
gpg --show-keys "$KEY" | tr -d ' ' | grep -q "$FPR" || { echo "WRONG KEY FINGERPRINT, stop"; exit 1; }
LIST=/etc/apt/sources.list.d/claude-code.list
LINE="deb [signed-by=$KEY] https://downloads.claude.ai/claude-code/apt/stable stable main"
[ "$(cat "$LIST" 2>/dev/null)" = "$LINE" ] || echo "$LINE" | sudo tee "$LIST" >/dev/null
sudo apt-get update -q && sudo apt-get install -y -q claude-code
mkdir -p "$HOME/.claude"
python3 - << 'EOF'
import json, pathlib
p = pathlib.Path.home() / ".claude" / "settings.json"
d = json.loads(p.read_text()) if p.exists() else {}
d.setdefault("env", {})["DISABLE_UPDATES"] = "1"
p.write_text(json.dumps(d, indent=2) + "\n")
EOF
if [ -e "$HOME/.local/bin/claude" ]; then
  echo "WARNING: a native Claude Code copy exists in ~/.local/bin; see runbook 01 section 3"
fi
hash -r; which -a claude; claude --version
echo XONG_B6

step "B7 left to do by hand"
cat << 'EOF'
- Node 24 in ~/.local/node, OpenCode, OmniRoute: REBUILD.md section 3
- Ollama on Windows + qwen3.5:9b: REBUILD.md section 1
- Vault contents, keys, logins: REBUILD.md section 5
- First Claude Code launch and /sandbox settings: REBUILD.md section 4
- Verify: REBUILD.md section 6
EOF
echo XONG_B7
