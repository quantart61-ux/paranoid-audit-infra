"""D2: reading the chain head must not cost O(file length)."""
import sys, pathlib, os
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import pytest
from governance import audit


def counted(monkeypatch):
    n = {"bytes": 0}
    real = os.pread

    def wrap(fd, length, offset):
        out = real(fd, length, offset)
        n["bytes"] += len(out)
        return out
    monkeypatch.setattr(os, "pread", wrap)
    return n


def big_log(path, copies):
    """Valid lines repeated (chain not valid, irrelevant: only the tail is read)."""
    for i in range(3):
        audit.append(str(path), {"e": i})
    raw = path.read_bytes()
    path.write_bytes(raw * copies)
    return raw


def test_head_cost_does_not_grow_with_file_length(tmp_path, monkeypatch):
    small, large = tmp_path / "s.jsonl", tmp_path / "l.jsonl"
    raw = big_log(small, 1)
    large.write_bytes(raw * 2000)      # same last line as `small`
    assert large.stat().st_size > 400_000
    n = counted(monkeypatch)
    a = audit.head(str(small)); cost_small = n["bytes"]
    n["bytes"] = 0
    b = audit.head(str(large)); cost_large = n["bytes"]
    assert a == b                      # same last line
    assert cost_large <= max(cost_small, 8192)
    assert cost_large < large.stat().st_size // 20


@pytest.mark.parametrize("size", [100, 5000, 70_000])
def test_record_longer_than_buffer_is_read_correctly(tmp_path, size):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"e": 0})
    r = audit.append(str(p), {"blob": "x" * size})
    assert audit.head(str(p)) == (1, r["entry_hash"])
    r2 = audit.append(str(p), {"e": 2})
    assert r2["prev_hash"] == r["entry_hash"] and r2["seq_id"] == 2
    assert audit.verify_chain(str(p))[0] is True


def test_torn_tail_is_not_skipped_after_a_long_record(tmp_path):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"blob": "x" * 20_000})
    p.write_bytes(p.read_bytes() + b'{"seq_id":1')
    with pytest.raises(audit.AuditWriteError):
        audit.head(str(p))


def test_chunk_grows_so_a_huge_record_needs_few_reads(tmp_path, monkeypatch):
    p = tmp_path / "a.jsonl"
    r = audit.append(str(p), {"blob": "x" * 1_000_000})
    calls = {"n": 0}
    real = os.pread

    def wrap(fd, length, offset):
        calls["n"] += 1
        return real(fd, length, offset)
    monkeypatch.setattr(os, "pread", wrap)
    assert audit.head(str(p)) == (0, r["entry_hash"])
    assert calls["n"] <= 15            # fixed 4 KiB chunks would need about 250
