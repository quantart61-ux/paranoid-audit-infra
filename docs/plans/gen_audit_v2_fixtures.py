"""Generate the audit v2 golden fixtures (docs/STATUS_AND_PLAN.md section 3 step 5).

Usage: python docs/plans/gen_audit_v2_fixtures.py DEST_DIR

Writes one .jsonl per case plus manifest.json (expected verifier result per file).
Deterministic: monotonic_ns and wall_utc are replaced by counters while generating, so two
runs give byte-identical output. Valid records come from governance/audit.py (append);
hand-made lines (which the writer refuses to produce) are built from raw bytes with a correct
entry_hash, so the verifier must reject them for the stated reason, not for a broken hash.
"""
from __future__ import annotations
import json, pathlib, sys, types
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from governance import audit  # noqa: E402

WALL0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
PRE_SUFFIX = ',"entry_hash":"'


class _Fake:
    """Counter-based replacement for audit.time and audit.datetime while generating."""
    def __init__(self):
        self.reset()

    def reset(self, first_mono=1_000_000_000):
        self.n = 0
        self.first_mono = first_mono

    def monotonic_ns(self):
        self.n += 1
        return self.first_mono * self.n

    def now(self, tz=None):
        return WALL0 + timedelta(seconds=self.n)


FAKE = _Fake()
_STUB_TIME = types.SimpleNamespace(monotonic_ns=FAKE.monotonic_ns)
_STUB_DT = types.SimpleNamespace(now=FAKE.now)


def new_file(dest: pathlib.Path, name: str, first_mono=1_000_000_000) -> str:
    FAKE.reset(first_mono)
    p = dest / name
    p.write_bytes(b"")
    return str(p)


def raw_line(prev: str, seq: int, event_json: bytes, extra_before_event: bytes = b"") -> bytes:
    """Hand-made v2 line; keys in sorted order like the writer; hash is correct."""
    body = (b"{" + extra_before_event + b'"event":' + event_json +
            b',"monotonic_ns":%d' % (FAKE.first_mono * (seq + 1)) +
            b',"prev_hash":"' + prev.encode() + b'"' +
            b',"seq_id":%d,"v":2' % seq +
            b',"wall_utc":"' + (WALL0 + timedelta(seconds=seq + 1)).isoformat().encode() + b'"}')
    h = audit._hash_bytes(prev, body)
    return body[:-1] + PRE_SUFFIX.encode() + h.encode() + b'"}\n'


def append_raw(path: str, event_json: bytes, extra: bytes = b"") -> None:
    seq, prev = audit.head(path)
    with open(path, "ab") as f:
        f.write(raw_line(prev, seq + 1, event_json, extra))


