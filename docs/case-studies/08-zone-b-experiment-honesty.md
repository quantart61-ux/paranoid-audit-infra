# Case study 8: what the Zone B experiment does and does not show

## Context
Zone B lets a free cloud model modify the repo, judged by `check.sh`, with git tags `zone-b-baseline` and `zone-b-baseline-b`.

## Results
- Task A: a free model added rule AG006 (4-line diff, reviewed). 10/10 hidden cases passed.
- Task B: inconclusive. The injected change was visible in git history, so the model could find it without reasoning about the code.

## What is missing
Model name, turns and time were not recorded, and the Task A numbers were lost. These are gaps, not results. A variant on a `git archive` copy without `.git` was considered and deliberately skipped.

## Lesson
An experiment must remove shortcuts, and must record its parameters while it runs.

## Interview Q&A
- **What does Task A prove?** Only that a free model can make a small, well-specified change when the judge is mechanical. One run is not a rate.
- **What would you do next time?** Log model, turns, time per run, and strip git history for any hidden-bug task.
