# Task 9 evidence (2026-12-01, nothing committed)

Gap: the 3 Stop hook weaknesses in runbook 03 section 3 (attempts burn fast when nothing changes; the
give-up message is not shown to the owner; no persistent log of hook runs).

Files written (all new, `.claude/` untouched): `docs/plans/stop_check.sh.proposed` (92 lines),
`docs/plans/test_stop_check.sh` (141 lines), this file. Diff of the hook vs the current one:
+52 / -12 lines (`diff -u .claude/hooks/stop_check.sh docs/plans/stop_check.sh.proposed`). With the test
the task is above the ~100-line guideline of CLAUDE.md section 5; it was requested as one task.
sha256: current hook `d16899af...58ce`; proposed `7583c365bf5111e59929116bfef1a6a1d8f27b4217c9a360563f559280b57ab1`;
test `6564767e7fad959a627a110f883f07b5cef8e9d7b64bda887e5e095523b03006`.

## What the docs say (https://code.claude.com/docs/en/hooks, read by a subagent in 4 WebFetch calls)
The subagent got verbatim text for most of the page but only a model SUMMARY for the Stop section itself,
the JSON-output table and the decision table. I did not read the page myself. What I relied on:
- verbatim: exit 2 blocks and "The message that comes with the block is your hook's stderr"; exit 0:
  "Claude Code applies any JSON output fields your hook printed"; "Claude never sees stderr from a hook that
  exits 0"; "To surface a message to the user on any platform, return `systemMessage` in JSON output. Some
  events discard it or deliver it elsewhere, and each event's section says so."; exit code 1 is a
  non-blocking error, so enforcement must use exit 2.
- summary only (not page text): `stop_hook_active` is true "when Claude Code is already continuing as a result
  of a stop hook"; Stop `decision: "block"` + `reason`; `systemMessage` = "Warning message shown to the user";
  a cap of 8 consecutive continuations (`CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`).
- NOT documented (said so by the subagent): whether `systemMessage` is shown on Stop. The page does not list
  Stop among the events that discard it, but that section was summary only. So the fix 2 field is a
  hypothesis until seen in a live session.
Not used: `stop_hook_active` (the per-session counters and the hard cap already bound the loop, and I have
no verbatim text for its Stop semantics). Not used: `continue:false`/`stopReason` (exit 0 already lets Claude stop).

## Design
- Tree hash = sha256 of `git rev-parse HEAD` + `git diff --no-ext-diff --no-textconv HEAD` + untracked files
  (`ls-files -o --exclude-standard`; regular files by content hash, symlinks by target name, other types by
  name, so a FIFO cannot hang the hook). Runs on the host with the same `-c core.fsmonitor= -c
  core.hooksPath=/dev/null` flags the hook already used for `git status`.
- Counted attempt only if the tree differs from the tree of the last RED. Unchanged tree: the check is still
  re-run (an owner push of `origin/main` can turn it green) but the attempt number is not increased.
- Give-up at 3 counted attempts (as before) OR 10 blocks in total (new hard cap, `HARD_CAP`).
- Give-up: exit 0, stdout JSON `{"systemMessage": "stop_check: RED. ... The task is NOT done. Failing: <FAILED/ERROR
  lines>"}`, same text on stderr. To get the failing test names the in-bwrap script got one added line
  (`grep -E "^(FAILED|ERROR) " /tmp/check.txt | head -15`); the red output is kept in `$CNT.out`.
- Log: one line per run appended to `$HOME/.claude/stop_check.log`
  (`time session= attempt=n/3 blocks=b/10 result=GREEN|GREEN_UNCHANGED|RED|GIVEUP tree=<16 hex>`), only `>>`,
  no `rm`/truncate of it anywhere; a failed log write does not change the hook's exit code.
- State files now live in `${TMPDIR:-/tmp}` (same as before when TMPDIR is unset). `SID` is reduced to
  `[A-Za-z0-9._-]` so file names and log lines stay well-formed.
- Unchanged: bwrap command line, 3 runs, comparison with `origin/main`, GREEN cache, exit codes.

## What the test is (and is not)
`test_stop_check.sh HOOK [--rewrite-tmp]` builds a temp git repo with a fake `check.sh` (red/green switch),
puts a FAKE `bwrap` first in PATH that parses the same arguments and runs the final `bash -c` on the host, and
runs the hook with `env -i`, temp `HOME` and `TMPDIR`. NOT tested: real bwrap isolation (see below).
`--rewrite-tmp` runs a copy of the hook with `"/tmp/claude-` replaced by `"$TMPDIR/claude-` because the
current hook hardcodes `/tmp`, which is read-only in this sandbox (checked: `Read-only file system`).

## bwrap
`bwrap --ro-bind / / --unshare-net true` in this sandbox: `No permissions to create new namespace`. So the
real bwrap line was NOT run and is NOT verified here; it is textually unchanged apart from the one added
`grep` line inside the `bash -c` script.

## Results (commands run in this session)
Proposed hook: `bash docs/plans/test_stop_check.sh docs/plans/stop_check.sh.proposed` -> `passed=11 failed=0`.