def build(dest: pathlib.Path) -> dict:
    cases = {}

    def accept(name, why):
        cases[name] = {"expect": "ACCEPT", "reason": why}

    def reject(name, line, why, msg):
        cases[name] = {"expect": "REJECT", "line": line, "reason": why,
                       "python_message_contains": msg}

    # 1. floats at the edges of the double range
    p = new_file(dest, "floats_edge.jsonl")
    audit.append(p, {"kind": "FLOATS", "negzero": -0.0, "big": 1e308, "tiny": 5e-324})
    audit.append(p, {"kind": "FLOATS2", "list": [-0.0, 1e308, 5e-324]})
    accept("floats_edge.jsonl", "-0.0, 1e308, 5e-324 round-trip as valid floats")

    # 2. float NaN and string "NaN" in one file: different records
    p = new_file(dest, "nan_vs_string.jsonl")
    audit.append(p, {"kind": "X", "v": float("nan")})
    audit.append(p, {"kind": "X", "v": "NaN"})
    lines = pathlib.Path(p).read_bytes().splitlines()
    assert b'"v":{"$nf":"NaN"}' in lines[0] and b'"v":"NaN"' in lines[1]
    accept("nan_vs_string.jsonl", 'float NaN is {"$nf":"NaN"}, the string "NaN" stays a string; '
           "line 1 and line 2 must differ")

    # 3. `$` key: the writer refuses it, so the line is hand-made
    p = new_file(dest, "dollar_key.jsonl")
    audit.append(p, {"kind": "OK"})
    append_raw(p, b'{"$evil":1,"kind":"X"}')
    reject("dollar_key.jsonl", 2, "event has a `$` key other than the exact $nf form", "`$` key")

    # 4. TRIPPED -> HUMAN_ACK -> NORMAL
    p = new_file(dest, "tripped_ack_normal.jsonl")
    audit.append(p, {"kind": "NON_FINITE", "from": "NORMAL", "to": "TRIPPED", "rc": 1, "latency_ns": 10})
    audit.append(p, {"kind": "HUMAN_ACK", "from": "TRIPPED", "to": "RECOVERY_PENDING", "by": "operator"})
    audit.append(p, {"kind": "OK", "from": "RECOVERY_PENDING", "to": "NORMAL", "rc": 0, "latency_ns": 10})
    accept("tripped_ack_normal.jsonl", "valid chain of 3 records for the recovery path")

    # 5. one-byte edit (event value changed, same length)
    p = new_file(dest, "one_byte_edit.jsonl")
    audit.append(p, {"kind": "A", "note": "alpha"})
    audit.append(p, {"kind": "B", "note": "bravo"})
    audit.append(p, {"kind": "C", "note": "delta"})
    data = bytearray(pathlib.Path(p).read_bytes())
    i = data.index(b"bravo")
    data[i] = ord("c")
    pathlib.Path(p).write_bytes(bytes(data))
    reject("one_byte_edit.jsonl", 2, "one byte in record 2 changed (bravo -> cravo)", "entry_hash mismatch")

    # 6. torn last line
    p = new_file(dest, "torn_last_line.jsonl")
    audit.append(p, {"kind": "A"})
    audit.append(p, {"kind": "B"})
    data = pathlib.Path(p).read_bytes()
    pathlib.Path(p).write_bytes(data[:-20])
    reject("torn_last_line.jsonl", 2, "last line cut: no 0x0A at end of file", "torn line")

    # 7. CRLF line
    p = new_file(dest, "crlf_line.jsonl")
    audit.append(p, {"kind": "A"})
    audit.append(p, {"kind": "B"})
    lines = pathlib.Path(p).read_bytes().split(b"\n")   # [l1, l2, b""]
    pathlib.Path(p).write_bytes(lines[0] + b"\n" + lines[1] + b"\r\n")
    reject("crlf_line.jsonl", 2, "line 2 ends with 0x0D 0x0A", "0x0D")

    # 8. duplicate entry_hash key: one inside the body, one as the real suffix
    p = new_file(dest, "dup_entry_hash.jsonl")
    audit.append(p, {"kind": "A"})
    append_raw(p, b'{"kind":"B"}', extra=b'"entry_hash":"' + b"0" * 64 + b'",')
    reject("dup_entry_hash.jsonl", 2, "entry_hash key appears inside the body as well as at the end",
           "entry_hash key inside body")

    # 9. duplicate ordinary key two levels deep
    p = new_file(dest, "dup_nested_key.jsonl")
    audit.append(p, {"kind": "A"})
    append_raw(p, b'{"a":{"b":{"x":1,"x":2}},"kind":"B"}')
    reject("dup_nested_key.jsonl", 2, 'key "x" twice inside event.a.b', "duplicate key")

    # 10. monotonic_ns above 2^53, must be preserved exactly
    big = 2**53 + 1
    p = new_file(dest, "monotonic_above_2p53.jsonl", first_mono=big)
    audit.append(p, {"kind": "A"})
    assert (b'"monotonic_ns":%d' % big) in pathlib.Path(p).read_bytes()
    accept("monotonic_above_2p53.jsonl", "monotonic_ns of line 1 is 2^53+1; verifiers must keep it exact")
    cases["monotonic_above_2p53.jsonl"]["check"] = {"line": 1, "field": "monotonic_ns",
                                                    "value_str": str(big)}

    # 11. integer above 2^63-1, hand-made (the writer refuses it)
    p = new_file(dest, "int_above_2p63.jsonl")
    audit.append(p, {"kind": "A"})
    append_raw(p, b'{"kind":"B","n":9223372036854775808}')
    reject("int_above_2p63.jsonl", 2, "event integer 2^63 is outside the signed 64-bit range",
           "64-bit")

    # 12-13. float literal that overflows the double range (float("1e999") is inf); hand-made,
    # hash correct, so the rejection must come from the number parser and not from the hash
    for name, lit in (("float_overflow_literal.jsonl", b"1e999"),
                      ("float_overflow_negative.jsonl", b"-1e999")):
        p = new_file(dest, name)
        audit.append(p, {"kind": "A"})
        append_raw(p, b'{"kind":"B","n":' + lit + b"}")
        reject(name, 2, "event float literal %s overflows the double range" % lit.decode(),
               "float out of range")
    return cases


def main(argv) -> int:
    if len(argv) != 2:
        print("usage: gen_audit_v2_fixtures.py DEST_DIR", file=sys.stderr)
        return 2
    dest = pathlib.Path(argv[1])
    dest.mkdir(parents=True, exist_ok=True)
    saved = audit.time, audit.datetime
    audit.time, audit.datetime = _STUB_TIME, _STUB_DT
    try:
        cases = build(dest)
    finally:
        audit.time, audit.datetime = saved
    manifest = {"format": "audit-v2-golden", "files": dict(sorted(cases.items()))}
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(f"wrote {len(cases)} fixtures + manifest.json to {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
