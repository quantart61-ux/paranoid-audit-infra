# Runbook 03: Level-2 work with Claude Code, Zone hardening (T3, T5, T6), audit log v2

Date: 2026-12-01. Commits: `ac860e5` (D1), `7b73f50` (zones), `541e7cf` (check.sh),
`da080c9` (audit v2). Claude Code 2.1.326 (apt) with `DISABLE_UPDATES=1`.

## 1. Level-2 mode: what changed in how we work
Level 1 (day 1): the owner approved every command and ran security tests outside.
Level 2 (day 2): for code-only tasks the owner approves the plan once and reads the final
diff; Claude Code edits and runs tests by itself; the Stop hook keeps it working while
`./check.sh` is red.

Setup inside Claude Code:
1. `/sandbox`: Mode `1. Sandbox commands, with auto-allow`; Overrides `Strict sandbox mode`.
2. Shift+Tab until the status line shows `accept edits on` (not `plan`, not `auto`).
3. `/model`: Sonnet for long autonomous tasks (uses less of the plan's limit than Opus).
4. `/clear` before each new task.

What stays manual by design: anything in `infra/`, `.claude/`, `check.sh`, existing tests or
fixtures (protected), anything that needs bwrap (cannot nest inside Claude Code's sandbox),
commits (Claude Code's sandbox makes `.git` read-only), and pushes.

## 2. D1 (`var_es` tolerance), the first level-2 task
- Plan approved once; one deviation (ulp at `raw` instead of `nearest`) was disclosed and
  justified with a 15,802-case emulation; extra test near powers of two.
- New tests red first (2 failed), mutations (old `1e-9*n`, zero tolerance, always `ceil`) caught.
- Tests 124 -> 138. Commit `ac860e5`.

## 3. Proving the Stop hook's red branch
The task asked Claude Code to stop while tests were red. It reported "the hook did not block".
That self-report was wrong. Evidence from `claude --debug` (log in `~/.claude/debug/`):

```
05:16:25 Hooks: Stop [... stop_check.sh] finished with status 2  (attempt 1/3)
05:16:35 ... status 2 (attempt 2/3)
05:16:41 ... status 2 (attempt 3/3)
05:16:43 ... status 0  "still RED after 3 attempts. Stopping. The task is NOT done"
```

Because the task said "do not fix yet", Claude asked to stop again each time; the 3 attempts
were used in 18 seconds and the counter file was deleted on give-up, so no trace was left in
`/tmp`. Lessons: an agent's report about its own controls is not evidence; read the debug
log. Known weaknesses of the hook (open): attempts burn fast when nothing changes, the
give-up message is not shown to the user, and no persistent log of hook runs.

Also seen later: the hook compares tests with `origin/main`, so an owner-approved change to an
existing test keeps it red until that change is committed AND pushed. Claude Code handled it
correctly: it did not revert the owner's patch and did not look for a way around.

## 4. Zone B launcher (T5, T6 rest): `infra/launchers/zone-b`
`$HOME` is a tmpfs; only the OpenCode dirs (and `~/.gitconfig`, read-only) are bound back;
`--clearenv` with an allow-list; private `/tmp` and `/dev/shm`; the project's `.git`, the real
`.venv` and `~/.opencode/bin` are read-only. Test: `infra/test_zone_b_launcher.sh [LAUNCHER]`.

| Launcher | Result |
|---|---|
| old | FAIL L1 (caller secrets reach env), L2 (home paths visible), L3 (`.git/config` writable), L3b (`.git/hooks` writable), L7 (OpenCode binary writable); 7 PASS |
| new | 12/12 PASS |

`infra/isolation_tests.sh` T1 had to change: the vault is now absent in Zone B, not an empty
directory. New T1 passes if the vault, `~/.ssh` and `/mnt/c` are absent or empty.

## 5. Zone A bridge (T3): `infra/launchers/ollama-bridge`
A Python (stdlib only) Unix-socket proxy started by `zone-a` from `~/bin` (not from the repo,
so a Zone B agent editing the repo cannot change it). Allow-list: `GET /api/tags`,
`/api/version`, `/v1/models`; `POST /api/chat`, `/api/generate`, `/v1/chat/completions`.
Rejects `..`, `//`, `%`, `?`, `#`, `\` in the path, chunked bodies, bodies over 4 MiB, and any
`model` not listed by `/api/tags`. Log: `~/.local/state/ollama-bridge.log`.

Test: `infra/test_ollama_bridge.sh` (12 probes; `--socat` runs the old plain socat as a mutation).
- Against a fake Ollama on the reviewer's machine: 12/12, and the fake received only the one
  allowed request.
- On the owner's machine with real Ollama and `qwen3.5:9b`: 12/12 PASS.
- Surprise: the first `--socat` run "passed" probes it should have failed, because curl sent
  `Host: x` and Ollama itself rejects non-local Host headers (DNS rebinding protection). The
  test now uses `http://127.0.0.1:11434/...`. The rerun with the fix was not seen by the reviewer.
- Mistake: the bridge is Python but `check.sh` ran `bash -n` on every launcher, so `check.sh`
  went red after commit `7b73f50` (the install chain did not run `check.sh`). Claude Code found
  it at the start of the next task and stopped. Fixed in `541e7cf` (syntax check by shebang).

## 6. Audit log v2 (D2, D3, D4, H1, H2), autonomous run
Claude Code ran steps 1-7 without waiting, recording evidence per step in
`docs/plans/audit_v2.md`. It stopped three times, each time correctly:
- STOP 1: baseline `./check.sh` red (the `bash -n` problem above).
- STOP 2: it could not commit; Claude Code's sandbox blocks all writes to `.git`. Decision:
  no per-step commits; the owner commits once at the end.
- STOP 3: golden fixtures need `tests/fixtures/` (protected). Not done yet.

Changing the NaN encoding broke 3 existing tests by design. The owner granted a narrow
exception; because `guard_paths` blocks edits to existing tests regardless of words, Claude
Code wrote `docs/plans/step7_tests.patch` and `step7_benchmark.patch`, which the owner applied
with `git apply --check` then `git apply`.

Reviewer findings on the new `governance/audit.py`, fixed before commit, each with a red test
and a mutation: F1 short `os.write` now fails closed; F2 `head()` takes `LOCK_SH`; F3 keys that
collide after `str(k)` are rejected; F4 v1 logs cannot be appended (documented). Engine check:
after `AuditWriteError` it only changes the in-memory breaker (test counts `append` calls).

Result: 279 tests, `ALL_CHECKS_PASSED`, commit `da080c9`, pushed.

## 7. Workflow lessons
- Files written to `C:\` from the reviewer side were sometimes stale when re-uploaded under the
  same name; always compare `sha256sum` before running anything, and use new names.
- Text pasted into the wrong window (chat vs Claude Code vs terminal) cost the most time.
- The chain `test && test && git add && git commit` is the safety net: it refused to commit
  when T1 failed, which is exactly what it is for. It must include `./check.sh`.

## 8. Open after day 2
- Golden fixtures (plan step 5): needs an owner-run generator because `tests/fixtures/` is protected.
- `Engine.acknowledge()` after a write failure logs `HUMAN_ACK` without a record of the failure.
- Surviving mutation: removing the "already TRIPPED" short-circuit in `evaluate` is not caught.
- Wire breaker + audit into a real path (G1); judge-mode read-only mounts (plan step 7);
  automatic head anchoring (T11).
- Stop hook weaknesses (section 3).
