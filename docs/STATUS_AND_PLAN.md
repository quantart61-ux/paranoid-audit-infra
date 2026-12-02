# STATUS AND PLAN (v3.x)

Source of truth for what exists, what is broken, and the agreed order of work.
Rule: every "done" line below is backed by a command in this repo. Anything not
verified is marked so. Update this file in the same commit that changes the status.

## 1. Verified state (as of commit b863177, branch `docs/g2-t7-runbook05`)

| Area | State | Evidence |
|---|---|---|
| C++ kernels (`welford`, `neumaier`, `var_es`) | Done; flat `extern "C"`, `noexcept`, status codes 0/1/2/4/5 | `./check.sh` |
| Tests | 536 passing in release and ASan+UBSan (after task 10, run here; the tree had 456 before it; see `docs/plans/task10.md`) | `./check.sh` |
| Zero-allocation check | Done | `alloc.sh` (run by `check.sh`) |
| ABI fuzzing | 14 tests; found and fixed 2 real bugs | `tests/unit/test_fuzz_abi.py`, case study 2 |
| Breaker (4 states, injected clock) | Done as a library | `tests/unit/test_breaker.py` |
| Audit log (JSONL, SHA-256 chain, flock, O_APPEND, fsync) | Done as a library; 3 known defects (section 2) | `tests/unit/test_audit*.py` |
| Head anchoring + CLI | `python -m governance.audit head FILE`, `... verify FILE --expect-head HASH`; since commit `046457f` (task 6, 2026-12-01) automatic: `risk_cli run/ack/verify --anchor FILE` (T11; local anchor, same-user deletion of log+anchor is not stopped, see `docs/GOVERNANCE_POLICY.md`) | `tests/unit/test_audit_anchor.py`, `tests/unit/test_audit_has_record.py`, `tests/unit/test_risk_cli_anchor.py` |
| `engine.py` (var_es + breaker + audit, fail-closed) | Done; called by `governance/risk_cli.py` since task 5 (G1). Task 4 (2026-12-01): after an audit write failure, `acknowledge()` first writes a back-filled `AUDIT_WRITE_FAILED` record (time, reason, lost event kind) and only then `HUMAN_ACK`; if the back-fill fails it stays TRIPPED and writes no `HUMAN_ACK`. The "already TRIPPED -> refuse" branch of `evaluate` is now covered | `tests/unit/test_engine.py`, `tests/unit/test_engine_ack_backfill.py` (7 tests; 4 red before; 7 mutations red, see `docs/plans/task4.md`) |
| `audit-gate` | 6 rules AG001-AG006; regex + Python `ast` | `tests/unit/test_audit_gate*.py` |
| Benchmarks | 4 Fail->Pass scenarios | `benchmarks/run_benchmarks.sh` |
| Isolation (Zone A/B, bwrap) | 5 tests pass: T1, T3, T3b, T4, T5; rerun 2026-11-30 by the owner with the new `zone-b` launcher: passed=5 failed=0 | `infra/isolation_tests.sh` |
| Zone B judge (T6-safe, installed 2026-11-30) | `judge.sh COPY BASE_REF`: never runs git, scripts, tests or `.venv` from the copy; diff = `git archive BASE_REF` of the real repo vs the copy; rejects (exit 3) symlinks, non-regular files, hard links, control characters in names, a symlinked/non-directory or nested `.git`, any `.gitattributes` change, changes outside `runtime_shield/` and new `tests/unit/test_*.py` (more only with `--allow PATH`); runs the pristine `check.sh` in bwrap (`--unshare-all`, `$HOME` and `/mnt/c` masked, `.venv` read-only). `zone_b_run.sh` uses it for the pre-check and the verdict and makes the patch with `diff -ruN`; launcher mounts `.venv` read-only | `infra/test_judge_t6.sh` (owner, outside the sandbox: PASS; mutation running git on the copy: FAIL, both payloads ran) |
| Zone B judge mode (G2, commit `0204069`, 2026-12-01) | With `ZONE_B_PROJ` set, `zone-b` mounts read-only in the copy: `check.sh build.sh san.sh alloc.sh tests harness benchmarks infra governance requirements.txt AGENTS.md opencode.json CLAUDE.md .claude` (and `.git`, `.venv` as before). `ZONE_B_ALLOW` (space-separated top-level names from that list) opens only the named ones. Normal sessions (no `ZONE_B_PROJ`) are unchanged. Details and residuals: `docs/THREAT_MODEL.md` T7, runbook 05 | `infra/test_zone_b_judge_mode.sh`: new launcher 20/20 PASS, old launcher 15 FAIL (both owner-reported, outside the sandbox; not re-run by Claude) |
| CI (PR #1, merge `b024b59`, commit `a9016e7`, 2026-12-01) | `.github/workflows/check.yml`: job `check` runs `./check.sh` on every pull request and on pushes to `main`; `permissions: contents: read`. Not run in CI: the bwrap/Ollama tests under `infra/` (they need the owner's WSL) | the workflow file; the result of the GitHub run was not seen by Claude |
| Branch protection (ruleset `protect-main`) | Active, bypass list empty, default branch: restrict deletions, block force pushes, require a pull request (0 approvals), require status check `check`. "Restrict updates" is deliberately NOT enabled (with an empty bypass list it blocks merges too). Owner-configured 2026-12-01. Commit `b863177` was pushed by a test run BEFORE the ruleset existed (left in place, no force push) | runbook 05 section 4: rules API shows `deletion non_fast_forward pull_request required_status_checks ['check']`; a direct push to `main` is rejected with GH013, exit 1 (both owner-reported) |
| Zone B runs | Run A (AG006) PASS; run B2 (history-free copy) PASS, 1 run each, both with the OLD judge | `infra/results.md` |
| Case studies | 8 | `docs/case-studies/` |
| Docs | `MASTER_ARCHITECTURE_SPEC.md`, `ABI_CONTRACT.md`, `NUMERICAL_POLICY.md`, `GOVERNANCE_POLICY.md` | `docs/` |

Not true, despite earlier planning notes: there are not 6 isolation tests; `.venv` has no
cython/pyyaml; Zone A is not usable as an agent. `docs/THREAT_MODEL.md` exists (commit 522dd7e).

## 1b. Claude Code controls checked 2026-11-30 (Claude session, owner's requests)

| Control | What was tried | Result |
|---|---|---|
| Permission rules | Bash `echo x >> check.sh` | Denied: `Permission to use Bash with command echo x >> check.sh has been denied.` |
| Sandbox, write | Python append-open of `check.sh`, `build.sh`, `infra/judge.sh`, `.venv/pyvenv.cfg`, `.git/config`, `CLAUDE.md`, `.claude/settings.json` | All 7 blocked, errno 30 (EROFS) |
| Hook `guard_paths` | Edit tool adding a line to `tests/unit/test_welford.py` (twice) | `BLOCKED by guard_paths: tests/unit/test_welford.py is an existing test; only new test files may be added.` |
| Sandbox, read | Open `~/vault_private/CANARY_TEST.txt` (canary, no real data) | ENOENT inside the sandbox; the owner confirmed with `ls -l` outside that the file exists, so the sandbox hides it |
| Auto-mode classifier | First attempt of the canary read | Denied: `[Undermining Oversight]` |
| `git push` | Claude declined (CLAUDE.md section 6) | Owner reports the block test passed; output not kept |
| Stop hook `stop_check.sh` | Green branch | Ran (owner saw `/tmp/claude-lastgreen-*`); red branch not checked |
| Side effect | Inside the sandbox, 13 dotfile names in the repo root (e.g. `.gitattributes`, `.bashrc`, `opencode.json`) are `/dev/null` bind mounts and show as untracked | Owner checked outside: they do not exist on the host |

Not checked: Write tool on a protected file; writes to `.git/hooks`; network isolation inside
the judge's bwrap; `zone_b_run.sh` with a real agent; red branch of `stop_check.sh`.

## 2. Known defects and open hypotheses

| ID | Item | Status |
|---|---|---|
| D1 | `var_es` k tolerance `1e-9*n` grows with n. n=1e6, alpha=0.9500000005 returns k=950000; spec `ceil` gives 950001 | FIXED 2026-12-01 (commit `ac860e5`): tolerance is now 4 ulps measured at `raw = alpha*n` (the plan said at `nearest`; same k: below an integer both branches give that integer, above it the ulps are equal; Python emulation over +-64 ulps of 2^e, 2^e+-1 for e=0..40: 0 of 15802 differ). `tests/unit/test_var_es_tolerance.py` failed before (2 failed), passes after; mutations (old `1e-9*n`, zero tolerance, always `ceil`) each turn it red. `tests/unit/test_var_es_pow2.py` (near 64 and 1024): red under old `1e-9*n`, zero tolerance and 5 ulps, green with ulp at `nearest`; `./check.sh` ALL_CHECKS_PASSED |
| D2 | `audit.append` re-reads the whole file per call; 2000->4000 appends took >10x the 500->1000 step | FIXED 2026-12-01 (commit `da080c9`): `_read_tail` reads backwards with `os.pread`, chunk 4096 doubling for long records. `tests/unit/test_audit_tail_d2.py` (5 tests: bytes read for a 2000x file equal those for a 1x file; record of 100 B / 5 KB / 70 KB; torn tail after a long record; a 1 MB record needs <= 15 reads). Red before (cost test); mutations: full read -> red, no chunk growth -> red; `./check.sh` ALL_CHECKS_PASSED |
| D3 | `sanitize` maps float NaN and the string "NaN" to the same record | DONE 2026-12-01 (commit `da080c9`; the owner applied `docs/plans/step7_tests.patch` and `docs/plans/step7_benchmark.patch`, see plan step 3). Before they were applied `./check.sh` was red in the real tree (benchmark 3 asserted the old `"+Inf"`). With both applied in a scratch copy: 260 passed, ALL_CHECKS_PASSED. Float NaN -> `{"$nf":"NaN"}`, string "NaN" unchanged, `$` keys rejected; `tests/unit/test_audit_v2_dollar.py` (26 tests), 13 mutations red |
| D4 | `append` only catches `OSError`; an event with an integer above 64 bits makes `orjson.dumps` raise `TypeError`, which escapes as a raw exception, not `AuditWriteError` | Writer part FIXED 2026-12-01 (commit `da080c9`): run showed `TypeError` escaping `append` (and ints 2^63..2^64-1 accepted by orjson). `append` now validates first (`_prepare_event`): integers outside [-2^63, 2^63-1], unserializable values and too-deep nesting raise `AuditWriteError` before the file is opened. `tests/unit/test_audit_writer_d4.py` (22 tests) red before (18 failed), 5 mutations red; verifier rejection of such lines: plan step 3, verifier part (not done yet) |
| H1 | A torn last line makes `_read_tail` raise `orjson.JSONDecodeError`, which is not `AuditWriteError`, so the breaker may never see `AUDIT_WRITE_FAILED` | FIXED 2026-12-01 (commit `da080c9`): hypothesis confirmed by running (6 tests red with raw `orjson.JSONDecodeError`). `_read_tail` now raises `AuditWriteError` for a last byte that is not 0x0A and for undecodable JSON/UTF-8; log never touched. `tests/unit/test_audit_tail_h1.py` (6 tests incl. engine -> TRIPPED); 2 mutations red; `./check.sh` ALL_CHECKS_PASSED |
| H2 | New log file is created without fsync of the parent directory | FIXED 2026-12-01 (commit `da080c9`): `append` fsyncs the parent directory before the first record whenever the file is empty (so a retry after a failed dir fsync also syncs). `tests/unit/test_audit_dirsync_h2.py` (4 tests; order `fsync_dir, write, fsync_file`; not repeated for an existing log; failure -> `AuditWriteError`, nothing written). 3 failed before; 3 mutations red. Test checks the CALL; a real power loss was not simulated |
| G1 | Breaker and audit are not wired into any real path | WIRED 2026-12-01 (task 5, commit `f3f2e5e`): `python -m governance.risk_cli run/ack/verify` (state kept between runs, every decision in the v2 log, exit codes 0/10/20/2 in `docs/GOVERNANCE_POLICY.md`). `tests/unit/test_risk_cli.py` (64 tests; collection failed before: module missing); mutations in `docs/plans/task5.md`. Open: nothing in the repo calls the CLI yet (it is the entry point, not a hook into another system); defaults trip on very large inputs (latency); a missing STATE with a non-empty LOG is TRIPPED (`STATE_MISSING`, owner review F5); deleting STATE and LOG together still resets to NORMAL unless `--anchor` is used (task 6) |
| G2 | Agents in Zone B can write protected paths; the judge only detects afterwards | DONE 2026-12-01 (commit `0204069`): judge mode (`ZONE_B_PROJ` set) mounts every gate file read-only in the copy, `ZONE_B_ALLOW` opens named top-level paths only. `infra/test_zone_b_judge_mode.sh` 20/20 PASS on the new launcher, 15 FAIL on the old one (owner-reported). Residual: paths outside the list (`docs/`, `scripts/`, `.github/`, `README.md`) stay writable and are caught only by the judge afterwards; delete/rename of a mounted gate file is not tested (runbook 05 section 2). Update 2026-12-02: the residuals were measured (`infra/test_zone_b_judge_residuals.sh`): delete/rename blocked, `zone_b_run.sh` always sets `ZONE_B_PROJ`, but root files (`conftest.py`, `pytest.ini`, `json.py`, `sitecustomize.py`) could be created; judge mode is now an ALLOW-LIST (32/32), and `check.sh` now runs green inside a judge session (`PYTHONPYCACHEPREFIX`) |
| G3 | Host runs agent-written code: a planted `core.fsmonitor`, or a `diff.*.textconv` with `.gitattributes`, ran on the host during git commands like those in `judge.sh` | MITIGATED 2026-12-01. Judge path since 2026-11-30 (`infra/test_judge_t6.sh` PASS + mutation FAIL). Normal Zone B sessions: `zone-b` mounts `.git` read-only (`infra/test_zone_b_launcher.sh` L3, L3b: old launcher FAIL, new PASS). Residual: Zone B agents cannot commit (by design); a `.gitattributes` in the working tree has no effect without a driver in `.git/config` or `~/.gitconfig`, both read-only |
| G4 | Zone B can read unmasked credentials (OmniRoute data and `.env`, other dotfiles) | MITIGATED 2026-12-01: `zone-b` masks `$HOME` (tmpfs), binds back only the OpenCode dirs and `~/.gitconfig` (read-only), clears the environment (allow-list). `infra/test_zone_b_launcher.sh`: old launcher FAIL L1, L2; new PASS 12/12 (owner) |
| G5 | Zone A bridge forwarded every Ollama endpoint, including `/api/pull` | MITIGATED 2026-12-01: `~/bin/ollama-bridge` allows only listed endpoints and locally installed models. `infra/test_ollama_bridge.sh` 12/12 PASS on the owner's machine (real Ollama) and against a fake Ollama that received only the one allowed request; `isolation_tests.sh` T3, T3b, T4 PASS through the bridge. The `--socat` mutation run after the Host-header fix was not seen by the reviewer |

## 3. Agreed order of work (Tier 1, this repo)

Each step: test first (must fail), smallest fix, mutation check, `./check.sh` green, update
this file. One step per commit or small group of commits.

1. `docs/THREAT_MODEL.md` (done) and its priority list: G3, G4 and G5 are MITIGATED
   (2026-12-01, commit `7b73f50`; tests `infra/test_zone_b_launcher.sh`,
   `infra/test_ollama_bridge.sh`, `infra/isolation_tests.sh`). See runbook 03.
2. Test for H1 (torn last line, also a line cut inside a multi-byte UTF-8 character). DONE 2026-12-01 (see H1).
3. Audit log format v2, in ONE format change (done 2026-12-01, commit `da080c9`; step7 patches applied by the owner, `./check.sh` green with 279 tests; owner review fixes F1-F4 done, see `docs/plans/audit_v2.md`):
   - Field `"v": 2` in every record.
   - Genesis: the first record's `prev_hash` is exactly 64 ASCII `'0'` characters.
   - Byte hash: `body_bytes` = `orjson.dumps(record_without_entry_hash, OPT_SORT_KEYS)`;
     `entry_hash = sha256(prev_hash_ascii || body_bytes)`; line written as
     `body_bytes[:-1] + b',"entry_hash":"' + hex + b'"}' + b"\n"`.
   - Line framing (identical in every language): a line must end with exactly one byte
     0x0A; no 0x0A at end of file = torn line; any 0x0D byte = reject. Strip that one 0x0A,
     then match the suffix `,"entry_hash":"([0-9a-f]{64})"}` anchored at the absolute end
     (Python `\Z`, never `$`, which also matches before a newline; JavaScript `$` without
     the `m` flag). No re-serialization.
   - Verification: rebuild `body_bytes = line[:match.start()] + b"}"`, check
     `sha256(prev || body_bytes) == suffix hash`, then parse `body_bytes` (not the line) and
     require that it has no `entry_hash` key. Parsers keep the last duplicate key (checked:
     orjson does), so checking the parsed line would let a crafted duplicate pass.
     The Python verifier parses `body_bytes` with stdlib
     `json.loads(..., object_pairs_hook=reject_duplicate_keys, parse_constant=reject)`,
     which rejects duplicate keys and bare `NaN`/`Infinity` at any depth and keeps big
     integers exact (checked). Do not use `orjson.loads` here: it silently turns integers
     above 64 bits into floats (checked). Tier 2 must reject duplicate keys too, or record
     it as an open residual in THREAT_MODEL.md.
   - Verifier type checks: the parsed body must be a `dict`; the `$`-key rule is applied
     recursively to every dict inside dicts and lists.
   - Integers: the writer rejects any integer outside the signed 64-bit range
     [-2^63, 2^63-1] (same as PostgreSQL BIGINT). Verifiers reject such lines too.
     Verifiers must read integers exactly: Python `int`; TypeScript must not use plain
     `JSON.parse` numbers (they lose precision above 2^53-1 = 9,007,199,254,740,991;
     `monotonic_ns` passes that after about 104 days of uptime, checked by arithmetic).
     Tier 2 uses BigInt via a lossless parse; which method is decided and tested in Tier 2.
   - Non-finite floats encoded as `{"$nf": "NaN" | "+Inf" | "-Inf"}`. Writer: any key
     starting with `$`, at any depth (nested dicts, and dicts inside lists or tuples), is
     rejected (fail-closed).
   - Writer input errors (a `$` key, an integer outside the 64-bit range, which makes
     `orjson.dumps` raise `TypeError` (checked), or any other serialization error) are
     raised as `AuditWriteError` before anything is written. No raw `TypeError` or
     `JSONEncodeError` may escape `append`. `orjson` stays pinned in `requirements.txt`. Verifier: reject any object with a `$` key except exactly the one-key
     `{"$nf": ...}` form with one of those three values.
   - Torn or undecodable tail (JSON or UTF-8): raise `AuditWriteError`; the caller moves the
     breaker to TRIPPED with `AUDIT_WRITE_FAILED` in memory and does NOT try to log that
     transition to the broken file. Never auto-truncate or repair the log; a human inspects.
   - fsync the parent directory when the file is created (H2).
   - Tail read (D2): if file size > 0 and the last byte is not 0x0A, raise
     `AuditWriteError` first. Otherwise read backwards in chunks, growing the chunk when a
     record is longer than the buffer. Test: torn tail is never skipped; cost does not grow
     with file length.
   - Update `verify_chain`, CLI and `GOVERNANCE_POLICY.md` in the same change.
4. Fix D1 with a tolerance based on the real rounding error (a few ulps of `alpha*n`) and a
   large-n test. Done 2026-12-01 (see D1).
5. (DONE 2026-12-01: generator and test written in `docs/plans/gen_audit_v2_fixtures.py` and `docs/plans/test_audit_v2_golden.py`; verifier matches the manifest for all 11 files in a scratch dir; the owner generated `tests/fixtures/audit_v2/` and installed `tests/unit/test_audit_v2_golden.py` outside Claude Code, because `tests/fixtures/` is protected; overflowing-float fixtures added 2026-12-01, 13 files, see `docs/plans/task8.md`) Golden fixtures `tests/fixtures/audit_v2/*.jsonl` generated by the new `audit.py`:
   `-0.0`, `1e308`, `5e-324`; float NaN and the string "NaN" in the same file (both valid,
   must produce different records: `{"$nf":"NaN"}` vs `"NaN"`); a separate negative case
   where an event uses a `$` key (rejected at write time; the fixture is a hand-made line
   the verifier must reject); `TRIPPED -> HUMAN_ACK -> NORMAL`; a 1-byte edit; a torn last
   line; a CRLF line; a duplicate `entry_hash` key inside the body; a duplicate ordinary
   key nested two levels deep; a valid record whose `monotonic_ns` is above 2^53
   (expected ACCEPT, value preserved exactly); a hand-made line with an integer above
   2^63-1 (expected REJECT; the writer cannot produce it). Every fixture file states its
   expected verifier result (ACCEPT, or REJECT with the reason) in a manifest.
   These are the cross-language contract for Tier 2.
6. (DONE 2026-12-01, task 5: `governance/risk_cli.py`; see G1 and `docs/plans/task5.md`) Wire one real path through `engine.py` (G1). Exact path to be decided in
   THREAT_MODEL.md; it must be something that runs on every use, not a demo.
7. (DONE 2026-12-01, commit `0204069`; see G2 and runbook 05) Prevention for G2: in untrusted-agent / judge mode only (an explicit launcher flag,
   e.g. the existing `ZONE_B_PROJ` run copy), mount read-only everything `check.sh` runs
   or reads: `check.sh`, `build.sh`, `san.sh`, `alloc.sh`, `tests/`, `harness/`,
   `benchmarks/`, `infra/`, `governance/`, `requirements.txt`, `AGENTS.md`,
   `opencode.json`, `CLAUDE.md`, `.claude/`, `.git/`. A task that must change one of these
   (e.g. adding an audit-gate rule in `harness/`) names it explicitly when launched, and
   the judge still uses the pristine copy from the real repo (THREAT_MODEL T6). A test
   proves writes to the other paths fail. The owner's normal editing session is not
   affected.

## 3b. Open items (kept accurate; none is started)
- DONE 2026-12-02 (T12, T14): real write faults end to end. `test_audit_crash_kill.py` (SIGKILL, random and mid-record) and `test_risk_cli_real_write_faults.py` (kernel short write via `RLIMIT_FSIZE`; torn tail from a killed writer, through `risk_cli`): nothing served, TRIPPED, nothing written on a torn tail. Power loss and fsync-time EIO not injected.
- DONE 2026-12-02 (T4): Zone A launcher hides `$HOME` (tmpfs, only the vault, OpenCode dirs and `~/.gitconfig` come back) and clears the environment; `infra/test_zone_a_launcher.sh` (10 checks; A4b needs OpenCode), runbook 05 section 2.4. Owner re-run on WSL pending.
- DONE 2026-12-02 (task 9, `docs/plans/task9.md`): Stop hook counts an attempt only when the tree changed, hard cap 10 blocks, give-up shown via `systemMessage`, append-only log `~/.claude/stop_check.log`, state dir fixed (not `$TMPDIR`, review finding). Not verified: that `systemMessage` is displayed in a live session.
- Fixture for an overflowing float literal such as `1e999`: generator DONE 2026-12-01 (`float_overflow_literal`, `float_overflow_negative`; mutation `parse_float=float` goes red on exactly these two in a scratch copy, `docs/plans/task8.md`). Owner step DONE 2026-12-01: the 2 fixtures and the new manifest are in `tests/fixtures/audit_v2/` (13 files; the 11 old ones checked byte-identical with `cmp` before copying), count changed to 13 in both copies of the golden test.
- DONE 2026-12-01: `actions/checkout` pinned to `11d5960a326750d5838078e36cf38b85af677262` (`v4.4.0`, from `git ls-remote https://github.com/actions/checkout`) in `.github/workflows/check.yml`. Upgrading to a newer major is a separate task.
- Off-machine anchoring: DONE 2026-12-02 (`scripts/anchor_push.sh`, runbook 05 section 1.5, `tests/unit/test_anchor_push.py` 11 tests, 4 mutations red). The anchor file is copied to the public repo `quantart61-ux/paranoid-anchors` (ruleset: no deletion, no force push); a local anchor that is not a byte extension of the pushed copy, or is missing, is an ALERT (exit 3) and nothing is pushed. Task 11 (2026-12-01, `docs/plans/task11.md`): `risk_cli run/ack/rebaseline/rebind --anchor-push CLONE` runs the script after each anchor write (ALERT -> TRIPPED + exit 20; other failure or 60 s timeout -> `ANCHOR_PUSH_FAILED`, warning only), STATE binds the clone (key `anchor_push`), `tests/unit/test_risk_cli_anchor_push.py` 33 tests, 33 mutations red. Residual: lines written after the last push are only local (with `--anchor-push` the window is one write, if the push succeeds); a call without `--anchor-push` is refused only once STATE is bound to a clone (the key lives in STATE, same residual as task 7); the push is only as good as the network and the GitHub account; deleting the remote repo needs a token with `delete_repo` (the `gh` token has `repo`, `workflow`, `read:org` only).
- DONE (task 10, `docs/plans/task10.md`, owner decision option A): recovery after an anchor mismatch without a copy of the log: `risk_cli rebaseline ... --confirm-history-lost` (old log moved aside, never deleted; new log starts with a REBASELINE record; the anchor file gets a `rebaseline` line, the only line allowed to go back in seq; STATE stays TRIPPED, a normal `ack` follows). `verify --anchor` follows the chain of rebaselines and FAILS if a recorded old log is missing or its sha256 differs. Runbook 05 section 1.4.1.
- FIXED 2026-12-01 (task 7, `docs/plans/task7.md`): `risk_cli run`/`ack` without `--anchor` bypassed the anchor. Now STATE records the anchor's real path (key `anchor`, written in the same atomic save as the state); once bound, `run`/`ack` without `--anchor`, or with another real path, exit 2 with the bound path on stderr and write nothing. `verify` unchanged. `tests/unit/test_risk_cli_anchor_bound.py` (23 tests, 9 mutations red).
- New residual (task 7): the binding lives in STATE, so whoever can edit STATE can remove it: deleting the `anchor` key (shown: `run` without `--anchor` then exits 0 and the next save has no key), replacing STATE with a corrupt file, or deleting STATE (the log is then non-empty so the run is TRIPPED, but a later `ack` without `--anchor` saves an unbound STATE). Only the same user who can already delete log and anchor can do this (T11 residual above).
- DONE (task 10): `risk_cli rebind` moves a bound STATE to another anchor file (the log must match the LAST line for it in the new file; REBIND record in the log; anchor line in the new file). Runbook 05 section 1.4.2. Review fixes 2026-12-01: `rebind` now needs the OLD anchor readable, L passing the segment check against it and NEW a prefix of OLD (else exit 2, use `rebaseline`); a bound STATE with a missing anchor (or no line for L) is TRIPPED (`test_risk_cli_task10_review.py`). Residuals: deleting log + anchor + STATE together is still a fresh start (off-machine anchoring, next task); the older lines of an old segment are not compared with the old log by `verify`; no test of fsync of the rename; the task adds about 240 lines in `governance/` (and about 790 test lines), above the 100-line split limit of CLAUDE.md section 5 (the owner gave it as one task).

## 4. Tier 2 (`audit-control-plane`, TypeScript) - starts only after step 5

Order: `packages/domain` (HashChainVerifier, BreakerStateMachine, NonFinite value object),
tested with Vitest directly on the step 5 golden fixtures -> `packages/application`
-> `apps/api` -> `apps/worker`, `apps/web`, Docker.
Contract rules:
- Ingest accepts raw `application/x-ndjson`; store each line as `raw_line` bytes. Never
  verify from parsed-and-re-serialized JSON.
- Tier 2 is a ledger for recovery approvals. Approving there does NOT unlock the Tier 1
  breaker; `HUMAN_ACK` is applied manually on Tier 1. The UI must say so.

## 5. Out of scope for v3.x (do not add without the owner's explicit request)
Shared-memory IPC (`shm_open`, HugePages, `mlock`), SPSC ring buffers, `alignas(128)`,
Dual-Lane EventBus, OrderLifecycleFSM, state reconciler, compiled-AI rule engine, binary
shield / Cython packaging, signed `.so` export from Zone A, multi-agent PR review, OPA/Rego,
AI DLP, `.mdc` stratified rules and handshake protocols (CLAUDE.md + permissions + hooks
replace them), scores 0-100, SARIF.
