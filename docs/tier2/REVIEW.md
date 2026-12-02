# Tier 2 SPEC.md checked against Tier 1 code (2026-12-02)

`SPEC.md` section 0 says: if the spec conflicts with Tier 1 code or fixtures, stop and ask.
Checked against `main` (`governance/audit.py`, `governance/breaker.py`,
`tests/fixtures/audit_v2/`). Matches and conflicts below. The conflicts are open until the
owner decides; no Tier 2 code is written before that.

## Matches (read in code)
- Genesis `prev_hash` = 64 `'0'` (`audit.GENESIS`); first `seq_id` = 0; then +1 with no gaps
  (`verify_chain`).
- Framing: final 0x0A required, any 0x0D rejected, a single 0x0A per line, suffix
  `,"entry_hash":"<64 hex>"}` anchored at the true end (`\Z`), body = bytes before the
  suffix + `}`, hash = sha256(ascii(prev_hash) + body), checked BEFORE parsing (`split_line`,
  `_hash_bytes`).
- Parser: duplicate keys rejected at any depth, `NaN`/`Infinity` literals rejected, a float
  that overflows rejected, integers exact and limited to signed 64 bits (bool is not an int),
  `$` keys rejected except the exact one-key `{"$nf": "NaN"|"+Inf"|"-Inf"}` (`parse_body`,
  `_check_body_values`).
- `v` must be the integer 2.
- 13 fixtures + `manifest.json` in `tests/fixtures/audit_v2/`.
- Breaker: 4 states; `HARD_FAULTS` (incl. `NON_FINITE`) -> TRIPPED; HUMAN_ACK -> RECOVERY_PENDING;
  `Config.clean_k = 5` (`breaker.py`).

## Conflicts / gaps (owner decision needed)
1. **monotonic_ns ordering.** SPEC 3.2.6 requires `monotonic_ns` to be non-decreasing. Tier 1
   does NOT check it, and `time.monotonic_ns()` restarts at each boot, so a real log that spans
   a reboot would pass Tier 1 and fail Tier 2. That breaks "match the Python verifier".
   Proposal: do not reject; at most a warning.
2. **`entry_hash` inside the body.** Tier 1 rejects only a TOP-LEVEL `entry_hash` key in the body.
   SPEC 3.2.2 can be read as "any depth"; that would reject an event that legitimately contains
   a key named `entry_hash`. Proposal: top level only, as in Tier 1.
3. **REBASELINE.** In Tier 1, `risk_cli rebaseline` moves the old log aside and starts a NEW log
   whose first record (seq 0, genesis prev_hash) is REBASELINE. If Tier 2 ingests that into the
   same `stream_id`, seq 0 already exists with other bytes -> 409 `CONFLICT_TAMPER`. SPEC does not
   say what to do. Proposal: a rebaseline is a new stream (or a new segment of the stream) linked
   to the old one; never an overwrite.
4. **Where breaker state comes from.** SPEC 4.1 re-runs a BreakerStateMachine. Tier 1's `step`
   also depends on time (`now_ns`, a window of `recent` results, `Config`), and not every input of
   `step` is in the log. Tier 1 already logs each transition with `from` and `to`, and each RUN
   with its `state`. Proposal: Tier 2 takes the state from those records and only CHECKS that
   each transition is legal (e.g. TRIPPED -> NORMAL never), instead of recomputing it.
5. **Error codes.** SPEC names codes (`TORN_LINE`, `CRLF_REJECTED`, ...); Tier 1 has messages
   only (the manifest has `python_message_contains`). Fine, but the 13/13 test must compare
   accept/reject and the line number, plus a mapping code -> fixture, not the message text.
6. **Order of checks.** Tier 1 checks, per line: 0x0A at end, 0x0D, extra 0x0A, suffix, hash,
   then parse. SPEC lists 0x0D before the final 0x0A. A line with both reports a different reason;
   the line number is the same. Proposal: follow Tier 1's order.

## Owner decisions (2026-12-02)
1. monotonic_ns: never reject when it goes down (reboot); report a warning `MONOTONIC_RESET`.
   Type is still enforced: an integer in the signed 64-bit range, kept exact (BigInt).
2. `entry_hash` inside the body: rejected at the TOP level only, as in Tier 1.
3. REBASELINE: the new Tier 1 log is a NEW `stream_id`, with a nullable `parent_stream_id`
   pointing at the old stream. Primary key stays `(stream_id, seq_id)`.
4. Breaker state: read from the `from` / `to` / `state` fields Tier 1 already logs; Tier 2 only
   audits each transition (e.g. TRIPPED -> NORMAL forbidden, TRIPPED -> RECOVERY_PENDING only on
   HUMAN_ACK) and reports `INVALID_BREAKER_TRANSITION`. `HashChainVerifier` is independent of
   `BreakerStateMachine`: fixtures that test only the log v2 format never go through breaker logic.
5. 13/13 fixture test asserts THREE things per fixture: ACCEPT/REJECT, the failing line number,
   and the exact typed `DomainError` code expected for that fixture's reason. No comparison of
   message text with Tier 1. Note: Tier 2's copy of the fixtures and `manifest.json` must stay
   byte-identical to Tier 1 (sha256-checked), so the expected codes live in a separate Tier 2 file
   (e.g. `fixtures/audit_v2.expected_codes.json`, one code per fixture file), and a test fails
   if a fixture has no expected code.
6. Order of checks per line: as in Tier 1 (final 0x0A, 0x0D, extra 0x0A, suffix, hash, parse).

These decisions override SPEC.md where they differ.
