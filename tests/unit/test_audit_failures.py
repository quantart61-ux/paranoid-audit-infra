import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import os, pytest
from governance import audit
from governance.breaker import Action, Config, State
from governance.engine import Engine
from test_engine import Clk, GOOD


def test_append_raises_on_write_oserror(tmp_path, monkeypatch):
    def boom(fd, data):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(os, "write", boom)
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(tmp_path / "a.jsonl"), {"e": 1})


def test_append_raises_on_fsync_oserror(tmp_path, monkeypatch):
    def boom(fd):
        raise OSError(5, "I/O error")
    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(audit.AuditWriteError):
        audit.append(str(tmp_path / "a.jsonl"), {"e": 1})


def test_engine_trips_and_withholds_when_disk_full(tmp_path, monkeypatch):
    clk = Clk()
    eng = Engine(str(tmp_path / "a.jsonl"), cfg=Config(window_m=3, slow_n=1, clean_k=2),
                 soft_ns=100, hard_ns=1000, clock=clk)
    monkeypatch.setattr(os, "write", lambda fd, data: (_ for _ in ()).throw(OSError(28, "full")))
    clk.tick = 200  # soft slow -> state change -> audit write -> fails
    r = eng.evaluate(GOOD, 0.95)
    assert r.state is State.TRIPPED and r.var is None and r.action is Action.NO_NEW_EXPOSURE
    r2 = eng.evaluate(GOOD, 0.95)
    assert r2.var is None and "TRIPPED" in r2.note
