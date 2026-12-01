"""Format v2 verifier: framing, strict parse, `$` rule, integer range (STATUS plan step 3)."""
import sys, pathlib, hashlib, subprocess
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import pytest
from governance import audit

G = "0" * 64


def rawline(seq, prev, event=b"{}", mono=b"1", v=b"2", extra=b""):
    """Hand-made v2 line with a VALID hash, so only the property under test can fail."""
    body = (b'{' + extra + b'"event":' + event + b',"monotonic_ns":' + mono +
            b',"prev_hash":"' + prev.encode() + b'","seq_id":' + str(seq).encode() +
            b',"v":' + v + b',"wall_utc":"x"}')
    h = hashlib.sha256(prev.encode() + body).hexdigest()
    return body[:-1] + b',"entry_hash":"' + h.encode() + b'"}\n', h


def chain(*kw):
    out, prev = [], G
    for i, k in enumerate(kw):
        line, prev = rawline(i, prev, **k)
        out.append(line)
    return b"".join(out)


def verify(tmp_path, data):
    p = tmp_path / "a.jsonl"
    p.write_bytes(data)
    return audit.verify_chain(str(p))


def test_handmade_chain_is_accepted(tmp_path):
    assert verify(tmp_path, chain({}, {}, {})) == (True, "ok, 3 entries")


def test_writer_output_is_accepted_and_every_single_byte_edit_is_rejected(tmp_path):
    p = tmp_path / "a.jsonl"
    for i in range(2):
        audit.append(str(p), {"e": i, "s": "é"})
    raw = p.read_bytes()
    assert audit.verify_chain(str(p))[0] is True
    for i in range(len(raw)):
        bad = bytearray(raw)
        bad[i] ^= 0x01
        p.write_bytes(bytes(bad))
        assert audit.verify_chain(str(p))[0] is False, f"edit at byte {i} accepted"


def test_edit_message_says_mismatch(tmp_path):
    data = chain({}, {"event": b'{"a":1}'}).replace(b'"a":1', b'"a":2')
    ok, msg = verify(tmp_path, data)
    assert not ok and "mismatch" in msg


@pytest.mark.parametrize("name,fn", [
    ("crlf", lambda b: b[:-1] + b"\r\n"),
    ("cr_inside", lambda b: b.replace(b'"event"', b'\r"event"', 1)),
    ("no_final_lf", lambda b: b[:-1]),
    ("torn_cut", lambda b: b[:-20]),
    ("double_lf_blank_line", lambda b: b + b"\n"),
    ("blank_line_in_middle", lambda b: b.replace(b"\n", b"\n\n", 1)),
    ("not_json_line", lambda b: b + b"hello\n"),
])
def test_framing_violations_are_rejected(tmp_path, name, fn):
    ok, msg = verify(tmp_path, fn(chain({}, {})))
    assert ok is False, msg


@pytest.mark.parametrize("name,kw", [
    ("dup_entry_hash_in_body", {"extra": b'"entry_hash":"' + b"a" * 64 + b'",'}),
    ("dup_ordinary_key_two_levels", {"event": b'{"a":{"b":1,"b":2}}'}),
    ("dup_key_top_level", {"extra": b'"v":2,'}),
    ("bare_nan", {"event": b'{"a":NaN}'}),
    ("bare_infinity", {"event": b'{"a":Infinity}'}),
    ("float_overflow", {"event": b'{"a":1e999}'}),
    ("int_above_2_63_minus_1", {"event": b'{"a":9223372036854775808}'}),
    ("int_below_minus_2_63", {"event": b'{"a":-9223372036854775809}'}),
    ("int_above_u64", {"event": b'{"a":99999999999999999999999}'}),
    ("int_in_nested_list", {"event": b'{"a":[[1,{"b":9223372036854775808}]]}'}),
    ("monotonic_ns_out_of_range", {"mono": b"9223372036854775808"}),
    ("v_is_1", {"v": b"1"}),
    ("v_is_string", {"v": b'"2"'}),
    ("v_is_true", {"v": b"true"}),
    ("v_is_2_point_0", {"v": b"2.0"}),
])
def test_bad_body_is_rejected_even_with_a_valid_hash(tmp_path, name, kw):
    ok, msg = verify(tmp_path, chain(kw))
    assert ok is False, msg


def test_missing_v_is_rejected(tmp_path):
    line, _ = rawline(0, G)
    body = line.replace(b',"v":2', b"")
    # re-hash so only the missing key is wrong
    core = body[:body.index(b',"entry_hash"')] + b"}"
    h = hashlib.sha256(G.encode() + core).hexdigest()
    ok, msg = verify(tmp_path, core[:-1] + b',"entry_hash":"' + h.encode() + b'"}\n')
    assert ok is False, msg


@pytest.mark.parametrize("ev", [
    b'{"a":{"$nf":"NaN"}}', b'{"a":{"$nf":"+Inf"}}', b'{"a":{"$nf":"-Inf"}}',
    b'{"a":[1,{"$nf":"NaN"}]}', b'{"a":"NaN"}',
    b'{"a":-0.0,"b":1e308,"c":5e-324}',
])
def test_valid_events_are_accepted(tmp_path, ev):
    assert verify(tmp_path, chain({"event": ev}))[0] is True


@pytest.mark.parametrize("v", [2**63 - 1, -2**63])
def test_int_edges_accepted_and_large_monotonic_exact(tmp_path, v):
    assert verify(tmp_path, chain({"event": b'{"a":%d}' % v}))[0] is True


def test_monotonic_ns_above_2_pow_53_is_accepted_and_exact(tmp_path):
    big = 2**53 + 1
    data = chain({"mono": str(big).encode()})
    assert verify(tmp_path, data)[0] is True
    body, _ = audit.split_line(data)
    assert audit.parse_body(body)["monotonic_ns"] == big      # not rounded to a float


def test_deeply_nested_body_is_rejected_not_crashed(tmp_path):
    ev = b'{"a":' + b"[" * 100000 + b"]" * 100000 + b"}"
    ok, msg = verify(tmp_path, chain({"event": ev}))
    assert ok is False


def test_cli_exit_codes_on_torn_and_bad_logs(tmp_path):
    cmd = [sys.executable, "-m", "governance.audit"]
    p = tmp_path / "a.jsonl"
    p.write_bytes(chain({}, {})[:-5])
    r = subprocess.run(cmd + ["verify", str(p)], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 1 and "Traceback" not in r.stderr
    r = subprocess.run(cmd + ["head", str(p)], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 2 and "Traceback" not in r.stderr
