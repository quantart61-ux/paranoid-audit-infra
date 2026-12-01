"""D3 / T13: float NaN and the string "NaN" are different records; `$` keys are reserved.
Writer: non-finite floats become {"$nf": ...}; any `$` key at any depth is AuditWriteError.
Verifier: any `$` key other than exactly {"$nf": "NaN"|"+Inf"|"-Inf"} is rejected."""
import sys, pathlib, hashlib, math
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import orjson, pytest
from governance import audit
from test_audit_v2_verifier import chain, verify


def event_of(p):
    return orjson.loads(p.read_bytes().splitlines()[-1])["event"]


@pytest.mark.parametrize("value,enc", [(math.nan, "NaN"), (math.inf, "+Inf"), (-math.inf, "-Inf")])
def test_non_finite_float_is_encoded_as_nf_object(tmp_path, value, enc):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"x": value, "y": [value, (value,)], "z": {"w": value}})
    assert event_of(p) == {"x": {"$nf": enc}, "y": [{"$nf": enc}, [{"$nf": enc}]],
                           "z": {"w": {"$nf": enc}}}
    assert audit.verify_chain(str(p))[0] is True


def test_float_nan_and_string_nan_make_different_records(tmp_path):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"v": math.nan})
    audit.append(str(p), {"v": "NaN"})
    a, b = [orjson.loads(x)["event"] for x in p.read_bytes().splitlines()]
    assert a == {"v": {"$nf": "NaN"}} and b == {"v": "NaN"} and a != b
    assert audit.verify_chain(str(p)) == (True, "ok, 2 entries")


@pytest.mark.parametrize("name,ev", [
    ("top", {"$a": 1}),
    ("only_dollar", {"$": 1}),
    ("nested_dict", {"a": {"b": {"$c": 1}}}),
    ("in_list", {"a": [1, {"$c": 1}]}),
    ("in_tuple", {"a": (1, {"$c": 1})}),
    ("list_in_list", {"a": [[{"$c": 1}]]}),
    ("user_forged_nf", {"a": {"$nf": "NaN"}}),
    ("user_forged_nf_str", {"$nf": "x"}),
    ("non_str_key_becomes_dollar", {"a": {"$1": 1}}),
])
def test_dollar_key_is_rejected_before_anything_is_written(tmp_path, name, ev):
    p = tmp_path / "a.jsonl"
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(p), ev)
    assert not p.exists()
    audit.append(str(p), {"ok": 1})
    before = p.read_bytes()
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(p), ev)
    assert p.read_bytes() == before


def test_keys_that_merely_contain_a_dollar_are_fine(tmp_path):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"a$b": 1, "cost$": 2, "x": {"y$": 3}})
    assert audit.verify_chain(str(p))[0] is True


@pytest.mark.parametrize("ev", [
    b'{"a":{"$nf":"nan"}}', b'{"a":{"$nf":"Infinity"}}', b'{"a":{"$nf":1}}',
    b'{"a":{"$nf":null}}', b'{"a":{"$nf":"NaN","x":1}}', b'{"a":{"$other":1}}',
    b'{"$x":1}', b'{"a":[{"$other":"NaN"}]}', b'{"a":[[{"b":{"$nf":"NaN","c":2}}]]}',
    b'{"a":{"$":1}}', b'{"a":{"$nf":["NaN"]}}',
])
def test_dollar_keys_other_than_the_exact_nf_form_are_rejected(tmp_path, ev):
    ok, msg = verify(tmp_path, chain({"event": ev}))
    assert ok is False, msg




def test_non_string_keys_are_stringified_not_crashed(tmp_path):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"a": {1: 2, 2.5: 3}})
    assert event_of(p) == {"a": {"1": 2, "2.5": 3}}
