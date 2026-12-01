"""Golden fixtures for audit log v2. Owner step: generate the fixtures into
tests/fixtures/audit_v2/ with docs/plans/gen_audit_v2_fixtures.py, then copy this file to
tests/unit/. Missing fixtures FAIL the test (never skipped)."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import pytest
from governance import audit

FIX = pathlib.Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "audit_v2"
MANIFEST = FIX / "manifest.json"


def _load():
    assert MANIFEST.is_file(), f"missing {MANIFEST}: generate the fixtures first"
    m = json.loads(MANIFEST.read_text())
    assert m["format"] == "audit-v2-golden"
    return m["files"]


def test_manifest_lists_exactly_the_fixture_files():
    files = _load()
    on_disk = {p.name for p in FIX.glob("*.jsonl")}
    assert on_disk == set(files), (on_disk ^ set(files))
    assert len(files) == 11


@pytest.mark.parametrize("name", sorted(_load()) if MANIFEST.is_file() else ["<missing manifest>"])
def test_fixture_matches_manifest(name):
    spec = _load()[name]
    ok, msg = audit.verify_chain(str(FIX / name))
    if spec["expect"] == "ACCEPT":
        assert ok is True, msg
    else:
        assert spec["expect"] == "REJECT"
        assert ok is False, f"{name} must be rejected ({spec['reason']})"
        assert msg.startswith(f"line {spec['line']}: "), msg
        assert spec["python_message_contains"] in msg, msg


def test_nan_float_and_string_nan_are_different_records():
    lines = (FIX / "nan_vs_string.jsonl").read_bytes().splitlines()
    assert len(lines) == 2
    assert b'"v":{"$nf":"NaN"}' in lines[0]
    assert b'"v":"NaN"' in lines[1]


def test_monotonic_above_2p53_is_preserved_exactly():
    spec = _load()["monotonic_above_2p53.jsonl"]["check"]
    line = (FIX / "monotonic_above_2p53.jsonl").read_bytes().splitlines()[spec["line"] - 1]
    body, _ = audit.split_line(line + b"\n")
    rec = audit.parse_body(body)
    assert rec[spec["field"]] == int(spec["value_str"]) == 2**53 + 1
    assert b'"%s":%s' % (spec["field"].encode(), spec["value_str"].encode()) in line
