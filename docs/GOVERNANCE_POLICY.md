# FAIL-CLOSED GOVERNANCE
1. Circuit breaker: pure function step(state, event, now_ns) -> (state, action), see governance/breaker.py.
   NORMAL -> DEGRADED after slow_n of last window_m soft-slow evals. DEGRADED -> NORMAL after clean_k clean evals.
   Any hard fault -> TRIPPED. TRIPPED -> RECOVERY_PENDING only on HUMAN_ACK. RECOVERY_PENDING -> NORMAL after clean_k clean evals; any slow/fault -> TRIPPED.
   Thresholds are defaults chosen by the author, adjustable.
2. Audit log: governance/audit.py. JSONL, flock + O_APPEND, fsync per entry, mode 0600.
   Fields: seq_id, monotonic_ns, wall_utc, event, prev_hash, entry_hash (SHA-256 chain).
   NaN/Inf encoded as strings because orjson writes null. Write failure raises AuditWriteError -> caller must feed AUDIT_WRITE_FAILED to the breaker.
   verify_chain detects edit, deletion, reorder. It cannot detect a full recompute by someone with write access.
   Anchoring: `python -m governance.audit head FILE` prints the last seq and hash; store it outside the log and check with `verify FILE --expect-head HASH`. This detects tail truncation, which a bare chain cannot.
