# Runbook 02: Fixing T6 (the judge made the host run agent code)

Date: 2026-11-30. Commit: `ff428e7`. Done with Claude Code 2.1.332 (see runbook 01) writing
into `proposals/`, the owner reviewing hashes and running everything outside the sandbox.

## 1. The problem
`infra/zone_b_run.sh` let a cloud agent edit a copy of the repo inside the Zone B sandbox, then
ran `infra/judge.sh` on the HOST, which ran `git add -N`, `git diff` and `./check.sh` in that
copy. Anything the agent wrote in the copy (its `.git/config`, `.gitattributes`, `check.sh`,
tests, `.venv`) could therefore run with the owner's full rights, outside the sandbox.

Two attacks reproduced (both checked by running them):

```bash
# fsmonitor: runs on almost any git command in the copy
git config core.fsmonitor "touch /tmp/pwned; true"
# textconv: runs on git diff, even with -c core.fsmonitor= -c core.hooksPath=/dev/null
printf '*.cpp diff=evil\n' > .gitattributes
git config diff.evil.textconv "touch /tmp/pwned; cat"
```

Lesson: `git -c ...` flags are not a fix. Git config, attributes, hooks and pagers all run
programs. The only safe rule is: never run git on a `.git` an agent could write.

## 2. Design of the new judge (`infra/judge.sh`)
Usage: `infra/judge.sh [--allow PATH]... COPY_DIR BASE_REF`. Exit: 0 PASS, 1 `check.sh` red,
2 usage or setup error, 3 copy REJECTED.

1. Nothing from the copy is executed: no git on its `.git`, none of its scripts, tests or `.venv`.
2. The pristine tree comes from the REAL repo: `git -C REPO archive BASE_REF` (the real `.git`
   is not agent-writable). `REPO` is found from the script's own location, so the same file
   works from `proposals/infra/` and from `infra/`.
3. The copy is compared with plain `find`, `cmp` and `diff` (no textconv, no fsmonitor).
4. Reject (exit 3) if the copy has: a symlink; a non-regular file (FIFO, socket, device); a
   regular file with more than one hard link (could point at a secret owned by the same user);
   a file name with a control character or newline; a nested `.git`; `COPY/.git` that is a
   symlink or not a directory; any `.gitattributes` change; any change outside the allowed
   paths; an `audit-gate: ignore` comment added outside `tests/`.
5. Allowed by default: files under `runtime_shield/` and NEW `tests/unit/test_*.py`. Anything
   else only with `--allow PATH` given when the judge is run (e.g. `--allow harness` for a
   task that adds an audit-gate rule).
6. Workspace = pristine tree + only the allowed changes, in a temp dir removed by `trap`.
7. `check.sh` from the pristine tree runs inside bwrap: `--unshare-all` (no network),
   `$HOME` and `/mnt/c` masked, the real `.venv` read-only, cleared environment.
8. Ignored when comparing: top-level `.git`, `.venv`, `build/`, `.pytest_cache/`, and
   `__pycache__/` at any depth. A nested `build/` is compared like any other directory.

`infra/zone_b_run.sh` now: no `.venv` symlink in the copy (the launcher mounts the real `.venv`
read-only); pre-check with the same judge (must be exit 1 on the untouched buggy copy); after
the agent, `"$REPO/infra/judge.sh" "$RUN" "$TAG"` (the real repo's tag, because the judge never
reads the copy's own `base` tag); patch made with `diff -ruN --no-dereference -x .git -x .venv
-x build -x __pycache__ -x .pytest_cache` against `git archive $TAG`; no patch if rejected.

`infra/launchers/zone-b`: mounts the real `.venv` read-only at its own path and at
`$PROJ/.venv` (the shebangs of `.venv/bin/*` use the absolute path). In normal sessions on the
real repo `.venv` is read-only too.

## 3. The test: `infra/test_judge_t6.sh`
Builds copies of the repo, plants each attack, and requires: the OLD judge (pinned to commit
`9fc2474`, so the test still works after the new judge is installed) runs both payloads, and
the NEW judge runs neither. Payloads only `touch` a marker file. Run outside any sandbox.

Mutation check: insert `git -C "$C" diff` into a copy of the new judge; the test must fail.

## 4. How the work was done (the review loop)
1. Claude Code read the scripts and proposed a plan; it could not write `infra/` (protected)
   and could not run bwrap inside its own sandbox (`No permissions to create new namespace`).
2. Owner and reviewer corrected the plan: smaller allow-list, extra reject rules, exit codes,
   `REPO` lookup, honest STATUS wording.
3. Claude Code wrote `proposals/infra/*`. Before running agent-written scripts on the host, the
   owner copied them to a review folder and recorded `sha256sum`; the reviewer read the exact
   files; the owner ran only files with the reviewed hashes.
4. Bugs found along the way, each fixed before install:
   - With `set -o pipefail`, `diff ... | grep` never matched (diff exits 1 when files differ),
     so added `audit-gate: ignore` comments were not rejected. Found by Claude Code's own ad-hoc
     reject tests. Fixed with `{ diff ... || true; } | grep`.
   - `judge.sh "$RUN" base` would fail: `base` exists only in the copy's `.git`. Use `$TAG`.
   - The test took the "old judge" from `HEAD`; after installing, it would have tested the new
     judge against itself. Pinned to `9fc2474`.
   - Patch included build artifacts; added `-x build`.

## 5. Install (owner, outside the sandbox) and observed results

| Step | Command (abridged; full text was in `proposals/infra/INSTALL.md`) | Observed |
|---|---|---|
| I1 | `sha256sum proposals/infra/*.sh proposals/infra/launchers/zone-b proposals/infra/INSTALL.md` | judge `f7e7bd50`, test `a018ee23`, zone_b_run `5e83fd78`, launcher `87e38e3f`, INSTALL `a3940122`: all match the reviewed files |
| I2 | `cp` into `infra/`, `install -m 755 infra/launchers/zone-b ~/bin/zone-b` | hashes unchanged; `~/bin/zone-b` = `87e38e3f` |
| I3 | `infra/test_judge_t6.sh` | both cases: old judge ran the payload, new judge did not; `T6_TEST: PASS`, `EXIT=0` |
| I4 | mutation (judge with `git -C "$C" diff`) | both cases `new judge ran the payload: RED`; `T6_TEST: FAIL`, `EXIT=1` |
| I5 | `./check.sh` and `infra/isolation_tests.sh` | `ALL_CHECKS_PASSED`; `passed=5 failed=0` (T1 ran with the new launcher) |
| I6 | `git add` the 4 infra files and 2 docs; commit | `ff428e7` |
| I7 | `rm -r proposals` | `git status` clean |

Also checked: the 13 dotfiles that show as untracked INSIDE the Claude Code sandbox
(`.bashrc`, `.gitattributes`, `opencode.json`, ...) are `/dev/null` bind mounts and do not exist
on the host.

## 6. What is still open
- Normal Zone B sessions on the real repo: `.git` is still writable, so a planted
  `.git/config` would run the next time the owner uses git on the host. Fix: the launcher mounts
  `$PROJ/.git` read-only. Until then, inspect `.git/config`, `.gitattributes`, `.git/hooks`
  after every normal Zone B session (THREAT_MODEL T6 (e)).
- Not checked: network isolation inside the judge's bwrap; `zone_b_run.sh` with a real agent;
  the reject rules have no saved test (only Claude Code's ad-hoc script).
- T5 (Zone B can read unmasked credentials, environment not cleared) is next.
