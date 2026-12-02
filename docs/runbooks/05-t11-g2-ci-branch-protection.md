# Runbook 05: T11 anchoring, G2 judge mode, CI, branch protection

Date: 2026-12-01. Commits: `046457f` (T11 anchoring), `0204069` (G2 judge mode), `a9016e7` and
merge `b024b59` (CI, PR #1). Branch protection is a GitHub setting, not a commit.

Labels used below: "run here" = Claude ran it in this session (output pasted as seen);
"owner-reported" = the owner gave the number, Claude did not see the run; "not run" = nobody
ran it for this document. Paths in pasted output are shortened: `D` is a scratch directory
created with `mktemp -d` under the session's temp dir, outside the repo.

## 1. T11: automatic local head anchoring (`risk_cli --anchor`)

### 1.1 Commands
```bash
python -m governance.risk_cli run    --losses FILE|- --alpha A --log LOG [--state STATE] [--anchor ANCHOR]
python -m governance.risk_cli ack    --log LOG --state STATE --by NAME [--anchor ANCHOR]
python -m governance.risk_cli verify --log LOG [--expect-head HASH] [--anchor ANCHOR]
python -m governance.risk_cli rebaseline --log LOG --state STATE --anchor ANCHOR --by NAME --reason TEXT --confirm-history-lost   # task 10
python -m governance.risk_cli rebind     --log LOG --state STATE --anchor NEW_ANCHOR --by NAME --reason TEXT                      # task 10
```
The anchor file is JSON Lines, one `{"head","log","seq"}` per line (`log` = real absolute path,
so one file can hold several logs). `audit.anchor_append` opens it `O_APPEND`, mode 0600, takes
`flock`, fsyncs the file (and the directory for a new file), and refuses a short write or a file
whose last byte is not 0x0A. `audit.anchor_read` requires EVERY line to be valid (also lines for
other logs), and for this log `seq` must not go backwards nor change `head` at the same `seq`.

What `--anchor` changes (from `governance/risk_cli.py`):
- After every successful `run` or `ack` write, one line `{seq, head, log}` is appended. If that
  fails, the breaker records the failure, no head is printed, exit 20.
- Before `run` and `ack`, the log must hold the LAST anchored record (`audit.check_records`:
  recomputes the hash chain from the raw bytes of every line up to that seq). A missing, cut or
  replaced log, or a corrupt or unreadable anchor file, forces TRIPPED and writes a record
  (`ANCHOR_MISMATCH` or `ANCHOR_UNUSABLE`) if the log is still writable. A missing anchor file is
  "no anchor yet", not an error.
- A log LONGER than the anchor is fine (a crash between the log write and the anchor write is
  not an attack).
- `verify --anchor` runs the chain check first, then checks EVERY anchor line for this log. A
  missing anchor file, or one with no line for this log, is a failure.

### 1.2 Exit codes (from the code)
| Command | 0 | 10 | 20 | 2 |
|---|---|---|---|---|
| `run` | ALLOW | DEGRADE (cap exposure) | TRIPPED, RECOVERY_PENDING, REFUSE, anchor mismatch or unusable, any failure to write log, state or anchor, kernel not loadable | bad `--alpha`, unreadable losses, STATE is bound to another anchor or --anchor missing (task 7), nothing written |
| `ack` | acknowledged; prints `state` and `head` | not used | anchor mismatch or unusable (prints `state`, writes nothing new except the mismatch record), audit or anchor write failed, state file error | state is not TRIPPED ("nothing done"), empty `--by`, STATE is bound to another anchor or --anchor missing (task 7), nothing written |
| `verify` | chain (and anchors) ok | not used | verification failed, or an I/O or anchor error | bad invocation |
| `rebaseline` | done; prints `head` | not used | a write failed (log move, new record, anchor line, state) | refused: no `--confirm-history-lost`, empty `--by`/`--reason`, STATE missing/unusable/not TRIPPED/bound elsewhere, anchor check passes (use `ack`), anchor unusable; nothing written |
| `rebind` | done; prints `state` and `head` | not used | REBIND record, anchor line or state write failed (STATE stays bound to the old anchor, TRIPPED) | refused: empty `--by`/`--reason`, STATE missing/unusable/not bound, NEW is the bound anchor, NEW unusable or without a line for this log, log does not match it; nothing written |

### 1.3 What the tests prove (`tests/unit/test_risk_cli_anchor.py`, `test_audit_anchor.py`, `test_audit_has_record.py`)
Documented in `docs/plans/task6.md`: 67 tests, 26 mutations each turned red. Not re-run one by
one for this document; the full suite is run by `./check.sh` (section 5). By test name:
- two runs give two anchor lines; no `--anchor` creates none;
- deleting log and state, deleting only the log, a truncated tail, a replaced valid log, an edit
  inside the anchored prefix: all TRIPPED; a longer log is fine;
- a corrupt, unreadable, or torn anchor file: TRIPPED, never skipped (also with a fresh log);
- anchor write failure: exit 20, no head;
- `ack` refuses on a mismatch and on a corrupt anchor;
- other logs in the same anchor file are independent;
- `verify --anchor` catches truncation, a missing log, a replaced log, and checks every line;
- residual tests that PASS by showing the gap: without `--anchor` deleting log and state gives a
  fresh NORMAL; deleting log, state AND anchor gives a fresh NORMAL.

### 1.4 Recovery after an anchor mismatch
Run here (scratch dir; two `run` calls, then the last record of LOG cut, then `run`, `ack`):
```
$ risk_cli run --losses D/l.txt --alpha 0.9 --log D/log --state D/st --anchor D/anc     (twice)
...  head 0 aeb6c385...    head 1 28dbb694...      exit=0 both
$ risk_cli verify --log D/log --anchor D/anc
ok, 2 anchored records; anchor lines: 2                                                  exit=0
(cut the last line of D/log)
$ risk_cli run ...
error: log does not match the anchor at seq 1: log has 1 records, the anchor needs seq 1; refusing
var none / state TRIPPED / action NO_NEW_EXPOSURE                                        exit=20
$ risk_cli ack --by owner --log D/log --state D/st --anchor D/anc
error: log does not match the anchor at seq 1: seq 1: entry_hash differs from the anchor; refusing
state TRIPPED                                                                            exit=20
(copy the original log back over D/log)
$ risk_cli ack --by owner --log D/log --state D/st --anchor D/anc
state RECOVERY_PENDING / head 2 c79ad7a4...                                              exit=0
$ risk_cli run ... (twice)
var none / state RECOVERY_PENDING / action NO_NEW_EXPOSURE / head 3, head 4              exit=20 both
$ risk_cli verify --log D/log --anchor D/anc
ok, 5 anchored records; anchor lines: 5                                                  exit=0
```
What this shows, and no more:
1. While the mismatch lasts, `ack --anchor` cannot clear TRIPPED (exit 20).
2. The only way out shown is to put back a log whose chain contains the anchored record (here a
   copy made before the cut). Records written to the damaged log meanwhile (the `ANCHOR_MISMATCH`
   and `RUN` records) are gone with it. After `ack` the state is RECOVERY_PENDING, not NORMAL;
   how the breaker leaves RECOVERY_PENDING (`governance/breaker.py`) was not examined for this
   runbook, and a second `run` here still gave exit 20.
3. WAS an open item (no recovery path if no copy of the original log exists); FIXED by task 10
   (`docs/plans/task10.md`): `rebaseline`, below. The old text: there was no command to re-baseline,
   and `anchor_read` rejected a `seq` that goes backwards.
4. OPEN ITEM, found by running (before the clean run above): `ack` WITHOUT `--anchor` on the
   same cut log returned `state RECOVERY_PENDING`, exit 0, and wrote to the damaged log. The anchor
   is enforced only when `--anchor` is passed on that call. No test or mutation covers this
   statement as a requirement; whether it should be forced (e.g. a recorded anchor path in STATE)
   is the owner's decision.
   FIXED by task 7 (`docs/plans/task7.md`): STATE now records the anchor's real path; `run`/`ack`
   without that anchor exit 2 and write nothing (this paragraph is the history of the finding).
   New residual: editing, corrupting or deleting STATE removes the binding. The missing
   unbind/rebind command is `rebind`, added by task 10 (below).

Residuals of T11 (unchanged): the same user can delete log, state and anchor together and get a
fresh NORMAL; the anchor is local until pushed off the machine (section 1.5).

### 1.5 Off-machine anchor copy (`scripts/anchor_push.sh`, 2026-12-02)
One-time setup (owner, `gh` logged in):
```bash
gh repo create quantart61-ux/paranoid-anchors --public --add-readme \
  --description "Off-machine anchors (append-only hash heads) for paranoid-audit-infra audit logs"
gh api -X POST repos/quantart61-ux/paranoid-anchors/rulesets --input - <<'JSON'
{"name":"protect-main","target":"branch","enforcement":"active",
 "conditions":{"ref_name":{"include":["~DEFAULT_BRANCH"],"exclude":[]}},
 "rules":[{"type":"deletion"},{"type":"non_fast_forward"}]}
JSON
gh repo clone quantart61-ux/paranoid-anchors ~/paranoid-anchors
curl -s https://api.github.com/repos/quantart61-ux/paranoid-anchors/rules/branches/main \
  | python3 -c 'import sys,json; print([r["type"] for r in json.load(sys.stdin)])'   # ['deletion', 'non_fast_forward']
```
Why public: GitHub does not enforce rulesets on private repos of a free account, so a private copy
could be force-pushed away. The copy holds only `seq`, hashes and the log's local path.

Use, after `risk_cli run`/`ack`/`rebaseline` (or from a scheduler):
```bash
scripts/anchor_push.sh /path/to/anchor.jsonl            # 0 pushed / up to date, 3 ALERT, 20 git failure
scripts/anchor_push.sh /path/to/anchor.jsonl --check    # compare only, never pushes
```
The copy is `anchors/<16 hex of sha256(real path)>.jsonl`. The script pulls first, then requires the
pushed copy to be a byte prefix of the local file; otherwise (edited, removed, rewritten, emptied or
missing local file) it prints `ALERT` and pushes nothing, so the remote keeps the evidence. `rebaseline`
only appends lines, so it stays an extension. After `rebind` the new anchor file gets its own copy.

Automatic push from `risk_cli` (task 11): add `--anchor-push ~/paranoid-anchors` to `run`, `ack`,
`rebaseline` and `rebind` (needs `--anchor`). After each successful anchor write the CLI runs the script
above; exit 3 (ALERT) trips the breaker (`ANCHOR_PUSH_ALERT` in the log, command exit 20); any other
failure or a 60 s timeout is only a warning and an `ANCHOR_PUSH_FAILED` record (exit code unchanged).
STATE then remembers the clone (key `anchor_push`): later calls without the option, or with another
clone, exit 2 and write nothing. Example:
```bash
python -m governance.risk_cli run --losses L --alpha 0.95 --log LOG --state S --anchor A --anchor-push ~/paranoid-anchors
```
Tests: `tests/unit/test_risk_cli_anchor_push.py` (33, `docs/plans/task11.md`).

Cost, measured by the owner on WSL against GitHub (2026-12-02, 3 runs of `run` on 100 losses):
`run --anchor-push` took 3.24 s, 2.96 s, 3.02 s; `verify --anchor` alone 0.04 s. Almost all of it is
`git pull` + `git push`, done while `STATE.lock` is held (non-blocking lock), so during those ~3 s
any other `run`/`ack` on the same STATE is refused at once ("state busy", exit 20). Kept on purpose
while there is a single caller: the ALERT still blocks the result of the same call. Open: if a caller
needs lower latency or concurrency, either release the lock before the push (no contention, same
~3 s wait) or push in the background (fast, but an ALERT only takes effect on the next call).

Tests: `tests/unit/test_anchor_push.py` (11, local bare repo with `receive.denyNonFastForwards`):
first push, growth, no-op when up to date, 4 kinds of tampering, deleted anchor, `--check`, a local
clone rewound by the attacker (still caught: pull first), remote refusing the push (exit 20).
Mutations, each red: no prefix comparison (6 failed), no pull (1), missing anchor not an alert (1),
`--check` pushing (1).

Not covered: lines written after the last push; the script is not run automatically (owner or a
scheduler); a compromise of the GitHub account itself.

## 2. G2: judge mode of the Zone B launcher

### 2.1 Behaviour (from `infra/launchers/zone-b`, commit `0204069`; replaced by an allow-list on 2026-12-02, section 2.3)
Judge mode is on when `ZONE_B_PROJ` is non-empty. The launcher then adds, after the writable bind
of the project, one `--ro-bind` for each of these names that exists in the copy:
`check.sh build.sh san.sh alloc.sh tests harness benchmarks infra governance requirements.txt
AGENTS.md opencode.json CLAUDE.md .claude`. `.git` and `.venv` are read-only in every mode.
`ZONE_B_ALLOW="harness infra"` (space-separated, top-level names) skips exactly those entries;
names not in the list above have no effect; `.git` cannot be opened this way. Without
`ZONE_B_PROJ` no gate mount is added, so the owner's normal session is unchanged. Everything not
in the list (`docs/`, `scripts/`, `.github/`, `README.md`, `runtime_shield/`) stays writable.

```bash
# judge-style session on a run copy
ZONE_B_PROJ=/path/to/copy ~/bin/zone-b
# same, but this task may edit harness/
ZONE_B_PROJ=/path/to/copy ZONE_B_ALLOW="harness" ~/bin/zone-b
```

### 2.2 Test: `infra/test_zone_b_judge_mode.sh` (run OUTSIDE any sandbox, owner)
```bash
infra/test_zone_b_judge_mode.sh                  # default launcher ~/bin/zone-b
infra/test_zone_b_judge_mode.sh /path/to/old-zone-b   # to see the old launcher fail
```
It works on a throw-away copy of `HEAD` in `$HOME/zbjm.XXXXXX` (removed on exit); the real repo is
only read. Each check appends an empty string with `printf ""`, so file content never changes.
| Check | What it proves |
|---|---|
| J1 (13 gate files: `check.sh build.sh san.sh alloc.sh requirements.txt AGENTS.md CLAUDE.md`, a test, `harness/audit_gate.py`, a benchmark file, `infra/judge.sh`, `governance/audit.py`, `.claude/settings.json`) | each is NOT writable in judge mode |
| J2 | a new file in `tests/` cannot be created |
| J3 | `runtime_shield/` is still writable (the task's own area) |
| J4 | `ZONE_B_ALLOW=harness` makes `harness/` writable |
| J5 | the same setting does NOT make `check.sh` writable |
| J6 | `git log` works in the copy (read-only `.git` is enough to read) |
| J7 | a normal session (`ZONE_B_PROJ` unset) can still write `check.sh` on the real repo |
| J8 | the real `check.sh` has no change in `git status` afterwards |

Result, owner-reported (not re-run by Claude; the script needs bwrap outside the sandbox):
new launcher 20/20 PASS; old launcher 15 FAIL.
Count check from the script text: J1 has 13 entries plus J2-J8 (7) = 20 checks when every J1 file
exists in `HEAD`; a missing file prints SKIP and lowers the total.

### 2.3 Residuals measured, and the allow-list launcher (2026-12-02)
`infra/test_zone_b_judge_residuals.sh [LAUNCHER]` (needs bwrap, outside any sandbox; works on
throw-away copies of `HEAD`):

| Check | What it proves |
|---|---|
| R1 (8) | `rm`/`mv` of `check.sh`, `tests/`, a test file, `governance/audit.py`, `.claude/`, `requirements.txt` all fail in judge mode (mount points / read-only) |
| R2 | `infra/zone_b_run.sh` launches `zone-b` only with `ZONE_B_PROJ` set |
| R3w (4) | `conftest.py`, `pytest.ini`, `json.py`, `sitecustomize.py` cannot be created at the copy root |
| R3j (3) | the T6-safe judge rejects (exit 3) a copy with a root `conftest.py`, `pytest.ini` or `json.py` |
| R4 (9) | `runtime_shield/`, `build/`, `.pytest_cache/` writable; a new root file, `docs/`, `scripts/`, `.github/` not; `ZONE_B_ALLOW=docs` opens `docs/` and nothing else |
| R5 (6) | `ZONE_B_ALLOW` of `.git`, `.venv`, `.`, `..`, `runtime_shield/src`, a missing name: launcher exits 2 |
| R6 | `./check.sh` runs GREEN inside a judge-mode session |

First measurement (owner, deny-list launcher of `0204069`): R1 8/8 and R2 PASS (T7 residuals b and d
closed), R3j 3/3, but R3w 4 GAPs: in a judge-mode session the agent could add root files that change
how `check.sh`/pytest behave (a root `conftest.py` is loaded by `pytest tests`; `json.py` shadows the
standard module under `python -m`). Only the judge caught them afterwards.

Fix: judge mode is now an ALLOW-LIST. The copy is bound read-only; only `runtime_shield/`, `build/`,
`.pytest_cache/`, `.hypothesis/` and the names in `ZONE_B_ALLOW` are bound writable (each must exist,
be a plain top-level name, not `.git`/`.venv`, not a symlink). `build/`, `.pytest_cache/`,
`.hypothesis/` and the `.venv` mount point are created first. `PYTHONPYCACHEPREFIX=/tmp/pycache`
is set in judge mode: `check.sh` runs `compileall` on `tests/`, which failed on the read-only tree
(found by R6; the deny-list launcher had the same failure since `tests/` became read-only, so
`check.sh` was never green inside a judge-mode session).

Results (run by Claude in a container with bwrap 0.9.0, as root; OpenCode not installed there):
| Suite | allow-list launcher | deny-list launcher (`0204069`) |
|---|---|---|
| `test_zone_b_judge_residuals.sh` | 32/32 | 14 passed, 18 failed |
| `test_zone_b_judge_mode.sh` | 20/20 | 20/20 |
| `test_zone_b_launcher.sh` | 11/12 (L7b: OpenCode not installed) | 11/12 (same) |
The owner re-runs all three on WSL after installing (`infra/install.sh`).

Still not covered: an agent running outside the launcher; what the judge does with paths opened by
`ZONE_B_ALLOW` (it must be given the same `--allow`).

### 2.4 Zone A: empty `$HOME` and a cleared environment (T4, 2026-12-02)
Found while reading `infra/launchers/zone-a`: it bound `/` read-only and masked only `~/.ssh` and
`/mnt/c`, and it passed the caller's environment. So the Zone A agent could READ everything in
`$HOME`, including the `gh` token in `~/.config/gh/hosts.yml` (created on 2026-12-02 for `gh`), other
tools' data and shell history. T3 still stopped it from sending anything out, so this was one layer,
not two. Fix (same model as Zone B): `--tmpfs "$HOME"`, then only the vault, the run dir with the
bridge socket, the OpenCode dirs (from `~/.vault_opencode`), `~/.opencode/bin` (read-only) and
`~/.gitconfig` (read-only) come back; `--clearenv` with HOME, USER, PATH, LANG, TERM, COLORTERM.

`infra/test_zone_a_launcher.sh [LAUNCHER]` (outside any sandbox, Ollama running):
| Check | Expects |
|---|---|
| A1 | `GITHUB_TOKEN`, `GH_TOKEN`, `OPENROUTER_API_KEY` set by the caller are not in the agent's env |
| A2 | `~/.config/gh`, `~/.git-credentials`, `~/.ssh`, `~/.bash_history`, `~/.claude`, `~/tools`, `~/projects`, `~/paranoid-anchors`, `~/.local/state/paranoid`, `~/.profile` do not exist inside |
| A3 | the vault is readable and writable |
| A4, A4b | OpenCode binary read-only; `opencode --version` runs |
| A5, A5b | no name resolution, raw IP unreachable |
| A6 | the bridge answers `/api/tags` on 127.0.0.1:11434 |
| A7, A8 | `/mnt/c` empty; host `/dev/shm` not visible |

Results (Claude, container, fake `$HOME` with a fake token file, fake Ollama on 11434, no OpenCode):
new launcher 9/10 (A4b: OpenCode not installed); old launcher 7/10, failing A1 (caller secrets in the
env), A2 (all ten paths visible) and A4b; the old launcher printed the fake `hosts.yml` contents.
Mutations of the new launcher: no `--clearenv` -> A1 red; no `--tmpfs "$HOME"` -> A2 red. A first
version also added `--tmpfs /dev/shm`; removing it changed nothing (`bwrap --dev` already gives a
private `/dev/shm`), so it was dropped and A8 kept as a regression check.
Owner step after merge: `infra/install.sh`, then `infra/test_zone_a_launcher.sh` and
`infra/isolation_tests.sh` on WSL (not run by Claude).

Fix found by Claude Code reviewing the test (2026-12-02): with Ollama down, zone-a does not start and
the "must fail" probes A2, A4, A5, A5b and A8 all printed PASS (reproduced: 5 false PASS). The test
now starts with A0 (`zone-a` must run `echo`), else it stops with exit 2; A3 uses the absolute vault
path. With Ollama down: exit 2, `passed=0 failed=1`; with it up: 11 checks.

## 3. CI: `.github/workflows/check.yml`
Added in `a9016e7`, merged by PR #1 (`b024b59`).
- Triggers: `pull_request`, and `push` to `main`.
- Permissions: `contents: read` only. `actions/checkout@v4` with `persist-credentials: false`.
- Job id `check` (this is the name the ruleset requires), `ubuntu-24.04`, 20 minute timeout.
- Steps: `python3 -m venv .venv`; `.venv/bin/pip install -q -r requirements.txt`; `./check.sh`.
- `check.sh` is the full gate (release build and tests, ASan/UBSan, zero-allocation, audit-gate,
  benchmarks, launcher syntax).
- NOT run in CI (need WSL, bubblewrap, Ollama): `infra/isolation_tests.sh`,
  `infra/test_zone_b_launcher.sh`, `infra/test_zone_b_judge_mode.sh`,
  `infra/test_ollama_bridge.sh`, `infra/test_judge_t6.sh`. The owner pastes their results into
  the pull request.
- Open: `actions/checkout@v4` is a movable tag; pin it to a commit SHA. I did not look up a SHA
  (no network lookup was made).
- The result of the GitHub run for PR #1 was not seen by Claude.

### 3.1 The bubblewrap tests in CI (`infra.yml`, 2026-12-02)
They need what the owner's WSL has, so the runner is set up the same way, step by step, with each
problem found by a failing run:
| Run | Failure | Fix |
|---|---|---|
| 1 | `FAIL A0 zone-a does not start` (the precondition from #24 stopped the test: no false PASS) | `sudo mkdir -p /mnt/c`: the launchers mount a tmpfs over `/mnt/c`, which does not exist on the runner and cannot be created under the read-only `/` |
| 2 | `FAIL R6 ./check.sh not green in judge mode` | a real copy of the repo at `~/projects/paranoid-audit-infra`, not a symlink: zone-b hides `$HOME`, so a venv created under the workspace path lost its interpreter |
| 3 | `fatal: invalid object name '9fc2474'` in `test_judge_t6.sh` | `fetch-depth: 0`: the test replays the attack on the old judge commit |
| 4 | none: zone A 11/11, zone B 12/12, judge mode 20/20, residuals 32/32, T6 PASS, isolation 5/5 | |
Also needed: `apt install bubblewrap socat jq`, `sysctl kernel.apparmor_restrict_unprivileged_userns=0`
(Ubuntu 24.04 restricts unprivileged user namespaces), a fake Ollama (small HTTP server on
127.0.0.1:11434) and a fake `~/.opencode/bin/opencode`. Mutation on CI: a branch with zone-a
without `--clearenv` gave `FAIL A1 caller secrets leak into zone-a env` and a red job.
Not in CI: `infra/test_ollama_bridge.sh` (real Ollama). `infra` can be added to `protect-main` as a
required status check once it has stayed green.

## 4. Branch protection
Ruleset `protect-main` (Settings -> Rules -> Rulesets), Enforcement: Active, bypass list empty,
target: default branch. Rules: Restrict deletions, Block force pushes, Require a pull request
(0 approvals), Require status checks to pass: `check` (the job id in check.yml).
Do NOT enable "Restrict updates": with an empty bypass list it blocks merges too.

Verify without a token (public repo). Check this BEFORE testing a direct push:
```bash
curl -s -H 'Cache-Control: no-cache' \
  "https://api.github.com/repos/quantart61-ux/paranoid-audit-infra/rules/branches/main?t=$(date +%s)" \
  | python3 -c 'import sys,json; [print(r["type"], [c["context"] for c in r.get("parameters",{}).get("required_status_checks",[])] if r["type"]=="required_status_checks" else "") for r in json.load(sys.stdin)]'
```
Owner-reported output, 2026-12-01 (final, correct):
```
deletion
non_fast_forward
pull_request
required_status_checks ['check']
```
An empty list means no rule applies to `main`. Seen empty twice while setting it up: (a) the
ruleset had no target (GitHub shows "This ruleset does not target any resources and will not be
applied"; fix: Add target -> Include default branch); (b) Enforcement status was not Active.
`gh` is not needed (it is not installed on the owner's machine).

Push test (owner-reported, 2026-12-01, after the check above was correct):
```bash
git switch main && git pull --ff-only
git commit --allow-empty -m "test: direct push must be refused"
git push origin main; echo "PUSH_EXIT=$?"
```
```
remote: error: GH013: Repository rule violations found for refs/heads/main.
remote: - Changes must be made through a pull request.
remote: - Required status check "checks" is expected.
 ! [remote rejected] main -> main (push declined due to repository rule violations)
PUSH_EXIT=1
```
Then `git reset --hard origin/main` removed the local test commit (`e3ea9db`, never on GitHub).

Lessons:
- The FIRST push test was run before the ruleset existed. It succeeded and put empty commit
  `b863177` ("test: direct push must be refused") on `main`. It was left in place (no force push).
  Always run the curl check first.
- The status check was first entered as `checks`. The rejected push revealed it
  (`Required status check "checks" is expected`) while the job id is `check`; it would have
  blocked every PR forever. Find the real check names from a commit CI ran on:
```bash
curl -s "https://api.github.com/repos/quantart61-ux/paranoid-audit-infra/commits/b024b59/check-runs" \
  | python3 -c 'import sys,json; print([r["name"] for r in json.load(sys.stdin)["check_runs"]])'
# ['check']
```
- The first real end-to-end proof that `check` is accepted is the PR that adds this runbook (PR #2).

## 5. Results of this document's task
- `./check.sh` run here after the doc edits: 431 passed (release), 431 passed (ASan+UBSan),
  `allocations_in_hot_loop=0`, `audit-gate: 0 findings`, 4 benchmarks PASS, `=== ALL_CHECKS_PASSED ===`,
  exit 0. This task changed docs only, so it shows the tree is still green, not that the docs are right.
- Owner-reported, not seen by Claude: the ruleset check and push test (section 4), the J-tests. Not verified: mutation
  results of `test_risk_cli_anchor.py` (taken from `docs/plans/task6.md`, not re-run).

## 6. What is left
See `docs/STATUS_AND_PLAN.md` section 3b: Stop hook weaknesses; fixture for `1e999`; pin
`actions/checkout`; off-machine anchoring; recovery after an anchor mismatch; `ack` without
`--anchor`. (Recovery and `ack` without `--anchor` are done: tasks 7 and 10.)

#### 1.4.1 Recovery without a copy of the log: `rebaseline` (task 10)
Run here (scratch dir `D`, the real CLI, `rc` = exit code; `ack` fails first, then the rebaseline):
```
(two anchored runs, last line of D/log cut, a third run)  -> state TRIPPED
$ risk_cli ack --by owner --log D/log --state D/st --anchor D/anc
error: log does not match the anchor at seq 1: seq 1: entry_hash differs from the anchor; refusing   rc 20
$ risk_cli rebaseline --log D/log --state D/st --anchor D/anc --by owner --reason "tail lost"
error: --confirm-history-lost is required: the old log leaves the anchored chain; nothing done       rc 2
$ risk_cli rebaseline ... --confirm-history-lost
head 0 b0da0648...                                                                                    rc 0
(D now holds: log, log.rebaseline-20261201T173212Z-1, anc, st)
$ risk_cli run ...        -> action NO_NEW_EXPOSURE (still TRIPPED)
$ risk_cli ack --by owner --log D/log --state D/st --anchor D/anc
state RECOVERY_PENDING / head 2 0d063ec4...                                                           rc 0
$ risk_cli verify --log D/log --anchor D/anc
ok, 3 anchored records; 2 segments; anchor lines: 5                                                   rc 0
$ risk_cli rebaseline ... --confirm-history-lost      (state is now RECOVERY_PENDING)
error: state is RECOVERY_PENDING, not TRIPPED; nothing done                                           rc 2
```
What this means for the owner: the history in the old log is NOT lost from disk, but it is no longer
part of the anchored chain. The new log says so in its first record (REBASELINE: who, why, the last
anchor line before, the old file name and its sha256). `verify --anchor` fails if that old file is later
deleted or changed. It does not re-prove the old records: the old log did not match its anchor, that is
why you rebaselined. Do it only after you have looked at the old log and decided to accept the loss.

#### 1.4.2 Moving the anchor file: `rebind` (task 10)
Copy the anchor file first (NEW must already hold the last line for this log), then:
```
$ cp D/anc D/anc2
$ risk_cli rebind --log D/log --state D/st --anchor D/anc2 --by owner --reason "moved anchor"
state RECOVERY_PENDING / head 3 d255df97...                                                           rc 0
$ risk_cli run ... --anchor D/anc
error: STATE is bound to anchor D/anc2; got D/anc; nothing done                                       (exit 2)
$ risk_cli verify --log D/log --anchor D/anc2
ok, 4 anchored records; 2 segments; anchor lines: 6                                                   rc 0
```
(Run here; the exit code of the `run` line was lost to a pipe in my command, the 2 comes from the tests
`test_after_rebind_the_new_anchor_is_enforced_and_the_old_one_refused`.)
