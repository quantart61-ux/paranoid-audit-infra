"""H2: a newly created log file needs an fsync of its parent directory."""
import sys, pathlib, os, stat
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import pytest
from governance import audit


def trace(monkeypatch, fail_dir=False):
    ev = []
    real_fsync, real_write = os.fsync, os.write

    def fsync(fd):
        kind = "dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file"
        ev.append(f"fsync_{kind}")
        if kind == "dir" and fail_dir:
            raise OSError(5, "I/O error")
        return real_fsync(fd)

    def write(fd, data):
        ev.append("write")
        return real_write(fd, data)
    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "write", write)
    return ev


def test_dir_is_fsynced_on_create_before_the_first_record(tmp_path, monkeypatch):
    ev = trace(monkeypatch)
    audit.append(str(tmp_path / "a.jsonl"), {"e": 0})
    assert ev == ["fsync_dir", "write", "fsync_file"]


def test_dir_is_not_fsynced_again_for_an_existing_log(tmp_path, monkeypatch):
    p = str(tmp_path / "a.jsonl")
    audit.append(p, {"e": 0})
    ev = trace(monkeypatch)
    audit.append(p, {"e": 1})
    assert ev == ["write", "fsync_file"]


def test_dir_fsync_failure_is_audit_write_error_and_nothing_is_written(tmp_path, monkeypatch):
    p = tmp_path / "a.jsonl"
    trace(monkeypatch, fail_dir=True)
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(p), {"e": 0})
    assert p.read_bytes() == b""


def test_retry_after_failed_dir_fsync_fsyncs_the_dir_again(tmp_path, monkeypatch):
    p = tmp_path / "a.jsonl"
    with monkeypatch.context() as m:
        trace(m, fail_dir=True)
        with pytest.raises(audit.AuditWriteError):
            audit.append(str(p), {"e": 0})
    ev = trace(monkeypatch)
    audit.append(str(p), {"e": 0})
    assert ev == ["fsync_dir", "write", "fsync_file"]
    assert audit.verify_chain(str(p)) == (True, "ok, 1 entries")
