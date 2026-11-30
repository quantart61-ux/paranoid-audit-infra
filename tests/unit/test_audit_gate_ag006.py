import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness import audit_gate

BAD = ROOT / "tests" / "fixtures" / "ag006" / "bad"
GOOD = ROOT / "tests" / "fixtures" / "ag006" / "good"


def rules(path):
    return sorted({f.rule for p in sorted(path.iterdir()) if p.is_file()
                   for f in audit_gate._scan_text(p, p.read_text())})


def test_bad_fixture_triggers_ag006():
    assert "AG006" in rules(BAD)


def test_good_fixture_is_clean():
    assert rules(GOOD) == []