CURRENT hook: `bash docs/plans/test_stop_check.sh .claude/hooks/stop_check.sh --rewrite-tmp` ->
`passed=4 failed=7`. Failing checks, mapped to the weaknesses:
| Check | Current hook | Weakness |
|---|---|---|
| unchanged_tree_does_not_burn | FAIL: run2 attempt 2/3, run3 3/3, run4 exit 0 (gave up) with no change | 1 |
| giveup_visible_systemMessage | FAIL: exit 0 but stdout empty | 2 |
| log_green_lines, log_same_tree_when_unchanged, log_kept_one_line_per_run, log_line_format_and_results, log_tree_differs_when_changed | FAIL: no log file (the seeded sentinel line is all that exists) | 3 |
Passing on both (guards, not evidence of the fix): green_exit0, red_blocks_attempt1,
changed_tree_counts_tracked_and_untracked, hard_cap_terminates (the current hook also ends, after 3).

## Mutations of the proposed hook (copies in the scratchpad; the proposed file `sha256sum -c` OK afterwards)
| # | Mutation | Result |
|---|---|---|
| M1 | always count the attempt (`if true`) | RED: unchanged_tree_does_not_burn only |
| M2 | no `systemMessage` output | RED: giveup_visible_systemMessage only |
| M3 | log write goes to /dev/null | RED: 5 log checks |
| M4 | log written with `>` (truncates) | RED: 4 checks (log_green_lines, log_kept_one_line_per_run, log_line_format_and_results, log_tree_differs_when_changed) |
| M5 | `HARD_CAP=100000` | RED: hard_cap_terminates only |
| M6 | untracked files left out of the tree hash | RED: 4 checks (changed_tree_counts..., giveup_visible..., log_line_format..., log_tree_differs...) |

## Not verified
- Real bwrap run of the hook; the hook inside a live Claude Code session.
- That `systemMessage` is displayed to the owner on a Stop hook that exits 0. Owner check: run a session
  with `claude --debug` against a red tree, let the hook give up, see whether the message appears in the UI.
- That the real `check.sh` output has `FAILED ...` lines (it runs `pytest -q tests`; pytest normally prints a
  short summary with them, not shown here). If not, the give-up message falls back to the last 5 output lines.
- Behaviour when `TMPDIR` differs between hook runs (state would not be shared; costs only a re-run).
- A `filter.*.clean` driver in `.git/config` would run during `git diff`; it was already true for `git status`.

## Owner step (outside Claude Code; `.claude/` is protected)
```bash
sha256sum docs/plans/stop_check.sh.proposed   # expect 7583c365...57ab1
cp docs/plans/stop_check.sh.proposed .claude/hooks/stop_check.sh
bash docs/plans/test_stop_check.sh .claude/hooks/stop_check.sh   # expect passed=11 failed=0
```

## Review finding (2026-12-02, reviewer) and fix
The first proposal kept its state files in `${TMPDIR:-/tmp}`. This task's own notes show `$TMPDIR` is writable
inside the agent sandbox while `/tmp` is read-only. If the hook process sees that `TMPDIR`, the agent can write
`claude-lastgreen-<KEY>` with the current tree's state line, and the hook exits 0 on a RED tree WITHOUT running
`check.sh`. Shown by running: red fake `check.sh`, forged file in `TMPDIR` -> `exit=0`. Whether Claude Code
really passes the sandbox `TMPDIR` to hooks was not checked; the fix does not depend on it.
Fix: state dir = `${STOP_CHECK_STATE_DIR:-/tmp}`; `TMPDIR` is never used. The test sets `STOP_CHECK_STATE_DIR`
(a dir the test treats as not agent-writable) and keeps `TMPDIR` as a separate agent-writable dir.
New checks: `forged_green_format_control` (the same forgery in the state dir IS accepted, so the forgery is
well-formed) and `forged_green_in_tmpdir_ignored` (forgery in `TMPDIR` -> exit 2).
Results: proposed hook `passed=13 failed=0`; current hook (`--rewrite-tmp`) `passed=6 failed=7` (passes both new
checks: it uses fixed `/tmp`); mutation "state dir back to `${TMPDIR:-/tmp}`" -> `forged_green_in_tmpdir_ignored`
RED (`rc=0`).
New sha256: proposed hook `a1281bbd51f69b4abcb3e228c89eb517a0e1088666c91b62de113abc54cff20c`;
test `09e4b930dd5ddf7f976e7a6fa3248bc46acfdebc36fad04d7cedcdbecb12705b`.
Owner install step: as above, with these hashes; expect `passed=13 failed=0`.

## Follow-up (2026-12-02): HARD_CAP 10 -> 6
Seen in a live session (task 10 review): Claude Code itself ended the turn after 9 consecutive Stop-hook
blocks ("A hook blocked the turn from ending 9 consecutive times — overriding"), so the hook's own hard cap
of 10 was never reached and its give-up `systemMessage` was never shown. The counting of unchanged trees
worked as designed in that session ("not counted: tree unchanged ...; block 9/10"). HARD_CAP is now 6, below
Claude Code's cap. Still not verified: that the `systemMessage` is displayed (next time the hook gives up).
