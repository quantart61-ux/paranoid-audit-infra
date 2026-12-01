"""Owner review fixes F1-F4 and the engine question (no extra write after AuditWriteError)."""
import sys, pathlib, os, threading, time
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import pytest
from governance import audit
from governance.breaker import Action, Config, State
from governance.engine import Engine
from test_engine import Clk, GOOD


# F1: short write ------------------------------------------------------------------
def short_write(monkeypatch, keep):
    real = os.write

    def w(fd, data):
        return real(fd, data[:keep])          # writes only `keep` bytes, returns that count
    monkeypatch.setattr(os, "write", w)


@pytest.mark.parametrize("keep", [0, 1, 50])
def test_short_write_raises_audit_write_error(tmp_path, monkeypatch, keep):
    p = tmp_path / "a.jsonl"
    short_write(monkeypatch, keep)
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(p), {"e": 1})


def test_after_a_short_write_the_torn_log_is_never_extended(tmp_path, monkeypatch):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"e": 0})
    with monkeypatch.context() as m:
        short_write(m, 40)
        with pytest.raises(audit.AuditWriteError):
            audit.append(str(p), {"e": 1})
    torn = p.read_bytes()
    with pytest.raises(audit.AuditWriteError):      # fail-closed: no repair, no extension
        audit.append(str(p), {"e": 2})
    assert p.read_bytes() == torn


def test_short_write_does_not_reach_file_fsync(tmp_path, monkeypatch):
    import stat
    kinds = []
    real = os.fsync

    def fs(fd):
        kinds.append("dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file")
        return real(fd)
    monkeypatch.setattr(os, "fsync", fs)
    short_write(monkeypatch, 10)
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(tmp_path / "a.jsonl"), {"e": 1})
    assert "file" not in kinds                         # only the directory fsync (new file) ran


# F2: head() takes a shared lock ---------------------------------------------------
def test_head_waits_for_an_exclusive_writer(tmp_path):
    import fcntl
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"e": 0})
    holder = os.open(str(p), os.O_RDWR)
    fcntl.flock(holder, fcntl.LOCK_EX)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("h", audit.head(str(p))), daemon=True)
    t.start()
    t.join(0.4)
    blocked = t.is_alive()
    fcntl.flock(holder, fcntl.LOCK_UN)
    os.close(holder)
    t.join(5)
    assert blocked, "head() read the tail while a writer held LOCK_EX"
    assert out["h"][0] == 0


def test_head_uses_lock_sh_and_releases_it(tmp_path, monkeypatch):
    import fcntl
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"e": 0})
    seen = []
    real = fcntl.flock
    monkeypatch.setattr(fcntl, "flock", lambda fd, op: (seen.append(op), real(fd, op))[1])
    audit.head(str(p))
    assert seen[0] == fcntl.LOCK_SH and seen[-1] == fcntl.LOCK_UN


def test_two_readers_do_not_block_each_other(tmp_path):
    import fcntl
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"e": 0})
    r = os.open(str(p), os.O_RDONLY)
    fcntl.flock(r, fcntl.LOCK_SH)
    try:
        t = threading.Thread(target=lambda: audit.head(str(p)), daemon=True)
        t.start()
        t.join(2)
        assert not t.is_alive()
    finally:
        os.close(r)


# F3: key collisions after str(k) --------------------------------------------------
@pytest.mark.parametrize("ev", [
    {1: "a", "1": "b"},
    {"1": "a", 1: "b"},
    {True: 1, "True": 2},
    {"a": {2.5: 1, "2.5": 2}},
    {"a": [{1: 1, "1": 2}]},
    {"a": ({None: 1, "None": 2},)},
])
def test_colliding_keys_are_rejected_and_nothing_is_written(tmp_path, ev):
    p = tmp_path / "a.jsonl"
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(p), ev)
    assert not p.exists()
    with pytest.raises(audit.AuditWriteError):
        audit.sanitize(ev)


def test_distinct_keys_still_work(tmp_path):
    assert audit.sanitize({1: "a", "2": "b", 2.5: "c"}) == {"1": "a", "2": "b", "2.5": "c"}


# F4: policy says v1 logs are not extended -----------------------------------------
def test_policy_documents_that_v1_logs_are_refused_and_a_new_file_is_needed():
    text = (ROOT / "docs" / "GOVERNANCE_POLICY.md").read_text()
    assert "v1" in text and "fail-closed" in text and "new file" in text
    assert "AuditWriteError" in text


def test_v1_log_is_refused_by_append(tmp_path):
    p = tmp_path / "v1.jsonl"
    v1 = (b'{"entry_hash":"' + b"a" * 64 + b'","event":{"e":1},"monotonic_ns":1,'
          b'"prev_hash":"' + b"0" * 64 + b'","seq_id":0,"wall_utc":"x"}\n')
    p.write_bytes(v1)
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(p), {"e": 2})
    assert p.read_bytes() == v1


# Engine: after AuditWriteError, no second append to the same file -----------------
def make_engine(tmp_path):
    clk = Clk()
    eng = Engine(str(tmp_path / "a.jsonl"), cfg=Config(window_m=3, slow_n=1, clean_k=2),
                 soft_ns=100, hard_ns=1000, clock=clk)
    return eng, clk


def test_engine_makes_exactly_one_append_attempt_and_trips_in_memory(tmp_path, monkeypatch):
    attempts = []

    def failing(path, event):
        attempts.append(event)
        raise audit.AuditWriteError("disk full")
    monkeypatch.setattr(audit, "append", failing)
    eng, clk = make_engine(tmp_path)
    clk.tick = 200                                    # soft slow -> state change -> one append
    r = eng.evaluate(GOOD, 0.95)
    assert r.state is State.TRIPPED and r.action is Action.NO_NEW_EXPOSURE
    assert len(attempts) == 1                         # the AUDIT_WRITE_FAILED trip is NOT logged
    assert attempts[0]["kind"] != "AUDIT_WRITE_FAILED"
    r2 = eng.evaluate(GOOD, 0.95)                     # refused while TRIPPED, no append either
    assert r2.var is None and len(attempts) == 1


def test_engine_does_not_touch_a_torn_log_after_failure(tmp_path):
    p = tmp_path / "a.jsonl"
    audit.append(str(p), {"e": 0})
    p.write_bytes(p.read_bytes()[:-7])
    torn = p.read_bytes()
    eng, clk = make_engine(tmp_path)
    clk.tick = 200
    eng.evaluate(GOOD, 0.95)
    eng.evaluate(GOOD, 0.95)
    assert p.read_bytes() == torn and eng.bs.state is State.TRIPPED
