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
