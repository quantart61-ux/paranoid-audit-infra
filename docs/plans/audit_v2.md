# Plan: audit log format v2 (STATUS_AND_PLAN section 3, steps 2, 3, 5; D2, D3, D4, H1, H2)

Scope allowed (owner, task 3): `governance/`, NEW test files in `tests/unit/`,
`tests/fixtures/audit_v2/` (new), `docs/GOVERNANCE_POLICY.md`, this file, the D2-D4/H1/H2 rows
and steps 2, 3, 5 of `docs/STATUS_AND_PLAN.md`, rows T10-T14 of `docs/THREAT_MODEL.md`.
Not allowed: `infra/`, `check.sh`, existing tests.

## Steps (each under about 100 changed lines; each: red test, smallest fix, mutation, `./check.sh` green, STATUS update, commit)

1. H1 (plan step 2): last byte not 0x0A, undecodable JSON or UTF-8 cut inside a character
   -> `AuditWriteError` from `append` and `head`; engine test: breaker TRIPPED, log untouched.
2. D2: tail read backwards in chunks, chunk grows when a record is longer than the buffer.
   Test: bytes read do not grow with file length; torn tail never skipped.
3. D4 (writer part): integer outside [-2^63, 2^63-1] and any other serialization error
   -> `AuditWriteError` before anything is written.
4. H2: fsync of the parent directory when the file is created.
5. Format v2 writer: `"v": 2`, byte hash `sha256(prev_ascii || body_bytes)`, line framing
   `body_bytes[:-1] + ,"entry_hash":"hex"}\n`.
6. Format v2 verifier + CLI + `GOVERNANCE_POLICY.md`: framing rules (single 0x0A, reject 0x0D,
   `\Z` suffix match), stdlib `json.loads` with duplicate-key and constant rejection, dict
   check, int range, `$` rule.
7. D3 (`$nf` encoding, `$`-key rejection at write time). EXPECTED CONFLICT, see below.
8. Golden fixtures (plan step 5) + manifest. Needs step 7 (NaN vs "NaN" fixture).

## Expected conflict with existing tests (found by reading, not yet run)

Step 7 changes `sanitize` output for NaN from `"NaN"` to `{"$nf":"NaN"}`. Existing tests assert
the old behaviour: `tests/unit/test_audit.py::test_sanitize_encodes_non_finite_as_strings` and
`::test_nan_survives_in_log`. Also `::test_any_events_produce_valid_chain` draws arbitrary text
keys, which can start with `$` and would then be rejected. Changing them is forbidden
(CLAUDE.md section 2; task rule 3). Plan: stop at step 7 and ask.

## STOP 1 (before step 1): baseline `./check.sh` is red

Recorded 2026-12-01, clean tree at commit 7b73f50, nothing modified by this task.

Command: `./check.sh` -> exit code 2. Steps 1-4d pass (138 tests, ASan/UBSan OK, alloc OK,
audit-gate 0 findings, benchmarks 4 PASS). Step 4e fails:

```
infra/launchers/ollama-bridge: line 25: syntax error near unexpected token `,'
infra/launchers/ollama-bridge: line 25: `    ("GET", "/api/tags"), ("GET", "/api/version"), ("GET", "/v1/models"),'
```

Cause (checked): `check.sh` runs `bash -n` on every `infra/launchers/*`. `ollama-bridge`
(added in 7b73f50, THREAT_MODEL T3) starts with `#!/usr/bin/python3 -I`: it is Python, not bash.

Why this blocks the task: definition of done needs `./check.sh` = `=== ALL_CHECKS_PASSED ===`
for every step, and the only fixes are in protected or out-of-scope paths:
- (a) `check.sh` 4e: skip non-bash launchers (e.g. choose the checker by shebang), or
- (b) move or rename the Python bridge out of `infra/launchers/`, or give it a form `bash -n`
  accepts (needs `infra/` change and updating whatever installs it).
I did not pick one; the choice is the owner's. Exact diff for (a), NOT applied:

