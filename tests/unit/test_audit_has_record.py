"""Task 6: audit.has_record / check_records: "the log holds record seq S with hash H",
checked in ONE pass over the log, with the hash chain verified up to the last wanted seq."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import pytest
from governance import audit


def make(p, n=5, tag=0):
    return [audit.append(str(p), {"e": i, "tag": tag})["entry_hash"] for i in range(n)]


def test_every_record_is_found(tmp_path):
    p = tmp_path / "a.jsonl"
    hs = make(p)
    for seq, h in enumerate(hs):
        assert audit.has_record(str(p), seq, h) is True


def test_wrong_hash_wrong_seq_missing_empty(tmp_path):
    p = tmp_path / "a.jsonl"
    hs = make(p)
    assert audit.has_record(str(p), 2, hs[3]) is False       # right hash, wrong seq
    assert audit.has_record(str(p), 2, "0" * 64) is False
    assert audit.has_record(str(p), 5, hs[4]) is False       # past the end
    assert audit.has_record(str(p), -1, hs[0]) is False
    assert audit.has_record(str(tmp_path / "nope.jsonl"), 0, hs[0]) is False
    q = tmp_path / "empty.jsonl"
    q.write_bytes(b"")
    assert audit.has_record(str(q), 0, hs[0]) is False


def test_log_may_grow_after_the_anchor(tmp_path):
    p = tmp_path / "a.jsonl"
    hs = make(p, 3)
    audit.append(str(p), {"e": "more"})
    assert audit.has_record(str(p), 2, hs[2]) is True


def test_a_different_valid_log_is_not_the_same_log(tmp_path):
    p, q = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    hs = make(p, 5, tag=0)
    make(q, 8, tag=1)
    assert audit.verify_chain(str(q))[0]
    assert audit.has_record(str(q), 4, hs[4]) is False


def test_edit_before_the_wanted_record_is_caught(tmp_path):
    p = tmp_path / "a.jsonl"
    hs = make(p)
    lines = p.read_bytes().splitlines(keepends=True)
    lines[1] = lines[1].replace(b'"e":1', b'"e":9', 1)       # body edited, old entry_hash kept
    assert lines[1] != p.read_bytes().splitlines(keepends=True)[1]
    p.write_bytes(b"".join(lines))
    assert audit.has_record(str(p), 4, hs[4]) is False       # record 4 is intact, its prefix is not


def test_one_pass_for_many_records(tmp_path, monkeypatch):
    p = tmp_path / "a.jsonl"
    hs = make(p)
    opened = []
    real = open

    def counting(path, *a, **k):
        opened.append(str(path))
        return real(path, *a, **k)
    monkeypatch.setattr(audit, "open", counting, raising=False)
    ok, msg = audit.check_records(str(p), {0: hs[0], 2: hs[2], 4: hs[4]})
    assert ok is True, msg
    assert opened == [str(p)]


def test_stops_after_the_last_wanted_record(tmp_path):
    p = tmp_path / "a.jsonl"
    hs = make(p, 3)
    with open(p, "ab") as f:
        f.write(b"garbage without a newline")
    assert audit.check_records(str(p), {1: hs[1]})[0] is True
    assert audit.check_records(str(p), {1: hs[1], 3: hs[2]})[0] is False


def test_check_records_reports_why(tmp_path):
    p = tmp_path / "a.jsonl"
    hs = make(p, 3)
    ok, msg = audit.check_records(str(p), {1: "f" * 64})
    assert ok is False and "seq 1" in msg
    ok, msg = audit.check_records(str(p), {7: hs[0]})
    assert ok is False and "3 records" in msg
    ok, msg = audit.check_records(str(tmp_path / "nope.jsonl"), {0: hs[0]})
    assert ok is False and "unreadable" in msg
    assert audit.check_records(str(p), {})[0] is True


# ---- anchor file primitives ----
def test_anchor_append_and_read_roundtrip(tmp_path):
    a, log = tmp_path / "anchor.jsonl", tmp_path / "x.jsonl"
    audit.anchor_append(str(a), 3, "a" * 64, str(log))
    audit.anchor_append(str(a), 5, "b" * 64, str(log))
    audit.anchor_append(str(a), 1, "c" * 64, str(tmp_path / "other.jsonl"))
    assert audit.anchor_read(str(a), str(log)) == [(3, "a" * 64), (5, "b" * 64)]
    assert (a.stat().st_mode & 0o777) == 0o600
    assert a.read_bytes().endswith(b"\n") and a.read_bytes().count(b"\n") == 3


def test_anchor_append_short_write_is_an_error(tmp_path, monkeypatch):
    a = tmp_path / "anchor.jsonl"
    real = audit.os.write
    monkeypatch.setattr(audit.os, "write", lambda fd, data: real(fd, data[:-3]))
    with pytest.raises(audit.AuditWriteError):
        audit.anchor_append(str(a), 0, "a" * 64, str(tmp_path / "x.jsonl"))


def test_anchor_append_refuses_a_torn_file(tmp_path):
    a = tmp_path / "anchor.jsonl"
    a.write_bytes(b'{"seq":0')
    with pytest.raises(audit.AuditWriteError):
        audit.anchor_append(str(a), 1, "a" * 64, str(tmp_path / "x.jsonl"))
    assert a.read_bytes() == b'{"seq":0'


def test_anchor_append_fsyncs(tmp_path, monkeypatch):
    synced = []
    real = audit.os.fsync
    monkeypatch.setattr(audit.os, "fsync", lambda fd: (synced.append(fd), real(fd))[1])
    audit.anchor_append(str(tmp_path / "anchor.jsonl"), 0, "a" * 64, str(tmp_path / "x.jsonl"))
    assert len(synced) >= 2          # the file, and the directory of a new file


def test_anchor_read_missing_file_is_empty_unless_asked(tmp_path):
    assert audit.anchor_read(str(tmp_path / "nope"), str(tmp_path / "x")) == []
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(tmp_path / "nope"), str(tmp_path / "x"), missing_ok=False)


H = "a" * 64
GOODLINE = '{"head":"%s","log":"%%s","seq":%%d}\n' % H


@pytest.mark.parametrize("raw", [
    b"garbage\n", b"\n", b'{"seq":0,"head":"' + b"a" * 64 + b'","log":"/x"}',          # torn: no newline
    b'{"seq":0,"head":"' + b"a" * 64 + b'","log":"/x","more":1}\n',
    b'{"seq":0,"head":"' + b"a" * 64 + b'"}\n',
    b'{"seq":0,"seq":0,"head":"' + b"a" * 64 + b'","log":"/x"}\n',
    b'{"seq":true,"head":"' + b"a" * 64 + b'","log":"/x"}\n',
    b'{"seq":-1,"head":"' + b"a" * 64 + b'","log":"/x"}\n',
    b'{"seq":0,"head":"' + b"A" * 64 + b'","log":"/x"}\n',
    b'{"seq":0,"head":"abc","log":"/x"}\n',
    b'{"seq":0,"head":"' + b"a" * 64 + b'","log":5}\n',
    b'{"seq":NaN,"head":"' + b"a" * 64 + b'","log":"/x"}\n',
    b'[]\n', b'\xff\xfe\n',
    b'{"seq":0,"head":"' + b"a" * 64 + b'","log":"/x"}\r\n',
])
def test_anchor_read_rejects_bad_files(tmp_path, raw):
    a = tmp_path / "anchor.jsonl"
    a.write_bytes(raw)
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), "/x")


def test_anchor_read_rejects_a_bad_line_even_for_another_log(tmp_path):
    a = tmp_path / "anchor.jsonl"
    audit.anchor_append(str(a), 0, "a" * 64, "/other")
    with open(a, "ab") as f:
        f.write(b"garbage\n")
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), "/x")


def test_anchor_read_rejects_going_backwards_or_two_heads_for_one_seq(tmp_path):
    a, log = tmp_path / "anchor.jsonl", str(tmp_path / "x.jsonl")
    audit.anchor_append(str(a), 5, "a" * 64, log)
    audit.anchor_append(str(a), 4, "b" * 64, log)
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(a), log)
    b = tmp_path / "b.jsonl"
    audit.anchor_append(str(b), 5, "a" * 64, log)
    audit.anchor_append(str(b), 5, "b" * 64, log)
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(b), log)


def test_anchor_read_directory_is_an_error(tmp_path):
    with pytest.raises(audit.AnchorError):
        audit.anchor_read(str(tmp_path), "/x")


def test_anchor_append_uses_o_append_and_flock(tmp_path, monkeypatch):
    flags, locks = [], []
    real_open, real_flock = audit.os.open, audit.fcntl.flock
    monkeypatch.setattr(audit.os, "open", lambda p, f, *a: (flags.append(f), real_open(p, f, *a))[1])
    monkeypatch.setattr(audit.fcntl, "flock", lambda fd, op: (locks.append(op), real_flock(fd, op))[1])
    audit.anchor_append(str(tmp_path / "anchor.jsonl"), 0, "a" * 64, str(tmp_path / "x.jsonl"))
    assert any(f & audit.os.O_APPEND for f in flags)
    assert audit.fcntl.LOCK_EX in locks


@pytest.mark.parametrize("seq_id,prev_hash", [(0, "f" * 64), (7, audit.GENESIS)])
def test_record_with_right_hash_but_wrong_seq_id_or_prev_hash_is_refused(tmp_path, seq_id, prev_hash):
    body = audit._canonical({"seq_id": seq_id, "monotonic_ns": 1, "wall_utc": "x", "event": {},
                             "prev_hash": prev_hash, "v": 2})
    h = audit._hash_bytes(audit.GENESIS, body)          # the hash itself is consistent
    p = tmp_path / "forged.jsonl"
    p.write_bytes(body[:-1] + b',"entry_hash":"' + h.encode() + b'"}\n')
    assert audit.has_record(str(p), 0, h) is False
