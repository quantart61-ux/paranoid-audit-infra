# HANDOFF: where everything is (read this first in a new session)

Written 2026-12-03 so that work can resume after a chat is compacted or a new window is opened.
It points to the sources of truth; it does not replace them. If this page and a source disagree,
the source wins and this page must be fixed.

## Projects
| Project | Repo | State | Source of truth |
|---|---|---|---|
| Tier 1, paranoid-audit-infra | `quantart61-ux/paranoid-audit-infra` | Done for v3.x; 13/17 threats mitigated, T9 partial, T15-T17 accepted | `docs/STATUS_AND_PLAN.md`, `docs/THREAT_MODEL.md` |
| Tier 2, audit-control-plane | `quantart61-ux/audit-control-plane` | SPEC Phases 1-6 done; 5 required CI jobs | Tier 1 `docs/tier2/SPEC.md` + `docs/tier2/REVIEW.md` (owner decisions win); Tier 2 `README.md` (limits) |
| Off-machine anchors | `quantart61-ux/paranoid-anchors` | In use by `risk_cli --anchor-push` | Tier 1 runbook 05 |
| KRONOS-CP | not started | Owner is preparing an audited plan (Gemini Deep Research + owner audit); Claude cross-checks it. Not decided until the owner says so | (owner's documents, to be committed before review) |

## Rules that matter most (full text in each repo's CLAUDE.md)
- Honesty: only what was run or can be cited; guesses are "hypothesis"; "not run" when not run.
- Every behaviour change: a test that failed first, a mutation shown red, then green; `./check.sh`
  (Tier 1) or `pnpm verify` (Tier 2) green.
- Never push to `main`. Claude may merge a PR only when every required check is green, through the
  REST API (`gh api -X PUT repos/O/R/pulls/N/merge -f merge_method=squash`; `gh pr merge` uses
  GraphQL, which this environment blocks). The owner merges PRs touching `CLAUDE.md`, `AGENTS.md`,
  `.claude/`, `.github/` or a ruleset. The proxy also blocks branch deletion: give the owner the command.
- Tier 1 protected paths (CLAUDE.md section 2): change only with the owner's approval of the exact diff.
- Never attach `paranoid-anchors` to a Claude session; never read `~/.config/gh`, `~/.ssh`, the vault, `/mnt/c`.
- Talk to the owner in Vietnamese, short, with copy-pasteable command blocks ending in `echo XONG_...`.
- Do not push direction or career decisions; give a recommendation when asked, then follow the owner.

## How to resume work
1. Tier 1: read `docs/STATUS_AND_PLAN.md` sections 1, 3b, 4; `docs/THREAT_MODEL.md`.
2. Tier 2: read its `README.md` (what is checked, known limits) and `docs/ARCHITECTURE.md`.
3. Check open PRs and CI on `main` of both repos before starting anything.
4. Long documents from the owner (specs, plans): commit them into a repo first (`docs/<topic>/`),
   then review them file by file into a `REVIEW.md` (claim -> matches / hypothesis / unsupported, with evidence).

## Environment facts learned the hard way
- Claude workspace: no Docker Hub (compose and image builds are checked only in CI), no device-mapper;
  background processes die after a reply or a time limit, so a local PostgreSQL may vanish mid-test
  (a "12 skipped" run is a dead database, not a result).
- Always judge a test run by its exit code, never by a grep of the summary line (a hidden
  "Test Files 1 failed" once produced a wrong "150/150").
- Since about 17:10 UTC on 2026-12-02, pushes and PRs made from a Claude session do NOT start
  GitHub Actions (the owner's own push does; not a GitHub incident, not billing). To start CI on a
  branch Claude pushed, the owner pushes an empty commit (`git commit --allow-empty -m "ci: trigger"`).
  Merge rule is unchanged: every required check green on the PR's head commit.
- Owner's WSL: `dm_flakey` available (power-loss test runs there with sudo); Claude Code there runs in a
  sandbox with `.git` read-only; owner scripts run outside it only by exact absolute path.

## Open items
- Tier 1: T9 (audit-gate is a name-matching lint; partial by nature).
- Tier 2: CI's PostgreSQL service image is a tag, not a digest (a `.github/` change: owner merges);
  `docker compose up` not yet run on the owner's machine; no auth (out of scope).
