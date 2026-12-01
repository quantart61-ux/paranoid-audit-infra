# Runbooks

Step-by-step records of how each part of this repo was built and verified: exact commands,
expected output, what was actually observed, and what went wrong. One runbook per finished
part. Observations are dated; anything not run is marked as not verified.

To rebuild the whole setup on a new machine, start with [`docs/REBUILD.md`](../REBUILD.md);
it points to these runbooks in order.

| # | Runbook | Covers |
|---|---|---|
| 01 | [Hardening Claude Code](01-claude-code-hardening.md) | `CLAUDE.md`, permission rules, guard and stop hooks, bubblewrap sandbox, layer-by-layer verification, the self-update incident |
| 02 | [Fixing T6](02-t6-judge-fix.md) | Git config attacks on the judge, the T6-safe judge, its test and mutation check, the proposal/review/hash workflow, install results |
| 03 | [Day 2: level-2 work, zones, audit v2](03-day2-level2-and-zones.md) | Level-2 mode with Claude Code, proving the Stop hook's red branch, Zone B launcher (T5, T6), filtering Ollama bridge (T3), audit log v2 with owner-applied patches, review findings |

Planned: earlier parts (C++ core and ABI, fuzzing, audit log, Zone A/B isolation, Zone B judge
runs) will be written up from the git history and case studies.
