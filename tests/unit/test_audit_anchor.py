import sys, pathlib, subprocess
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from governance import audit


def make(p, n=4):
    for i in range(n):
        audit.append(str(p), {"e": i})


def test_head_matches_last_entry(tmp_path):
    p = tmp_path / "a.jsonl"
    make(p)
    seq, h = audit.head(str(p))
    assert seq == 3 and len(h) == 64


def test_truncation_is_missed_without_anchor_but_caught_with_it(tmp_path):
    p = tmp_path / "a.jsonl"
    make(p)
    _, anchor = audit.head(str(p))
    lines = p.read_bytes().splitlines(keepends=True)
    p.write_bytes(b"".join(lines[:-2]))
    assert audit.verify_chain(str(p))[0] is True       # known limit of a bare chain
    ok, msg = audit.verify_chain(str(p), expect_head=anchor)
    assert ok is False and "head" in msg


def test_untouched_log_passes_with_anchor(tmp_path):
    p = tmp_path / "a.jsonl"
    make(p)
    _, anchor = audit.head(str(p))
    assert audit.verify_chain(str(p), expect_head=anchor) == (True, "ok, 4 entries")


def test_empty_file_fails_against_a_real_anchor(tmp_path):
    p = tmp_path / "a.jsonl"
    make(p)
    _, anchor = audit.head(str(p))
    p.write_bytes(b"")
    assert audit.verify_chain(str(p), expect_head=anchor)[0] is False


def test_cli_exit_codes(tmp_path):
    p = tmp_path / "a.jsonl"
    make(p)
    cmd = [sys.executable, "-m", "governance.audit"]
    head = subprocess.run(cmd + ["head", str(p)], cwd=ROOT, capture_output=True, text=True)
    anchor = head.stdout.split()[1]
    ok = subprocess.run(cmd + ["verify", str(p), "--expect-head", anchor], cwd=ROOT, capture_output=True, text=True)
    bad = subprocess.run(cmd + ["verify", str(p), "--expect-head", "0" * 64], cwd=ROOT, capture_output=True, text=True)
    missing = subprocess.run(cmd + ["verify", str(tmp_path / "nope.jsonl")], cwd=ROOT, capture_output=True, text=True)
    assert ok.returncode == 0 and bad.returncode == 1 and missing.returncode == 2
