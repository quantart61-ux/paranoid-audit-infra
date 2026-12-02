"""Regression for a flaky CI failure (PR #29, ASan run): the random-kill test can kill the child
after the log file is created but before any byte is written. An empty log is a clean state
(verify_chain: ok, 0 entries); the invariant check must accept it."""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_audit_crash_kill as ck


def test_empty_log_after_kill_is_clean(tmp_path):
    log = tmp_path / "e.jsonl"
    log.write_bytes(b"")
    assert ck._check(log, {}) is False


def test_torn_nonempty_log_reported_ok_is_still_caught(tmp_path, monkeypatch):
    log = tmp_path / "t.jsonl"
    log.write_bytes(b'{"seq_id":0')                          # torn, no 0x0A
    monkeypatch.setattr(ck.audit, "verify_chain", lambda p: (True, "ok"))   # a broken verifier
    try:
        ck._check(log, {})
    except AssertionError as e:
        assert "verify ok on a torn tail" in str(e)
    else:
        raise AssertionError("the relaxed check no longer catches a torn tail")
