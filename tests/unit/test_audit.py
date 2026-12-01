import sys, pathlib, math
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import orjson, pytest
from hypothesis import given, settings, strategies as st
from governance import audit

def lines(p):
    return p.read_bytes().splitlines()

def test_orjson_really_drops_nan():
    # chứng minh lý do tồn tại của sanitize()
    assert orjson.dumps({"x": float("nan")}) == b'{"x":null}'

def test_sanitize_encodes_non_finite_as_strings():
    out = audit.sanitize({"a": math.nan, "b": [math.inf, -math.inf, 1.5]})
    assert out == {"a": {"$nf": "NaN"}, "b": [{"$nf": "+Inf"}, {"$nf": "-Inf"}, 1.5]}

def test_nan_survives_in_log(tmp_path):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"value": math.nan})
    rec = orjson.loads(lines(p)[0])
    assert rec["event"]["value"] == {"$nf": "NaN"}

def test_chain_links_and_verifies(tmp_path):
    p = tmp_path / "a.jsonl"
    r0 = audit.append(str(p), {"e": 1})
    r1 = audit.append(str(p), {"e": 2})
    assert r0["prev_hash"] == audit.GENESIS and r1["prev_hash"] == r0["entry_hash"]
    assert [r0["seq_id"], r1["seq_id"]] == [0, 1]
    assert audit.verify_chain(str(p))[0] is True

def test_edit_is_detected(tmp_path):
    p = tmp_path / "a.jsonl"
    for i in range(3):
        audit.append(str(p), {"e": i})
    p.write_bytes(p.read_bytes().replace(b'"e":1', b'"e":9'))
    ok, msg = audit.verify_chain(str(p))
    assert ok is False and "mismatch" in msg

def test_deleted_line_is_detected(tmp_path):
    p = tmp_path / "a.jsonl"
    for i in range(3):
        audit.append(str(p), {"e": i})
    ls = lines(p)
    p.write_bytes(b"\n".join([ls[0], ls[2]]) + b"\n")
    assert audit.verify_chain(str(p))[0] is False

def test_reordered_lines_detected(tmp_path):
    p = tmp_path / "a.jsonl"
    for i in range(3):
        audit.append(str(p), {"e": i})
    ls = lines(p)
    p.write_bytes(b"\n".join([ls[1], ls[0], ls[2]]) + b"\n")
    assert audit.verify_chain(str(p))[0] is False

def test_append_resumes_chain_after_restart(tmp_path):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"e": 0})
    audit.append(str(p), {"e": 1})   # lần gọi mới đọc lại đuôi từ file
    assert audit.verify_chain(str(p)) == (True, "ok, 2 entries")

def test_write_failure_raises_audit_error(tmp_path):
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(tmp_path / "no_such_dir" / "a.jsonl"), {"e": 1})

def test_file_is_private(tmp_path):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"e": 1})
    assert (p.stat().st_mode & 0o777) == 0o600

vals = st.one_of(st.integers(-10**9, 10**9), st.floats(allow_nan=True, allow_infinity=True),
                 st.text(max_size=20))

@settings(max_examples=100, deadline=None)
@given(st.lists(st.dictionaries(st.text(min_size=1, max_size=8).filter(lambda k: not k.startswith("$")), vals, max_size=4), min_size=1, max_size=15))
def test_any_events_produce_valid_chain(tmp_path_factory, events):
    p = tmp_path_factory.mktemp("h") / "a.jsonl"
    for e in events:
        audit.append(str(p), e)
    assert audit.verify_chain(str(p)) == (True, f"ok, {len(events)} entries")
