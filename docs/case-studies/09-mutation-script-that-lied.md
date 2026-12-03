# Case study 9: the mutation script that lied

## Context
`vc-waterfall` (2026-12-02) has `scripts/mutate.sh`: apply one `sed` mutation to the source, run
pytest, call the mutation "killed" if the tests fail, restore the file. The template repo
`verified-vibe-template` copied the idea.

## What went wrong (three separate bugs)
1. **Any non-zero exit counted as "killed".** pytest exit 5 ("no tests collected") or an import
   error in the mutant would be counted as a kill. A mutant that does not even run proves nothing.
   Fix: only exit 1 (tests ran and failed) counts; any other code is reported INVALID.
2. **`| head -2` killed the script mid-mutation.** Run as `scripts/mutate.sh | head -2`, the
   script died on a closed pipe while a mutant (`>= now`) was in `waterfall.py`, and nothing
   restored it. The next test run then failed with a confusing "no stable conversion" error that
   looked like a real bug in the code. Fix: a trap restores the file; the script refuses to run
   when a leftover `.orig` exists.
3. **SIGKILL left a mutant, and a rerun "restored" it.** Measured on 2026-12-03 in the template
   (bash 5.2.21): SIGTERM and a closed pipe already restore the file (the EXIT trap runs), but
   SIGKILL runs no trap. The rerun then backed up the mutated file as the original, so at the end
   it restored the mutant, and reported 1 INVALID mutation (the one whose code was already
   mutated). Fix: refuse to start when the target differs from git.

## Lesson
A checker needs its own tests. "The script printed all killed" is a claim; which exit codes it
counts, what happens if it is interrupted, and what state it leaves behind are what decide whether
the claim is true. Kill the checker on purpose and look at the files.

## Interview Q&A
- **How do you know your mutation test works?** Each rule was shown failing first: a mutant that
  does not import, a run cut by `head`, a SIGKILL mid-run; then the fix, then a clean run.
- **What is still not covered?** Two runs of the script at the same time on one checkout (not run).
