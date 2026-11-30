# Case study 1: orjson turns NaN and Inf into null

## Symptom
`orjson.dumps({"loss": float("inf")})` returns `b'{"loss":null}'`. Nothing raises. An audit
record that was supposed to say "the loss was infinite" says "the loss was missing".

## Why it matters
The audit log exists to prove what happened when the circuit breaker tripped. The trip is
usually caused by a NaN or Inf. If the log silently rewrites that value to null, the
evidence of the cause is gone, and the hash chain still verifies because it hashes the
already-corrupted bytes.

## Root cause
JSON has no representation for NaN or Infinity. orjson follows the standard and emits null
instead of raising. It is documented behaviour, not a bug, but it is the wrong default for
a forensic log.

## How it was found
A cross-review of the draft spec (written by one AI, audited by another) listed it as a
defect: the spec said to log with orjson, and the reviewer pointed out that orjson writes
NaN and Inf as null. It was then confirmed on the real machine and locked in by
`tests/unit/test_audit.py::test_orjson_really_drops_nan`, which asserts the raw library
behaviour, so the reason for the workaround is itself under test.

## Fix
`governance/audit.py::sanitize` walks the event (dicts, lists, tuples, floats) and replaces
non-finite floats with the strings "NaN", "+Inf" and "-Inf" before serialization. The hash
is computed over the sanitized canonical bytes, so the chain covers the real evidence.
Proof: benchmark 3 prints `orjson={"loss":null}` for the naive path and `logged=+Inf,
chain_ok=True` for this repo.

## Guard against regressions
`audit-gate` rule AG003 flags `orjson.dumps` calls in Python files that contain no
sanitize/finite step (it resolves `import orjson as oj` through the `ast` module).

## What it does not cover
- `sanitize` only recurses into dict, list, tuple and float. Any other type is passed
  through unchanged and untested.
- AG003 only checks that the file mentions a sanitize or finite step somewhere, not that
  it runs on the value being dumped.

## If I did it again
Make the serializer reject non-finite floats outright (raise or return an error code)
instead of encoding them, and decide separately how to record the fact that one occurred.

## Questions an interviewer could ask (answer in your own words)
1. Why does the hash chain not catch this problem?
2. Why encode as strings rather than dropping the field or raising?
3. How would you find this bug in a code base you did not write?
