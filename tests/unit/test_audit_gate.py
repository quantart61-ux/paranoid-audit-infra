import sys, pathlib, subprocess
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness import audit_gate

BAD = ROOT / "tests" / "fixtures" / "bad"
GOOD = ROOT / "tests" / "fixtures" / "good"


def rules(path):
    return sorted({f.rule for p in sorted(path.iterdir()) if p.is_file()
                   for f in audit_gate._scan_text(p, p.read_text())})


def test_bad_fixtures_trigger_all_five_rules():
    assert rules(BAD) == ["AG001", "AG002", "AG003", "AG004", "AG005"]


def test_good_fixtures_are_clean():
    assert rules(GOOD) == []


def test_cli_exit_codes_fail_then_pass():
    cmd = [sys.executable, "-m", "harness.audit_gate"]
    bad = subprocess.run(cmd + [str(BAD)], cwd=ROOT, capture_output=True, text=True)
    good = subprocess.run(cmd + [str(GOOD)], cwd=ROOT, capture_output=True, text=True)
    assert bad.returncode == 1 and "AG001" in bad.stdout
    assert good.returncode == 0 and "0 findings" in good.stdout


def test_fixtures_dir_is_skipped_when_scanning_repo():
    names = {f.file for f in audit_gate.scan(str(ROOT))}
    assert not any("fixtures" in n for n in names)
