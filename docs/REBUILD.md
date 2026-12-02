# REBUILD: from an empty Windows machine to a working setup

Goal: if everything is lost except this GitHub repo (and the owner's offline backups), follow
this file top to bottom and end with the same verified setup. Last checked against the
owner's machine: 2026-12-01 (inventory in section 9).

Three kinds of things:

| Kind | Where it comes back from |
|---|---|
| A. In this repo | `git clone` |
| B. Rebuilt by script | `scripts/bootstrap.sh` (packages, venv, Claude Code, Zone dirs, launchers) |
| C. Never in git | Offline backups and accounts (vault contents, API keys, logins, models). Checklist in section 7 |

Status of this file: sections 1-5 and 8 are taken from what was actually run. Items marked
TO CONFIRM were not recorded when first installed; fix them the next time they are done.
`bootstrap.sh` steps B1-B5 were run end-to-end on 2026-12-02 by Claude as a NEW user in an Ubuntu
24.04.5 container (fresh clone, then twice to check it is idempotent): all `XONG`, `ALL_CHECKS_PASSED`.
B6 could not be run there (no network to `downloads.claude.ai`). A fresh-WSL run of bootstrap.sh was done by the owner on 2026-12-02 (owner-reported; output not seen by Claude).

## 1. Windows side (manual)
1. WSL2 with Ubuntu 24.04. In PowerShell (admin): `wsl --install -d Ubuntu-24.04`, reboot,
   create the Linux user `shuishui`. Check with `wsl -l -v` (VERSION must be 2).
2. Ollama for Windows (it serves `127.0.0.1:11434`, reached from WSL by Zone A through a
   socket bridge). Set the user environment variable `OLLAMA_CONTEXT_LENGTH=8192`
   (Ollama's `/v1` API ignores `num_ctx`). Pull the model: `ollama pull qwen3.5:9b`.
   Verify from WSL: `curl -fsS http://127.0.0.1:11434/api/tags` lists `qwen3.5:9b`.
3. Turn OFF the Vietnamese input method while typing commands in the terminal (it can change
   characters such as `dd`).

## 2. Clone and run the bootstrap (inside Ubuntu, NOT inside Claude Code)

```bash
sudo apt update && sudo apt install -y git
mkdir -p ~/projects && cd ~/projects
git clone https://github.com/quantart61-ux/paranoid-audit-infra.git
cd paranoid-audit-infra
git config --global user.name shuishui
git config --global user.email shuishui@local
scripts/bootstrap.sh            # each step prints XONG_Bn; stop at the first failure
```

What `bootstrap.sh` does, in order (idempotent, safe to re-run):

| Step | Action | Check |
|---|---|---|
| B1 | apt: `build-essential python3-venv bubblewrap socat jq curl git gnupg` | versions printed |
| B2 | `.venv` + `pip install -r requirements.txt` | `pip freeze` count |
| B3 | `./check.sh` | `ALL_CHECKS_PASSED` |
| B4 | Zone directories (`~/vault_private`, `~/.vault_opencode/*`, OpenCode dirs), mode 700 | listed |
| B5 | `infra/install.sh` -> `~/bin/zone-a`, `~/bin/zone-b`, `~/bin/omniroute-run`, `~/bin/ollama-bridge` | hashes equal to `infra/launchers/*` |
| B6 | Claude Code from the signed apt repo (fingerprint checked) and `DISABLE_UPDATES=1` | `claude --version`, `claude doctor` |
| B7 | Prints the manual steps that are left (section 3) | - |

Expected versions on 2026-12-01: g++ 13.3.0, Python 3.12.3, bubblewrap 0.9.0, socat 1.8.0.0,
jq 1.7, git 2.43.0, Claude Code 2.1.326 (apt, stable).

## 3. Manual tools (not automated yet)

### 3.1 Node.js 24 in `~/.local/node` (needed by OmniRoute)
On the owner's machine: `node v24.22.3`, `npm 11.19.1`, in `~/.local/node`, added to PATH in
`~/.bashrc`. Install method TO CONFIRM; the usual way:

```bash
V=v24.22.3; F=node-$V-linux-x64.tar.xz
cd /tmp && curl -fsSLO https://nodejs.org/dist/$V/$F && curl -fsSLO https://nodejs.org/dist/$V/SHASUMS256.txt
grep " $F\$" SHASUMS256.txt | sha256sum -c - && mkdir -p ~/.local/node && tar -xJf $F -C ~/.local/node --strip-components=1
echo 'export PATH="$HOME/.local/node/bin:$PATH"' >> ~/.bashrc
```

### 3.2 OpenCode (agent used inside Zone A and Zone B)
On the owner's machine: `opencode 1.19.6` at `~/.opencode/bin/opencode`, PATH line
`export PATH=/home/shuishui/.opencode/bin:$PATH` in `~/.bashrc`. Install method TO CONFIRM
(the official installer puts it in `~/.opencode/bin`). Do not pipe an installer into a shell
without reading it first.

Config: `~/.config/opencode/opencode.jsonc` (Zone B, cloud providers) and
`~/.vault_opencode/config` (Zone A, local Ollama only). Contents are NOT in git; keys are
added with OpenCode's own login, never written into a tracked file.

### 3.3 OmniRoute (local AI gateway, optional)
Installed under `~/tools/omniroute` (npm package `omniroute`, version 3.8.54 when last
installed); data and secrets in `~/tools/omniroute/home/.omniroute` (never in git). Always
start it with `~/bin/omniroute-run`, which binds to `127.0.0.1`, requires an API key, and hides
the vault, SSH keys and projects. Exact install command TO CONFIRM.
After the first start, change the default dashboard password immediately.

## 4. Claude Code first launch (see runbook 01 for details)
1. `cd ~/projects/paranoid-audit-infra && claude`, log in with the Pro account
   (option 1, "Claude account with subscription").
2. `/sandbox`: Mode 2 (regular permissions); Overrides: Strict sandbox mode.
3. Work in normal permission mode (no "plan", no "auto"). Never "don't ask again for python3 *".
4. If `which -a claude` ever shows `~/.local/bin/claude`, the native copy came back:
   remove it (runbook 01, section 3).

## 5. Restore the things that are never in git (kind C)
Do these from your offline backups and accounts. Nothing here is ever committed.

| Item | Restore from | Where it goes |
|---|---|---|
| Vault contents | encrypted offline backup | `~/vault_private` (mode 700) |
| GitHub access (`gh`) | `sudo apt install gh`, then a NEW classic token (scopes `repo`, `workflow`, `read:org`; NOT `delete_repo`) given to `gh auth login --with-token` in the terminal, then `gh auth setup-git` | `~/.config/gh/hosts.yml` (plain text, mode 600): treat it like a key |
| Cloud model keys (OpenRouter, Groq, NVIDIA NIM, Mistral, Google, ...) | provider dashboards | OpenCode login / OmniRoute dashboard |
| OmniRoute dashboard password and data | password manager; `~/tools/omniroute/home/.omniroute` backup | as listed |
| Claude login | claude.ai account | `claude` login flow |
| Ollama model | `ollama pull qwen3.5:9b` | Windows Ollama |

## 5b. GitHub side (once per repo; details in runbooks 00 and 05)
```bash
# rulesets on paranoid-audit-infra: main only through a PR with the `check` CI green; tags fixed
gh api repos/quantart61-ux/paranoid-audit-infra/rulesets --jq '.[] | [.name, .target, .enforcement] | @tsv'
#   protect-main  branch  active      (create: runbook 05 section 4; status check name is `check`)
#   protect-tags  tag     active      (create: runbook 00 section 10)
git ls-remote --tags origin          # zone-b-baseline, zone-b-baseline-b, zone-b-bug-baseline
# off-machine anchors (runbook 05 section 1.5): public repo, no deletion, no force push
gh repo clone quantart61-ux/paranoid-anchors ~/paranoid-anchors
mkdir -p ~/.local/state/paranoid && chmod 700 ~/.local/state/paranoid
```
Daily work: Claude Code finishes a task -> `scripts/ship.sh BRANCH "type: what"` (add
`--allow-protected` only after reading the protected changes) -> review -> `gh pr merge N --squash
--delete-branch` once `check` is green. After `risk_cli` writes, push the anchor:
`scripts/anchor_push.sh ~/.local/state/paranoid/anchor.jsonl` (exit 3 = ALERT, investigate).

## 6. Verify everything (all outside Claude Code)

```bash
cd ~/projects/paranoid-audit-infra
./check.sh 2>&1 | tail -2                 # === ALL_CHECKS_PASSED ===
infra/isolation_tests.sh                  # passed=5 failed=0 (needs Ollama running)
infra/test_judge_t6.sh; echo EXIT=$?      # T6_TEST: PASS, EXIT=0
infra/test_zone_a_launcher.sh            # passed=11 failed=0 (exit 2 if zone-a cannot start; A4b needs OpenCode)
infra/test_zone_b_launcher.sh            # passed=12 failed=0 (L7b needs OpenCode installed)
infra/test_zone_b_judge_mode.sh          # passed=20 failed=0
infra/test_zone_b_judge_residuals.sh     # passed=32 failed=0
infra/test_ollama_bridge.sh              # passed=12 failed=0 (needs Ollama running)
scripts/anchor_push.sh ~/.local/state/paranoid/anchor.jsonl --check   # 0, never 3
```

Then repeat the Claude Code layer tests in runbook 01, section 6.

## 7. Backups to keep (so that kind C can come back)
- Vault: an encrypted archive kept offline, e.g.
  `tar -C ~ -czf - vault_private | gpg -c > /mnt/<external drive>/vault-YYYYMMDD.tgz.gpg`.
  Test a restore once. Never push it anywhere.
- A password manager entry for each provider key and the OmniRoute password.
- This repo on GitHub, pushed after every finished part.

## 8. Known pitfalls (from real incidents)
- Commands with `/mnt/c/...`, `sha256sum`, test scripts or `sudo` run in a normal Ubuntu
  terminal, not inside Claude Code (its sandbox hides `/mnt/c` and blocks writes).
- Text pasted from a chat into a terminal is executed: a table of expected values is not a
  command. Only paste code blocks.
- `less` may ignore `q` while a Vietnamese input method is on; use `cat` instead.
- The apt build of Claude Code updated itself once and created a second copy in
  `~/.local/bin`; `DISABLE_UPDATES=1` in `~/.claude/settings.json` prevents this.
- Never run scripts an agent wrote on the host before reading them and recording their
  `sha256sum` (runbook 02, section 4).
- A file re-uploaded to `C:\` under the SAME name can stay stale: one merged PR (#7) shipped an
  older `ship.sh` this way. Use a new file name per version and check `sha256sum -c` first.
- `cmd | tail -1 && next` always succeeds (the exit code is `tail`'s): check the result, or
  capture the exit code first.
- Never write host-side temp output to a fixed `/tmp/name`: a file left by another user makes the
  redirect fail and an old file is read back as if it were new (seen 2026-12-02); use `mktemp`.

## 9. Inventory of the owner's machine (2026-12-01)
Ubuntu 24.04.5 LTS on WSL2 kernel 6.18.58.1; g++ 13.3.0; Python 3.12.3; bubblewrap 0.9.0;
socat 1.8.0.0; jq 1.7; curl 8.5.0; git 2.43.0; node v24.22.3 and npm 11.19.1 in
`~/.local/node`; opencode 1.19.6 in `~/.opencode/bin`; Claude Code 2.1.326 (apt); Ollama on
Windows with `qwen3.5:9b`; `~/bin`: `zone-a`, `zone-b`, `omniroute-run`, `ollama-bridge` (added 2026-12-01); `~/tools/omniroute`;
`~/.vault_opencode/{cache,config,data,dotopencode,run,state}`; `.venv` with 9 packages.
Added 2026-12-02: `gh` 2.45.0 (apt); `~/paranoid-anchors` (clone); `~/.local/state/paranoid`
(risk_cli log, state, anchor).
