"""Format v2 writer: version field, genesis, byte hash, line framing (STATUS plan step 3)."""
import sys, pathlib, hashlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import orjson, pytest
from governance import audit

SUFFIX = b',"entry_hash":"'


def first_line(tmp_path, event=None):
    p = tmp_path / "a.jsonl"
    rec = audit.append(str(p), event or {"e": 1})
    return p, rec, p.read_bytes()


def test_every_record_has_v2_and_first_prev_is_64_zero_chars(tmp_path):
    p, rec, _ = first_line(tmp_path)
    audit.append(str(p), {"e": 2})
    recs = [orjson.loads(x) for x in p.read_bytes().splitlines()]
    assert [r["v"] for r in recs] == [2, 2]
    assert recs[0]["prev_hash"] == "0" * 64 and len("0" * 64) == 64
    assert recs[1]["prev_hash"] == recs[0]["entry_hash"]


def test_line_is_body_bytes_plus_suffix_and_hash_is_over_ascii_prev_plus_body(tmp_path):
    _, rec, raw = first_line(tmp_path, {"b": 1, "a": [1.5, "x"]})
    body_dict = {k: v for k, v in rec.items() if k != "entry_hash"}
    body = orjson.dumps(audit.sanitize(body_dict), option=orjson.OPT_SORT_KEYS)
    h = hashlib.sha256(b"0" * 64 + body).hexdigest()
    assert rec["entry_hash"] == h
    assert raw == body[:-1] + SUFFIX + h.encode() + b'"}' + b"\n"
    assert orjson.loads(raw) == rec


def test_line_ends_with_exactly_one_lf_and_has_no_cr(tmp_path):
    p, _, _ = first_line(tmp_path)
    audit.append(str(p), {"s": "line\nbreak\r and  "})   # escaped inside JSON
    raw = p.read_bytes()
    assert raw.count(b"\n") == 2 and raw.endswith(b"\n") and not raw.endswith(b"\n\n")
    assert b"\r" not in raw


def test_head_matches_returned_record(tmp_path):
    p, rec, _ = first_line(tmp_path)
    assert audit.head(str(p)) == (0, rec["entry_hash"])


def test_old_v1_tail_is_refused_not_extended(tmp_path):
    p = tmp_path / "a.jsonl"
    v1 = (b'{"entry_hash":"' + b"a" * 64 + b'","event":{"e":1},"monotonic_ns":1,'
          b'"prev_hash":"' + b"0" * 64 + b'","seq_id":0,"wall_utc":"x"}\n')
    p.write_bytes(v1)
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(p), {"e": 2})
    assert p.read_bytes() == v1


@pytest.mark.parametrize("tail", [b"\n", b"\r\n", b"{}\n"])
def test_tail_that_is_not_a_v2_record_is_refused(tmp_path, tail):
    p, _, raw = first_line(tmp_path)
    p.write_bytes(raw + tail)
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(p), {"e": 2})


def framed(body: bytes, prev="0" * 64) -> bytes:
    """Hand-made v2 line around arbitrary body bytes (hash is valid)."""
    h = hashlib.sha256(prev.encode() + body).hexdigest()
    return body[:-1] + SUFFIX + h.encode() + b'"}\n'


GOOD_BODY = (b'{"event":{},"monotonic_ns":1,"prev_hash":"' + b"0" * 64 +
             b'","seq_id":0,"v":2,"wall_utc":"x"}')


def test_framed_helper_makes_an_acceptable_tail(tmp_path):
    p = tmp_path / "a.jsonl"
    p.write_bytes(framed(GOOD_BODY))
    assert audit.head(str(p))[0] == 0


@pytest.mark.parametrize("name,body", [
    ("dup_key_top", GOOD_BODY.replace(b'"v":2', b'"v":2,"v":2')),
    ("dup_key_nested", GOOD_BODY.replace(b'"event":{}', b'"event":{"a":{"b":1,"b":2}}')),
    ("bare_nan", GOOD_BODY.replace(b'"event":{}', b'"event":{"a":NaN}')),
    ("bare_infinity", GOOD_BODY.replace(b'"event":{}', b'"event":{"a":-Infinity}')),
    ("float_overflow", GOOD_BODY.replace(b'"event":{}', b'"event":{"a":1e999}')),
    ("entry_hash_in_body", GOOD_BODY.replace(b'"event":{}', b'"entry_hash":"x","event":{}')),
    ("seq_id_is_string", GOOD_BODY.replace(b'"seq_id":0', b'"seq_id":"0"')),
    ("seq_id_is_bool", GOOD_BODY.replace(b'"seq_id":0', b'"seq_id":true')),
    ("body_is_list", b"[1]"),
    ("cr_inside_body", GOOD_BODY.replace(b'{"event"', b'{\r"event"')),
    ("invalid_utf8", GOOD_BODY.replace(b'"x"', b'"\xff"')),
])
def test_tail_with_a_malformed_body_is_refused(tmp_path, name, body):
    p = tmp_path / "a.jsonl"
    p.write_bytes(framed(body))
    with pytest.raises(audit.AuditWriteError):
        audit.head(str(p))
