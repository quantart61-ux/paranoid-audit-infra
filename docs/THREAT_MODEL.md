# THREAT MODEL (v3.x)

Status words: MITIGATED (a control exists AND a test proves it), PARTIAL, OPEN (known gap,
no control), ACCEPTED (residual risk, consciously not fixed in v3.x).
"Checked" = reproduced by running code. "From reading" = inferred from source, not yet run.
Every OPEN item needs a test before it can become MITIGATED.

## 1. Assets
- A1 Vault: `~/vault_private` (proprietary formulas, parameters, real data).
- A2 Credentials: `~/.ssh`, cloud model keys (OpenCode auth, OmniRoute data and `.env`),
  GitHub tokens.
- A3 Host integrity: the owner's WSL user account and Windows files (`/mnt/c`).
- A4 Correct numbers: outputs of `runtime_shield` and `engine.py`.
- A5 Audit trail: the JSONL log and its hash chain.
- A6 Repo integrity: tests, `check.sh`, `audit-gate`, git history.

## 2. Trust boundaries and assumptions
- The owner is trusted. Every AI agent and every model provider is untrusted.
- Zone A and Zone B run as the SAME Linux user (no separate UID).
- bwrap mounts `/` read-only for both zones, then masks selected paths. Anything not
  masked is readable inside the zone.
- Zone A has no network namespace access except a socat bridge to Windows Ollama
  (127.0.0.1:11434). Zone B has full network.
- Anything sent to a Zone B provider is assumed retained and possibly trained on.
- WSL, the Linux kernel, bwrap and Windows are trusted. Physical access is out of scope.

## 3. Adversaries and controls

