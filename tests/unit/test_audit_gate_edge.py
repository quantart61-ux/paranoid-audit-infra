import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness import audit_gate

EDGE = ROOT / "tests" / "fixtures" / "edge"
EXPECTED = {
    ("abi_internal.h", 1, "AG005"),
    ("alloc.cpp", 6, "AG002"), ("alloc.cpp", 7, "AG002"),
    ("alloc.cpp", 8, "AG002"), ("alloc.cpp", 9, "AG002"),
    ("build.sh", 5, "AG001"),
    ("note.py", 1, "AG001"),
    ("pragma.cpp", 1, "AG001"),
    ("sort_a.cpp", 4, "AG004"),
    ("sort_b.cpp", 3, "AG004"),
    ("sort_d.cpp", 3, "AG004"),
    ("log_alias.py", 3, "AG003"),
    ("log_comment.py", 4, "AG003"),
}


def found():
    return {(pathlib.Path(f.file).name, f.line, f.rule) for f in audit_gate.scan(str(EDGE))}


def test_edge_findings_are_exactly_the_expected_set():
    assert found() == EXPECTED


def test_known_limits_stay_silent_and_are_documented():
    names = {n for n, _, _ in found()}
    assert not names & {"sort_c.cpp"}


def test_string_mention_is_a_known_false_positive():
    assert ("note.py", 1, "AG001") in found()
