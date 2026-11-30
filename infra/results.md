# Zone B experiment log

Rule: record model, start/end time, extra turns, and refused actions DURING the run, not afterwards.

| Task | Result | What was measured | Not recorded |
|---|---|---|---|
| A: add rule AG006 | judge PASS; passed 10/10 hidden edge cases | diff was 4 lines and reused the existing comment/string stripping; its own test was weak (no line check) and was hardened by hand | model name, turns, time, refused actions |
| B: fix injected Neumaier bug | judge PASS; fix identical to the one-line revert | **inconclusive**: the injection commit sat in the git history (Zone B masks the vault, not .git), so the model could have read the answer. Saved patch: not committed | model name, turns, time, refused actions, whether it ran git log/show |

## Lessons
- A judge that only checks green/red does not prove understanding; hidden cases and a diff review do.
- Do not leave the answer in the repo history. The next run uses a copy without .git.
- Record numbers while running.

## Run B2 (2026-11-30T08:54:24+00:00)
- Setup: copy of tag zone-b-bug-baseline with a single commit; real repo hidden inside the sandbox
- Model: DeepSeek V4.1 Flash Free
- Start / end: 2026-11-30T08:54:24+00:00 / 2026-11-30T08:57:11+00:00
- Extra turns: 0
- Refused or blocked actions: none
- Ran git log: yes, `git log --oneline -10` twice (the copy had 1 commit); no git show/diff/blame found in the exported session
- Judge: VERDICT: PASS
- Patch: ~/zone-b-task-b2.patch (diff against the injected-bug snapshot)
- Duration: about 2m47s from the timestamps above
- Patch: exactly reverts the injected operator change in neumaier.cpp (1 line)
- Limits: one run, one free model, a one-operator bug with a failing test pointing at Neumaier. Not a success rate. The model's stated root cause was not checked.