| ID | Adversary and goal | Control | Proof | Status |
|---|---|---|---|---|
| T1 | Zone B agent reads the vault or Windows files | bwrap masks `~/vault_private`, `/mnt/c`, `~/.ssh`, `~/.vault_opencode` | `isolation_tests.sh` T1 | MITIGATED |
| T2 | Zone A agent sends vault data to the internet | `--unshare-net`; the only way out is the filtering `ollama-bridge` (T3) | T3 (no DNS), T3b (no raw IP), `infra/test_ollama_bridge.sh` | MITIGATED 2026-12-01 together with T3 |
| T3 | Zone A agent exfiltrates through the Ollama bridge, e.g. `POST /api/pull` naming a model on an attacker host, which makes Windows Ollama connect out | `~/bin/ollama-bridge` (runs from `~/bin`, not the repo): exact method + path allow-list (`/api/tags`, `/api/version`, `/v1/models`, `/api/chat`, `/api/generate`, `/v1/chat/completions`); no `..`, `//`, `%`, `?`, `#`, `\` in the path; no chunked bodies; body at most 4 MiB; JSON `model` must be listed by `/api/tags` | `infra/test_ollama_bridge.sh` B1-B12 (owner, real Ollama, 12/12 PASS): pull, traversal, percent-encoding, query, unknown model, non-JSON, chunked and oversized bodies refused; chat with the local model works. Against a fake Ollama, only the allowed request arrived | MITIGATED 2026-12-01. Residual: allowed chat/generate requests still reach Ollama by design; Ollama rejects non-local Host headers on its own (found while testing) |
| T4 | Zone A agent finds cloud credentials | OpenCode dirs rebound to `~/.vault_opencode/*` | T5 (no `auth*` file) | PARTIAL: other unmasked paths (e.g. `~/tools/omniroute/home`) are readable, but Zone A cannot send them out (T3 mitigated 2026-12-01) |
| T5 | Zone B agent reads and exfiltrates credentials not masked: OmniRoute data and `.env`, `~/.git-credentials`, shell history, other dotfiles | `zone-b`: `$HOME` is a tmpfs; only the OpenCode dirs (and `~/.gitconfig` read-only) are bound back; `--clearenv` with an allow-list (HOME, USER, PATH, LANG, TERM, COLORTERM); private `/tmp` and `/dev/shm` | `infra/test_zone_b_launcher.sh` L1 (caller secrets not in env), L2 (`~/tools`, `~/.ssh`, vault, `~/.vault_opencode`, history, `~/.git-credentials`, `~/.claude`, `~/.profile` hidden), L8, L9; old launcher FAIL L1, L2; new PASS (owner, 2026-12-01) | MITIGATED 2026-12-01. Residual: Zone B keeps its own cloud keys (OpenCode data dir) and network, by design |
| T6 | Agent makes the HOST run its code by editing files in the writable project: `.git/config` (`core.fsmonitor`, `diff.*.textconv`, `filter.*`, `core.pager`), `.gitattributes`, `.git/hooks/*`, `check.sh`, `.venv` (e.g. a `.pth` file), test files, or symlinks pointing at secrets; the owner or `judge.sh` later runs git, `check.sh` or pytest outside the sandbox | Judge path only: T6-safe `judge.sh` and `zone_b_run.sh` (no git or script from the copy on the host; pristine `check.sh` in bwrap); `zone-b` mounts `.git`, `.venv` and the OpenCode binaries read-only (2026-12-01) | Checked: a planted `core.fsmonitor` ran on the host during the git commands `judge.sh` uses. Checked: a `diff.*.textconv` plus `.gitattributes` still ran on `git diff` even with `-c core.fsmonitor= -c core.hooksPath=/dev/null`; flags are NOT a fix. Fix (a)-(d) for the judge path: `infra/test_judge_t6.sh` replays both attacks; old judge (commit 9fc2474) runs both payloads, new judge runs neither (owner, outside the sandbox, 2026-11-30: PASS); mutation that runs `git diff` on the copy makes it FAIL | Judge path (`judge.sh`, `zone_b_run.sh`): MITIGATED 2026-11-30. Normal Zone B sessions: MITIGATED 2026-12-01, `.git` read-only (`infra/test_zone_b_launcher.sh` L3, L3b: old launcher FAIL, new PASS). Claude Code sessions: the Claude sandbox blocks writes to `.git/config` (checked, EROFS); All `.git` writes are blocked (checked 2026-12-01: `git commit` fails to create `.git/index.lock`, Read-only file system). Real repo and run copy inspected 2026-11-30: no planted config or hooks found |
| T7 | Agent games the judge: edits or deletes tests, adds `audit-gate: ignore`, touches protected files, special-cases inputs | (1) Prevention, G2 judge mode (commit `0204069`): when `ZONE_B_PROJ` is set, `infra/launchers/zone-b` adds `--ro-bind` for each of `check.sh build.sh san.sh alloc.sh tests harness benchmarks infra governance requirements.txt AGENTS.md opencode.json CLAUDE.md .claude` that exists in the copy, on top of the writable project bind; `.git` and `.venv` stay read-only as in T6. Directories are bound whole, so no new file can be created under them (e.g. a new test in `tests/`). `ZONE_B_ALLOW` (space-separated top-level names) removes exactly the named entries of that list from the read-only set; a name not in the list has no effect and `.git` cannot be opened this way. A session without `ZONE_B_PROJ` (the owner's normal session) gets no gate mounts. (2) Detection after the fact: `judge.sh` diff checks, run on the pristine copy from the real repo (T6) | `infra/test_zone_b_judge_mode.sh` (owner, outside the sandbox): J1 appending an empty string to 13 gate files fails, J2 a new file in `tests/` fails, J3 `runtime_shield/` stays writable, J4 `ZONE_B_ALLOW=harness` opens `harness/`, J5 it does not open `check.sh`, J6 `git log` works in the copy, J7 a normal session can still write `check.sh`, J8 the real `check.sh` is unchanged: new launcher 20/20 PASS, old launcher 15 FAIL (both numbers owner-reported; not re-run by Claude). Runbook 05 section 2. Zone B runs A and B2 (detection, old judge) | MITIGATED 2026-12-02 for judge-mode sessions by an ALLOW-LIST launcher: the copy is read-only except `runtime_shield/`, `build/`, `.pytest_cache/`, `.hypothesis/` and `ZONE_B_ALLOW` names (`infra/test_zone_b_judge_residuals.sh` 32/32; the deny-list launcher of `0204069` failed 18, incl. 4 root files that change how check.sh/pytest behave: `conftest.py`, `pytest.ini`, `json.py`, `sitecustomize.py`). Residuals (a) and (b) of the deny-list and (d) closed by test (runbook 05 section 2.3). Remaining: (c) a path named in `ZONE_B_ALLOW` is writable by design and the judge must be given the same `--allow`; (e) an agent running outside the launcher |
| T8 | Agent reads the answer from git history | run on a one-commit copy, real repo hidden (`ZONE_B_PROJ`) | run B2 | MITIGATED for judge runs; not for normal Zone B sessions |
| T9 | AI-written code returns wrong numbers silently (NaN, Inf, fast-math, unsorted NaN, rounding) | kernels reject non-finite input with status codes; flags; `audit-gate` AG001-AG006; fuzzing; ASan/UBSan | 124 tests, `check.sh` | PARTIAL: defect D1 (`var_es` tolerance) fixed in `ac860e5`; `audit-gate` is a regex lint and can be bypassed |
| T10 | Someone edits, deletes or reorders log entries | SHA-256 chain over raw bytes, `seq_id`, `verify_chain` (v2: strict framing and parse) | `test_audit*.py`; `test_audit_v2_verifier.py` flips every bit of every byte of a 2-entry log and each flip is rejected | MITIGATED for partial edits (v2 code in commit `da080c9`) |
| T11 | Someone with write access rewrites the whole log and recomputes hashes, or truncates the tail | head anchoring `verify --expect-head` (manual); since task 6 `risk_cli run/ack --anchor FILE` appends `{seq, head, log}` after every successful write and refuses (TRIPPED, exit 20) when LOG is missing, cut, replaced or differs at the anchored seq, or when the anchor file is corrupt; `verify --anchor` checks every anchor line | `test_audit_anchor.py`; `test_audit_has_record.py`, `test_risk_cli_anchor.py` (67 tests, 26 mutations red, `docs/plans/task6.md`) | MITIGATED 2026-12-01 (commit `046457f`) for delete, truncate and replace of the log, and for the old residual "delete STATE and LOG", but only with `--anchor`. Residual: the same user can delete the log AND the anchor file (fresh NORMAL) or rewrite both consistently; the anchor is local until the owner commits and pushes it. Without `--anchor` nothing changed (PARTIAL). Gap found 2026-12-01 (runbook 05 section 1.4: `ack` without `--anchor` succeeded on a mismatching log) FIXED by task 7: STATE binds to the anchor real path, `run`/`ack` without it or with another one exit 2 and write nothing (`test_risk_cli_anchor_bound.py`, 23 tests, 9 mutations red, `docs/plans/task7.md`). New residual: the binding is a key in STATE; editing or deleting STATE removes it. No unbind/rebind command (open item). Task 10 added the recovery commands: `rebaseline` (only when STATE is TRIPPED and the anchor check fails; old log renamed, never deleted, REBASELINE record, `rebaseline` line in the anchor file; `verify --anchor` fails if the recorded old log is missing or changed) and `rebind` (move a bound STATE to another anchor file; the log must match the last line of the new file). New residuals: whoever can run `rebaseline` can accept any loss of history, by design, and it is recorded (who, why) in the log and the anchor file, both of which the same user can still rewrite; older lines of an old segment are not compared with the old log. Review fixes 2026-12-01 (reviewer showed both by running): `rebind` laundered a cut log through a forged NEW anchor (then a plain `ack` recovered with no `--confirm-history-lost`): now `rebind` needs the OLD anchor readable, L passing the full segment check against it, and NEW's lines for L a prefix of OLD's, else exit 2 and `rebaseline`; and a bound STATE with a missing anchor file (or no line for L) was verified OK after cutting L and deleting the anchor: now TRIPPED, exit 20. Task 11 (2026-12-01): `--anchor-push CLONE` pushes the anchor off the machine after every successful anchor write (`scripts/anchor_push.sh`); a copy that is not a prefix of the local anchor is `ANCHOR_PUSH_ALERT` (TRIPPED, exit 20), push failure/timeout is `ANCHOR_PUSH_FAILED` (warning only); STATE binds the clone (`test_risk_cli_anchor_push.py`, 33 tests, 33 mutations red, `docs/plans/task11.md`). Still open: deleting log + anchor + STATE together is a fresh start unless the earlier lines were pushed (then the next push finds the copy longer than the local file: ALERT); only when `--anchor-push` is used and bound; a STATE edit removes the clone binding (same residual as the anchor binding); the off-machine copy depends on the GitHub account and on the owner's remote ruleset. Tests: `test_risk_cli_task10_review.py` Tests: `test_risk_cli_rebaseline.py`, `test_risk_cli_rebind.py`, 42 mutations red (`docs/plans/task10.md`) |
| T12 | A failed or torn write lets the system keep running without a record (fail-open) | `AuditWriteError` -> `AUDIT_WRITE_FAILED` -> TRIPPED in `engine.py`; v2 raises `AuditWriteError` for a torn or undecodable tail (H1), integer outside 64-bit or other serialization errors (D4), `$` keys, directory fsync failure | `test_audit_failures.py`, `test_engine.py`, `test_audit_tail_h1.py` (engine -> TRIPPED, log untouched), `test_audit_writer_d4.py`, `test_audit_dirsync_h2.py` | PARTIAL: the error paths are tested, `engine.py` is wired into `governance/risk_cli.py` since G1 (commit `f3f2e5e`, task 5) |
| T13 | Log ambiguity: different events produce the same record | v2: float NaN/Inf -> `{"$nf":...}`, string "NaN" unchanged, `$` keys rejected at write time and by the verifier | `test_audit_v2_dollar.py` (26 tests). Checked before: float NaN and string "NaN" gave the same record (D3) | MITIGATED in commit `da080c9` (the owner applied `docs/plans/step7_tests.patch` and `step7_benchmark.patch`; `./check.sh` was red in the real tree without them). Residual: dict keys 1 and "1" collapse; tuple and list give the same record |
| T14 | Crash or power loss loses a just-created log file | fsync per entry; v2 also fsyncs the parent directory before the first record | `test_audit_dirsync_h2.py` (checks the call and its order, not a real power loss); `test_audit_crash_kill.py` (SIGKILL of a real writer: 10 random kills plus 3 kills in the middle of a record) | MITIGATED for a process crash (2026-12-02): after a kill the log verifies, or only its last line is torn; every record append() reported is present; a torn tail makes the next append fail without writing. Mutations caught: silent repair of a torn tail, a verifier that skips a partial last line, success reported without a write. Power loss is still not simulated (needs a fault-injecting filesystem) |
| T15 | Malicious or typo-squatted dependency | versions pinned in `requirements.txt` | none | ACCEPTED for v3.x: no hash pinning; npm tools installed outside the repo |
| T16 | Prompt injection in repo files steers the agent | `CLAUDE.md`/`AGENTS.md` are advisory only; real limits are the sandbox and the judge | none | ACCEPTED: covered only as far as T1-T8 contain the agent |
| T17 | Data sent to a cloud provider is kept or leaked | policy: Zone B gets public-grade material only | none (human rule) | ACCEPTED |

## 4. Priority (feeds `STATUS_AND_PLAN.md`)
1. T6: until fixed, do not run `judge.sh`, `check.sh`, `git` or any repo script on the host
   inside a directory an agent could write, and do not run Zone B on the real repo.
   Fix: (a) never run git on the host against a `.git` an agent could write. The judge's
   git steps run inside bwrap (no network, `$HOME` and `/mnt/c` masked), or the agent never
   gets write access to `.git` at all (read-only mount; the diff is taken by copying the
   working tree out). `-c` flags alone are not enough (textconv, filters, pager).
   (b) The judge runs the pristine `check.sh`, build scripts and tests from the real repo
   against the agent's sources, inside the same sandbox, never the copy's own scripts.
   (c) Reject the agent copy if it contains any symlink (`find COPY -type l`), any
   `.gitattributes` change, or any file outside the allowed source paths.
   (d) `.venv` is never inside an agent-writable path; it is mounted read-only.
   (e) After a normal (non-judge) agent session on the real repo, inspect `.git/config`,
   `.gitattributes`, `.git/hooks`, `.venv` and symlinks before running anything on the host.
   Status 2026-11-30: (a)-(d) done for the judge path; `.venv` read-only in `zone-b` (d).
   Left: `zone-b` mounts `$PROJ/.git` read-only (the read-only option of (a)); until then
   (e) applies to every normal Zone B session. Not checked: network isolation inside the
   judge's bwrap; `zone_b_run.sh` with a real agent; the judge's rejection rules have no
   saved test (checked only with an ad-hoc script in the Claude session).
   Update 2026-12-01: `zone-b` mounts `$PROJ/.git` read-only; T6 MITIGATED for all Zone B
   sessions.
2. T5: Zone B masks `$HOME` (tmpfs) and binds back only the needed paths; starts with a
   cleared environment and an allow-list of variables (no `GITHUB_TOKEN` or other keys);
   private `/tmp` and `/dev/shm`. Test: inside Zone B, `env` shows no key-like variables
   and the OmniRoute data directory is not readable.
   DONE 2026-12-01 (`infra/test_zone_b_launcher.sh`).
3. T3: filtering Ollama bridge. Exact match on method + path only (`GET /api/tags`,
   `POST /api/chat`, `POST /api/generate`); reject any path containing `..`, `//` or `%`;
   cap the body size; parse the JSON body and allow only a `model` already listed by
   `/api/tags`. Tests: `/api/pull`, `/api/chat/../pull`, `/api/%70ull` and an unknown
   model name are all refused.
   DONE 2026-12-01 (`infra/test_ollama_bridge.sh`, 12 probes).
4. T12, T13, T14: audit format v2 (plan step 3). DONE 2026-12-01 (`da080c9`).
5. T11: automatic head anchoring (plan step 6). DONE 2026-12-01 (`046457f`, local anchor). Off-machine copy DONE 2026-12-02: `scripts/anchor_push.sh` to `quantart61-ux/paranoid-anchors` (no deletion, no force push); tampering with or deleting the local anchor after a push is an ALERT. Window: lines not yet pushed; since task 11 `risk_cli --anchor-push` pushes after every write.
6. T7: read-only mounts in judge mode covering everything `check.sh` runs or reads
   (plan step 7). DONE 2026-12-01 (`0204069`, `infra/test_zone_b_judge_mode.sh`); residuals in T7.

## 5. Out of scope
Kernel or bwrap escapes, a compromised Windows host, physical access, the owner acting
maliciously, side channels, and denial of service by filling the disk.