```
-for f in infra/launchers/*; do bash -n "$f"; done
+for f in infra/launchers/*; do
+  if head -1 "$f" | grep -q python; then .venv/bin/python -m py_compile "$f"; else bash -n "$f"; fi
+done
```
(`py_compile` would write `__pycache__` next to the file; a variant using `ast.parse` avoids
that. Untested.)

Status of work: no code change made. Steps 1-8 not started.

## STOP 1 resolved
Owner commit 541e7cf (`check.sh` 4e checks launchers by shebang). `./check.sh` rerun
2026-12-01: `=== ALL_CHECKS_PASSED ===`, exit 0.

## Owner exception for step 7 (recorded from the owner's message)
Allowed to edit exactly 3 tests in `tests/unit/test_audit.py`:
`test_sanitize_encodes_non_finite_as_strings`, `test_nan_survives_in_log`,
`test_any_events_produce_valid_chain`, only to match the v2 spec (NaN -> `{"$nf":"NaN"}`;
`$`-prefixed keys rejected, so the key strategy excludes `$` and a NEW test proves rejection).
Diff of the 3 tests goes in this file in the step 7 commit.

## STOP 2: cannot commit
`git add` + `git commit` fail: `Unable to create .git/index.lock: Read-only file system`
(Claude Code sandbox mounts `.git` read-only; STATUS 1b lists it as a deliberate control).
The task requires one commit per step, so I stopped before step 1. Not worked around.
Options for the owner: run Claude with `/sandbox exclude` for git commands, or accept
uncommitted work in the tree and commit per step himself.

## Mode change (owner): no commits, continuous run
Owner chose option 2 and asked for ALL steps without stopping; nothing is committed
(`.git` read-only in the sandbox). Evidence is appended here per step.

## Step 1 DONE (H1) - 2026-12-01, not committed
- New: `tests/unit/test_audit_tail_h1.py` (6 tests: 5 torn/undecodable tails for `append`+`head`,
  1 engine test). Changed: `governance/audit.py` (`_read_tail`: last-byte check, decode errors
  -> `AuditWriteError`), `docs/STATUS_AND_PLAN.md` (H1 row, step 2).
- Red first: `.venv/bin/pytest -q tests/unit/test_audit_tail_h1.py` -> `6 failed`
  (`orjson.JSONDecodeError` escaped). After fix: `6 passed`.
- Mutations: (1) last-byte check disabled -> `1 failed` (`no_newline_at_end`);
  (2) `except` narrowed to `KeyError` -> `2 failed` (garbage / invalid UTF-8 with newline).
  Restored: `6 passed`.
- `./check.sh`: 144 passed (release and ASan/UBSan), `=== ALL_CHECKS_PASSED ===`.
- Note: `cut_mid_json` and `utf8_cut_no_newline` are caught by either check; only the
  mutations above isolate each check.

## Step 2 DONE (D2) - 2026-12-01, not committed
- New: `tests/unit/test_audit_tail_d2.py` (5 tests). Changed: `governance/audit.py`
  (`_read_tail` reads backwards with `os.pread`, chunk 4096 doubling), `tests/unit/test_audit_tail_h1.py`
  (+1 case: valid record then a stray byte), `docs/STATUS_AND_PLAN.md` (D2 row).
