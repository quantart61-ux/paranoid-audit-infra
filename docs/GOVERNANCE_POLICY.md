# FAIL-CLOSED GOVERNANCE
1. Circuit breaker: pure function step(state, event, now_ns) -> (state, action), see governance/breaker.py.
   NORMAL -> DEGRADED after slow_n of last window_m soft-slow evals. DEGRADED -> NORMAL after clean_k clean evals.
   Any hard fault -> TRIPPED. TRIPPED -> RECOVERY_PENDING only on HUMAN_ACK. RECOVERY_PENDING -> NORMAL after clean_k clean evals; any slow/fault -> TRIPPED.
   Thresholds are defaults chosen by the author, adjustable.
2. Audit log (format v2): governance/audit.py. JSONL, flock + O_APPEND, fsync per entry, mode 0600; the parent directory is fsynced before the first record of an empty file.
   Record = one JSON object per line with keys seq_id, monotonic_ns, wall_utc, event, prev_hash, v (always 2), plus entry_hash.
   Hash: body_bytes = orjson.dumps(record without entry_hash, OPT_SORT_KEYS); entry_hash = sha256(prev_hash as ASCII || body_bytes); the first prev_hash is 64 ASCII '0' characters.
   Line framing (identical in every language): the line is body_bytes[:-1] + `,"entry_hash":"<64 hex>"}` + one 0x0A. A line must end with exactly one 0x0A (no 0x0A at end of file = torn line); any 0x0D byte is rejected; blank lines are rejected. The verifier strips that 0x0A, matches the suffix anchored at the absolute end (Python `\Z`, never `$`), rebuilds body_bytes = line[:match.start()] + `}`, checks the hash on those raw bytes, and only then parses body_bytes. It never re-serializes.
   Verifier parse: stdlib json with duplicate keys rejected at any depth, bare NaN/Infinity rejected, overflowing floats (1e999) rejected, integers kept exact (orjson.loads would turn integers above 64 bits into floats; do not use it here). The body must be an object without an entry_hash key and with v == 2.
   Integers: the writer rejects, and the verifier rejects, any integer outside [-2^63, 2^63-1]. Readers must parse integers exactly (monotonic_ns passes 2^53 after about 104 days of uptime).
   Non-finite floats are written as the one-key object {"$nf": "NaN" | "+Inf" | "-Inf"}, so a float NaN and the string "NaN" are different records. Any event key starting with `$`, at any depth (dicts in dicts, lists, tuples), is rejected by the writer (AuditWriteError). The verifier rejects any object with a `$` key except exactly the one-key {"$nf": <one of those three strings>} form.
   Errors: every writer problem (OSError, undecodable event, integer out of range, `$` key, nesting too deep, torn or undecodable tail, a v1 tail) raises AuditWriteError before anything is written; the caller must feed AUDIT_WRITE_FAILED to the breaker in memory and must NOT try to log that transition to the broken file. The log is never auto-truncated or repaired; a human inspects it.
   Tail read: if the file is not empty and its last byte is not 0x0A, AuditWriteError. Otherwise it reads backwards in chunks (4 KiB, doubling when a record is longer), so the cost does not grow with the file length.
   verify_chain detects edit, deletion, reorder and malformed lines. It cannot detect a full recompute by someone with write access.
   Anchoring: `python -m governance.audit head FILE` prints the last seq and hash; store it outside the log and check with `verify FILE --expect-head HASH`. This detects tail truncation, which a bare chain cannot. On a torn or undecodable log, `head` prints an error and exits 2; `verify` exits 1.
   Writer rules added after review: a short os.write (fewer bytes than the line) is an AuditWriteError and leaves a torn tail that the next append refuses; `head` holds LOCK_SH while reading the tail; two event keys that become the same string after str() (e.g. 1 and "1") are an AuditWriteError.
   v1 logs: `append` on a file whose last line is not a v2 record raises AuditWriteError (fail-closed). Nothing is converted, truncated or repaired, so a v1 log cannot be extended: start a new file for v2 records and keep the old file as it is.
   Known residuals (not fixed): tuples and lists give the same record.

3. Real path: `python -m governance.risk_cli` (governance/risk_cli.py; plan step 6, G1).
   - `run --losses FILE|- --alpha A --log LOG [--state STATE]`: one decimal number per line (`[+-]digits[.digits][e+-digits]`). A line that is not such a number (text, empty, `nan`, `1_0`, `1,2`, a header, bad UTF-8) is never skipped or guessed: it becomes NaN, the kernel rejects it (rc 1), the breaker goes TRIPPED. `1e999` becomes inf and is rejected the same way. `--alpha` must be finite with 0 < alpha < 1, else exit 2 and nothing is touched.
   - Every run appends one `RUN` record (input_sha256, alpha, n, bad_lines, result kind, var, es, state, action) to LOG, in addition to the transition records the engine writes. If any append fails, the breaker goes TRIPPED in memory, nothing is served (`var none`), no `head` line is printed, exit 20.
   - STATE (JSON, v 1: state, recent, clean_streak, last_change_ns, write_failure) is read before and written after each run: temp file in the same directory, fsync, rename, fsync of the directory; an exclusive non-blocking lock on `STATE.lock` stops two runs from overwriting each other (busy = exit 20). A missing STATE is a fresh NORMAL only if LOG is absent or empty; if LOG already has bytes, the state was lost: TRIPPED, a `STATE_MISSING` record is logged, and `ack` is needed like for any TRIPPED. An unreadable or invalid STATE is TRIPPED (never NORMAL), is logged as `STATE_UNREADABLE`, and the file is replaced by a valid TRIPPED state. A pending audit write failure is saved in STATE so that a later `ack` can back-fill it. If STATE cannot be saved, exit 20 and nothing is served. Without `--state` nothing persists between runs.
   - `ack --log LOG --state STATE --by NAME`: Engine.acknowledge on the saved state (TRIPPED -> RECOVERY_PENDING, back-fill first if a write failure is pending). Exit 0 if done and logged; 20 if the log write failed (state stays TRIPPED); 2 if the state is not TRIPPED or NAME is empty.
   - `verify --log LOG [--expect-head HASH]`: verify_chain. Exit 0 ok; 20 if verification fails or the log cannot be read.
   - After a successful write the commands print `head SEQ HASH` (the real tail of LOG). Store it outside the log (see Anchoring).
   - Exit codes of `run`:

     | Code | Meaning |
     |---|---|
     | 0 | ALLOW (NORMAL): var and es printed |
     | 10 | DEGRADE (DEGRADED, CAP_EXPOSURE): var and es printed, the caller must cap exposure |
     | 20 | TRIPPED, RECOVERY_PENDING, REFUSE (NO_NEW_EXPOSURE), or any failure to log, save state, lock, or load the C library: `var none`, `es none` |
     | 2 | bad invocation (arguments, unreadable losses file, `ack` on a state that is not TRIPPED) |

   - Known residuals: deleting STATE and LOG together (or pointing `--state` at a new path with a new LOG) still gives a fresh NORMAL; the engine's default deadlines (soft 1 ms, hard 10 ms) apply, so a very large input trips the breaker by latency (n = 1e6 measured 18.9 ms in the kernel alone, 2026-12-01); `monotonic_ns` in STATE is not comparable across reboots (it is stored, not used in decisions); the RUN record's `input_sha256` is the SHA-256 of the exact input bytes read.
