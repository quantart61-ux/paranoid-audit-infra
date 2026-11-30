# Runbooks

Step-by-step records of how each part of this repo was built and verified: exact commands,
expected output, what was actually observed, and what went wrong. One runbook per finished
part. Observations are dated; anything not run is marked as not verified.

| # | Runbook | Covers |
|---|---|---|
| 01 | [Hardening Claude Code](01-claude-code-hardening.md) | `CLAUDE.md`, permission rules, guard and stop hooks, bubblewrap sandbox, and the layer-by-layer verification |

Planned: earlier parts (C++ core and ABI, fuzzing, audit log, Zone A/B isolation, Zone B judge
runs) will be written up from the git history and case studies.
