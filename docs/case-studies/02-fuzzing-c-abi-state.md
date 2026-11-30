# Case study 2: fuzzing the C ABI found two bugs that hand-written tests and sanitizers missed

## Symptom
`tests/unit/test_fuzz_abi.py` (hypothesis, random bytes for the state struct) failed 2 of 14 tests:
- `test_welford_variance_random_state`: `welford_variance` returned status 0 (OK) with a
  negative variance (-1.012e-320). Minimal failing state found by hypothesis: count = 2^56,
  mean = 0, m2 = about -7.3e-304 (a tiny negative double).
- `test_neumaier_counter_saturation_rejected`: with count = 2^64-1, `neumaier_add` returned 0
  (OK) instead of rejecting. The counter wraps to 0 and the library carries on.

## Why the existing safety nets did not catch it
- Hand-written tests only built states through the public API, and the API cannot produce a
  negative m2 or a saturated counter in practice.
- ASan+UBSan ran clean (`san_exit=0`, no "runtime error" lines) because neither bug is
  undefined behaviour; both are wrong answers returned as success.
- The matching Welford saturation test passed before the fix. My reading (not separately
  verified): count+1 wraps to 0, the division by zero gives inf, and the existing isfinite
  check rejected it by accident. A test that passes for the wrong reason protects nothing.

## Root cause
The struct crosses a C ABI, so the caller owns the bytes. Python (or a corrupted or
deserialized file) can hand over any bit pattern. The library validated its inputs (x) but
trusted its state (count, mean, m2). Fail-closed has to cover the state too.

## Fix
- `welford.cpp::check_state` rejects non-finite mean or m2 and negative m2 (status 2,
  INVARIANT_BREACH).
- `welford_update` and `neumaier_add` reject count == UINT64_MAX before touching the state.
Result: 14/14 fuzz tests pass; the full suite passes in release and under ASan+UBSan, with
zero "runtime error" lines.

## Honest scope
These states cannot be produced through normal use of the API. This is hardening against a
corrupted or forged struct, not the fix for a production incident.

## What it does not cover
- The fuzzer does not lie about buffer lengths (n larger than the real buffer) because that
  would read out of bounds; the ABI trusts the caller for pointer and length.
- hypothesis draws random inputs; it is not coverage-guided like libFuzzer.
- Only 500 to 600 examples per test.

## What I got wrong along the way
I predicted UBSan would report a division by zero for the saturated Welford counter. It did
not. Predictions are hypotheses; the measurement is the evidence.

## If I did it again
Write the "state is untrusted" tests when the ABI was designed, and add a checksum or
version-and-bounds field to the struct instead of validating every field by hand.

## Questions an interviewer could ask (answer in your own words)
1. Why did sanitizers and unit tests both pass while the code was wrong?
2. Is this a real bug or a theoretical one? How would you answer honestly?
3. What does "fail closed" mean for a library, not only for a service?