- Red first: cost test failed with the old full-file read (my first version of the test also
  compared hashes of two separately written files; that was a test bug, fixed by building the
  large file from the small file's bytes).
- Mutations: `start = 0` (full read) -> red (cost test); `chunk *= 2` removed -> red
  (read-count test, added after this mutant first survived). Mutation "last-byte check removed"
  -> still green: EQUIVALENT mutant (checked: without it the stray byte is excluded by
  `size-1` and the rest decodes to empty/cut JSON, which also raises). The check stays because
  the spec asks for it first and it gives a clear message.
- `./check.sh`: 151 passed, ALL_CHECKS_PASSED.

## Step 3 DONE (D4 writer part) - 2026-12-01, not committed
- New: `tests/unit/test_audit_writer_d4.py` (22 tests). Changed: `governance/audit.py`
  (`INT_MIN/INT_MAX`, `_check_ints` iterative, `_prepare_event` called first in `append`),
  `docs/STATUS_AND_PLAN.md` (D4 row).
- Red first: `18 failed, 4 passed` (raw `TypeError`; ints in 2^63..2^64-1 were silently written).
- Mutations (each restored): range check off -> 4 failed; `RecursionError` not caught -> 2 failed
  (deep-nesting case); `orjson.dumps` pre-check removed -> 4 failed; `_prepare_event` not called
  -> 18 failed; `stack.extend(o)` for lists removed -> 2 failed. Mutation "tuple not walked"
  -> still green: EQUIVALENT (`sanitize` turns tuples into lists before the walk).
- I first allowed an empty file to exist after a rejected event; mutation 'validate after open'
  survived, so the test now asserts the file is not created.
- Observation: the deep-nesting failure path (RecursionError traceback) took 44 s in pytest when
  the code was broken; with the fix the suite runs in 0.1 s.
- `./check.sh`: 173 passed, ALL_CHECKS_PASSED.

## Step 4 DONE (H2) - 2026-12-01, not committed
- New: `tests/unit/test_audit_dirsync_h2.py` (4 tests). Changed: `governance/audit.py`
  (`_fsync_dir`; called in `append` when `fstat(fd).st_size == 0`, after the lock, before the
  first write), `docs/STATUS_AND_PLAN.md` (H2 row).
- Design choice: trigger on "file is empty", not on "file was just created", so a retry after a
  failed directory fsync fsyncs again (test covers it).
- Red first: `3 failed, 1 passed`. Mutations: condition always true -> 1 failed; always false ->
  3 failed; `os.fsync(dfd)` removed -> 3 failed. Restored: 4 passed.
- `./check.sh`: 177 passed, ALL_CHECKS_PASSED. NOT verified: durability after a real crash (only the call is tested).

## Step 5 DONE (format v2 writer + shared line parser) - 2026-12-01, not committed
- New: `tests/unit/test_audit_v2_writer.py` (20 tests). Changed: `governance/audit.py`:
  `"v": 2`; `body_bytes = orjson.dumps(body, OPT_SORT_KEYS)`; `entry_hash = sha256(prev_ascii ||
  body_bytes)`; line = `body_bytes[:-1] + ,"entry_hash":"hex"} + LF`; new `split_line`
  (single LF at end, no CR, suffix regex anchored with `\Z`, no re-serialization), `parse_body`
  (stdlib `json`, duplicate keys rejected at any depth, bare NaN/Infinity rejected, overflowing
  float rejected, `entry_hash` key in body rejected, must be dict). `_read_tail` now uses them:
  a v1 line or any malformed tail -> `AuditWriteError`, so v1 and v2 never mix in one file.
  `verify_chain` is UNCHANGED in this step (still the old code; it passes on v2 files because
  orjson re-serializes the body to the same bytes). The verifier is step 6.
- Red first: `3 failed, 5 passed` (no `v`, wrong hash/framing, v1 tail accepted). Tail-body tests
  added after the first green run and mutated.
- Mutations (each restored): drop `"v"` -> red; hash without prev -> red; CR check off -> red;
  second-LF check off -> red; duplicate-key hook off -> red; `parse_constant` off -> red;
  `parse_float=float` -> red; entry_hash-in-body check off -> red; `seq_id` bool allowed
  (`isinstance`) -> red; line cut `[:-2]` -> red.
  Survivors, both EQUIVALENT (reasoned, not proven by test): removing `isinstance(obj, dict)`
  (framing already forces the body to end with `}`, so a valid parse is always an object);
  regex `\Z` -> `$` (the line core never contains LF at that point, so both anchors agree).
  Both checks stay because the spec lists them; they matter once `split_line` is used on
  untrusted lines in step 6.
- `./check.sh`: first run FAILED at 4c (audit-gate AG003: my test called `orjson.dumps` on a dict
  without `sanitize`; my first draft of this entry wrongly said green because I read the wrong
  exit status). Fixed in the test by calling `audit.sanitize` first (no `ignore` comment). Rerun:
  197 passed, `=== ALL_CHECKS_PASSED ===`, exit 0.

## Step 6 DONE (v2 verifier + CLI; `$` rule and policy doc moved to step 7) - 2026-12-01, not committed
- New: `tests/unit/test_audit_v2_verifier.py` (about 50 cases). Changed: `governance/audit.py`:
  `verify_chain` rewritten (per line: `split_line` framing -> hash over raw bytes BEFORE parsing ->
  `parse_body` strict -> int range 64-bit at any depth -> `v` is exactly int 2 -> `seq_id` int and
  consecutive -> `prev_hash`; blank lines are rejected, v1 skipped them; RecursionError from a
  deeply nested body is a rejection, not a crash); CLI `head` on a torn log prints an error and
  exits 2 instead of a traceback.
- Test highlights: every single-bit flip of every byte of a real 2-entry log is rejected;
  CRLF, CR inside, no final LF, torn cut, blank lines, duplicate `entry_hash`/`v`/nested keys,
  bare NaN/Infinity, `1e999`, ints 2^63 / -2^63-1 / above u64 (also nested in lists, and in
  `monotonic_ns`), `v` = 1, "2", true, 2.0, missing; accepted: 2^63-1, -2^63, `-0.0`, `1e308`,
  `5e-324`, string "NaN", `monotonic_ns` = 2^53+1 (exact after `parse_body`).
- Red first: `26 failed, 22 passed` with the old verifier.
- Mutations (each restored, each red): hash check off (4 failed); value check off (16); int range
  off (6); `v == 2` (2); `v` type (6); `seq_id` type/value (1); `prev_hash` (1); RecursionError not
  caught (2); `expect_head` (4); CLI `AuditWriteError` not caught (2); bool exclusion (1);
  list walk (1); dict walk (1).
- Scope change found by running: with the `$`-key rule in the verifier but not yet in the writer,
  `test_audit.py::test_any_events_produce_valid_chain` failed (hypothesis found `{'$': 0}`;
  writer accepted it, verifier rejected it). The `$` branch of the verifier and its test were
  therefore moved to step 7, where writer and verifier change together. (I also deleted the
  generated `.hypothesis/examples` cache to clear the stored failing case.)
- `./check.sh`: 234 passed, ALL_CHECKS_PASSED, exit 0.
- Not verified: `GOVERNANCE_POLICY.md` is not updated yet (step 7); the CLI was tested only for
  torn logs, not for every error class.

## Step 7 CODE DONE, `./check.sh` RED in the real tree (needs patches) - 2026-12-01, not committed
- New: `tests/unit/test_audit_v2_dollar.py` (26 tests), `docs/plans/step7_tests.patch`,
  `docs/plans/step7_benchmark.patch`. Changed: `governance/audit.py` (`sanitize` -> `{"$nf":...}`,
  `$` keys at any depth -> `AuditWriteError`; verifier `$` rule restored in `_check_body_values`),
  `docs/GOVERNANCE_POLICY.md` (rewritten item 2: v2 format), `docs/STATUS_AND_PLAN.md`
  (D3, step 3 and 5 notes), `docs/THREAT_MODEL.md` (T10, T12, T13, T14).
- Red first: `24 failed, 1 passed` (new file, before the code).
- Mutations (each restored, each red): NaN encoding -> plain string (2 failed); `-Inf` encoded as
  `+Inf` (1); `$` key check off (9); values not sanitized (10); lists not sanitized (6); verifier
  `$` rule off (11); exactly-one-key check off (2); `$nf` value type check off (1); value set
  check off (2); extra allowed value "nan" (1); dict values not walked (16); list items not walked
  (3). One mutant survived at first (`str(k)` removed: non-string keys); a test was added, then
  it went red.
- FOUND BY RUNNING, OUTSIDE THE OWNER'S EXCEPTION: `benchmarks/run_benchmarks.py:38` asserts
  `rec["event"]["loss"] == "+Inf"`. With `$nf` encoding benchmark 3 prints FAIL, so `./check.sh`
  stays red even after the 3-test patch. `benchmarks/` is protected, so I wrote a one-line patch
  `docs/plans/step7_benchmark.patch` and did NOT apply it. Owner decision needed.
- Real tree now: `./check.sh` exit 1, `3 failed, 257 passed`: exactly
  `test_sanitize_encodes_non_finite_as_strings`, `test_nan_survives_in_log`,
  `test_any_events_produce_valid_chain` (benchmark 3 would fail next).
- Scratch copy (`$TMPDIR/copy`, tree without `.git`): with only `step7_tests.patch`:
  260 passed, benchmark 3 FAIL, check.sh exit 1. With both patches: 260 passed,
  `=== ALL_CHECKS_PASSED ===`, exit 0. `git apply --check` passes for both patches on the real tree.
- Other stale text outside scope (not edited): `README.md:44` ("logs \"+Inf\""),
  `docs/case-studies/01-orjson-nan-to-null.md` (describes the string encoding).

### Diff of the 3 allowed tests (same as `docs/plans/step7_tests.patch`; apply: `git apply docs/plans/step7_tests.patch`)
```diff
--- a/tests/unit/test_audit.py
+++ b/tests/unit/test_audit.py
@@ -13,13 +13,13 @@
 
 def test_sanitize_encodes_non_finite_as_strings():
     out = audit.sanitize({"a": math.nan, "b": [math.inf, -math.inf, 1.5]})
-    assert out == {"a": "NaN", "b": ["+Inf", "-Inf", 1.5]}
+    assert out == {"a": {"$nf": "NaN"}, "b": [{"$nf": "+Inf"}, {"$nf": "-Inf"}, 1.5]}
 
 def test_nan_survives_in_log(tmp_path):
     p = tmp_path / "a.jsonl"
     audit.append(str(p), {"value": math.nan})
     rec = orjson.loads(lines(p)[0])
-    assert rec["event"]["value"] == "NaN"
+    assert rec["event"]["value"] == {"$nf": "NaN"}
 
 def test_chain_links_and_verifies(tmp_path):
     p = tmp_path / "a.jsonl"
@@ -72,7 +72,7 @@
                  st.text(max_size=20))
 
 @settings(max_examples=100, deadline=None)
-@given(st.lists(st.dictionaries(st.text(min_size=1, max_size=8), vals, max_size=4), min_size=1, max_size=15))
+@given(st.lists(st.dictionaries(st.text(min_size=1, max_size=8).filter(lambda k: not k.startswith("$")), vals, max_size=4), min_size=1, max_size=15))
 def test_any_events_produce_valid_chain(tmp_path_factory, events):
     p = tmp_path_factory.mktemp("h") / "a.jsonl"
     for e in events:
```

### Benchmark patch (needs separate owner approval): `docs/plans/step7_benchmark.patch`
```diff
--- a/benchmarks/run_benchmarks.py
+++ b/benchmarks/run_benchmarks.py
@@ -35,7 +35,7 @@
     rec = orjson.loads(p.read_bytes().splitlines()[0])
     chain = audit.verify_chain(str(p))[0]
 row("3 Inf in audit log", f"orjson={plain.decode()}", f"logged={rec['event']['loss']}, chain_ok={chain}",
-    plain == b'{"loss":null}' and rec["event"]["loss"] == "+Inf" and chain)
+    plain == b'{"loss":null}' and rec["event"]["loss"] == {"$nf": "+Inf"} and chain)
 
 # 4. Tail latency
 cfg = Config(window_m=5, slow_n=2, clean_k=3)
```

## Step 8 NOT DONE (golden fixtures) - STOP 3
- Blocked by `guard_paths`: Write to `tests/fixtures/audit_v2/README.md` was refused
  ("File is in a directory that is denied by your permission settings"). Not worked around
  (no Bash write). Also needs step 7 green (NaN vs "NaN" fixture), which needs the patches.
- Owner options: allow the directory, or write the fixtures yourself from the list in
  `docs/STATUS_AND_PLAN.md` step 5; say which and I will generate them with `audit.py`.

## Summary of the working tree (nothing committed)
Modified: `governance/audit.py`, `docs/STATUS_AND_PLAN.md`, `docs/GOVERNANCE_POLICY.md`,
`docs/THREAT_MODEL.md`. New: `docs/plans/{audit_v2.md,step7_tests.patch,step7_benchmark.patch}`,
`tests/unit/test_audit_{tail_h1,tail_d2,writer_d4,dirsync_h2}.py`,
`tests/unit/test_audit_v2_{writer,verifier,dollar}.py`.

## Owner review fixes F1-F4 + engine question - 2026-12-01, not committed
Baseline after the owner applied both patches: `./check.sh` exit 0, 260 passed, ALL_CHECKS_PASSED.
- New: `tests/unit/test_audit_review_fixes.py` (19 tests). Changed: `governance/audit.py`,
  `docs/GOVERNANCE_POLICY.md`, `docs/STATUS_AND_PLAN.md` (step 3 note only).
- Red first: `14 failed, 5 passed`. (The 5 green were: 2 engine tests, v1 refused, distinct keys,
  two readers. One of my tests, the fsync check, was red for a wrong reason: it counted the
  directory fsync of a new file; rewritten to count file fsyncs only.)
- F1: `append` compares the `os.write` return with the line length; short write ->
  `AuditWriteError`, no file fsync, and the torn tail is refused by the next `append` (not
  repaired). Mutations: check off -> 5 failed; check weakened to `n == 0` -> 4 failed.
- F2: `head()` takes `LOCK_SH` around `_read_tail` and unlocks. Tests: blocks while another fd holds
  `LOCK_EX`; two readers do not block each other; op order SH then UN. Mutations: no lock -> 2
  failed; `LOCK_EX` instead of SH -> 2 failed; no unlock -> 1 failed.
- F3: `sanitize` raises `AuditWriteError` when two keys collide after `str(k)` (1 and "1", True and
  "True", 2.5 and "2.5", None and "None"; nested in dicts, lists, tuples). Mutations: check off ->
  6 failed; `str(k)` removed -> 7 failed.
- F4: policy says v1 logs cannot be extended, `append` raises `AuditWriteError` (fail-closed), start
  a new file. A test greps the policy for those words (it only proves the words exist) and a
  behaviour test proves `append` refuses a v1 file. Mutations on the doc words -> 1 failed each.
- Engine question, answer with evidence: NO. In `engine.py::_apply` the `except AuditWriteError`
  branch only calls `step(..., AUDIT_WRITE_FAILED)` in memory. Test with `audit.append` replaced by
  a counter that raises: exactly 1 attempt (the original event, not `AUDIT_WRITE_FAILED`), and a
  second `evaluate` while TRIPPED makes no attempt; with a torn log on disk the bytes are unchanged
  after two evaluates. Mutation that appends an `AUDIT_WRITE_FAILED` record in that branch -> 1
  failed. No engine change was needed, so there is no "red before" for this part: it is a
  characterization test, not a fix. Mutation removing the `TRIPPED` refusal in `evaluate` survives
  (equivalent for this question: state stays TRIPPED, no state change, so no append).
- Observation, not changed: `Engine.acknowledge()` after a failed audit write calls `append` again
  (it is a new HUMAN_ACK event). If the cause was transient it will log `HUMAN_ACK` from TRIPPED
  with no earlier record of the trip. Owner decision whether that is acceptable.
- `./check.sh`: exit 0, 279 passed (release and ASan/UBSan), ALL_CHECKS_PASSED, audit-gate 0 findings.
