"""D4: writer input errors are AuditWriteError, raised before anything is written."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import orjson, pytest
from governance import audit

BAD = {
    "pos_2_63": {"x": 2**63},
    "pos_2_64": {"x": 2**64},                 # orjson itself raises TypeError from here
    "neg_below_min": {"x": -2**63 - 1},
    "nested_dict": {"a": {"b": {"c": 2**70}}},
    "in_list": {"a": [1, [2, 2**63]]},
    "in_tuple": {"a": (1, -2**64)},
    "unserializable": {"a": {1, 2}},
    "bytes_value": {"a": b"x"},
    "too_deep": None,                          # filled below
}
deep = cur = {}
for _ in range(5000):
    cur["k"] = {}
    cur = cur["k"]
BAD["too_deep"] = deep


@pytest.mark.parametrize("name", sorted(BAD))
def test_bad_event_raises_audit_write_error_and_writes_nothing(tmp_path, name):
    p = tmp_path / "a.jsonl"
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(p), BAD[name])
    assert not p.exists()              # not even created


@pytest.mark.parametrize("name", sorted(BAD))
def test_bad_event_leaves_existing_log_unchanged(tmp_path, name):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"e": 0})
    before = p.read_bytes()
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(p), BAD[name])
    assert p.read_bytes() == before


@pytest.mark.parametrize("v", [2**63 - 1, -2**63, 0, True])
def test_edge_of_signed_64_bit_range_is_accepted(tmp_path, v):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"x": v})
    assert orjson.loads(p.read_bytes())["event"]["x"] == v
