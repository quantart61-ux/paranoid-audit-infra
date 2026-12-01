"""Task 4. Part A: acknowledge() after an audit write failure writes a back-filled
AUDIT_WRITE_FAILED record BEFORE HUMAN_ACK. Part B: a TRIPPED engine refuses evaluate()
without calling var_es or audit.append."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import orjson, pytest
from governance import audit
from governance.breaker import Action, Config, Kind, State
from governance.engine import Engine

GOOD = [float(x) for x in range(1, 101)]
CFG = Config(window_m=5, slow_n=2, clean_k=3)


class Clk:
    def __init__(self):
        self.t = 0
        self.tick = 0

    def __call__(self):
        v = self.t
        self.t += self.tick
        return v


def records(path):
    return [orjson.loads(x) for x in pathlib.Path(path).read_bytes().splitlines()]


def tripped_by_write_failure(tmp_path):
    """Engine whose audit directory is missing: HARD_DEADLINE cannot be logged -> TRIPPED."""
    d = tmp_path / "later"
    clk = Clk()
    eng = Engine(str(d / "a.jsonl"), cfg=CFG, soft_ns=100, hard_ns=1000, clock=clk)
    clk.tick = 5000
    r = eng.evaluate(GOOD, 0.95)
    assert r.state is State.TRIPPED and "audit" in r.note
    clk.tick = 10
    return eng, d


# ---------------- Part A ----------------

def test_ack_after_write_failure_backfills_before_human_ack(tmp_path):
    eng, d = tripped_by_write_failure(tmp_path)
    d.mkdir()                                   # the disk problem is fixed
    note = eng.acknowledge("alice")
    assert note == ""
    assert eng.bs.state is State.RECOVERY_PENDING
    recs = records(d / "a.jsonl")
    assert [r["event"]["kind"] for r in recs] == ["AUDIT_WRITE_FAILED", "HUMAN_ACK"]
    bf = recs[0]["event"]
    assert bf["backfill"] is True
    assert isinstance(bf["failed_at_wall_utc"], str) and bf["failed_at_wall_utc"]
    assert isinstance(bf["failed_at_monotonic_ns"], int)
    assert isinstance(bf["reason"], str) and bf["reason"]
    assert bf["lost_event_kind"] == "HARD_DEADLINE"
    assert recs[1]["event"]["by"] == "alice"
    assert audit.verify_chain(str(d / "a.jsonl")) == (True, "ok, 2 entries")


def test_ack_when_backfill_fails_stays_tripped_and_writes_no_human_ack(tmp_path):
    eng, d = tripped_by_write_failure(tmp_path)
    note = eng.acknowledge()                    # directory still missing
    assert eng.bs.state is State.TRIPPED
    assert "audit" in note
    assert not d.exists()
    d.mkdir()                                   # fixed now; failure info must still be there
    assert eng.acknowledge() == ""
    recs = records(d / "a.jsonl")
    assert [r["event"]["kind"] for r in recs] == ["AUDIT_WRITE_FAILED", "HUMAN_ACK"]
    assert eng.bs.state is State.RECOVERY_PENDING


def test_backfill_fails_but_human_ack_would_succeed_still_no_human_ack(tmp_path, monkeypatch):
    eng, d = tripped_by_write_failure(tmp_path)
    d.mkdir()
    real = audit.append
    calls = []

    def only_backfill_fails(path, event):
        calls.append(event["kind"])
        if event["kind"] == "AUDIT_WRITE_FAILED":
            raise audit.AuditWriteError("backfill refused")
        return real(path, event)

    monkeypatch.setattr(audit, "append", only_backfill_fails)
    note = eng.acknowledge()
    assert calls == ["AUDIT_WRITE_FAILED"]          # HUMAN_ACK never attempted
    assert eng.bs.state is State.TRIPPED and "audit" in note
    assert not (d / "a.jsonl").exists()


def test_backfill_ok_but_human_ack_write_fails_stays_tripped(tmp_path, monkeypatch):
    eng, d = tripped_by_write_failure(tmp_path)
    d.mkdir()
    real = audit.append
    calls = []

    def flaky(path, event):
        calls.append(event["kind"])
        if event["kind"] == "HUMAN_ACK":
            raise audit.AuditWriteError("disk gone")
        return real(path, event)

    monkeypatch.setattr(audit, "append", flaky)
    note = eng.acknowledge()
    assert calls == ["AUDIT_WRITE_FAILED", "HUMAN_ACK"]
    assert eng.bs.state is State.TRIPPED and "audit" in note
    recs = records(d / "a.jsonl")
    assert [r["event"]["kind"] for r in recs] == ["AUDIT_WRITE_FAILED"]
    # the new failure is remembered: next ack backfills again, then HUMAN_ACK
    monkeypatch.setattr(audit, "append", real)
    assert eng.acknowledge() == ""
    kinds = [r["event"]["kind"] for r in records(d / "a.jsonl")]
    assert kinds == ["AUDIT_WRITE_FAILED", "AUDIT_WRITE_FAILED", "HUMAN_ACK"]
    assert audit.verify_chain(str(d / "a.jsonl"))[0] is True


def test_ack_without_prior_write_failure_writes_no_backfill(tmp_path):
    clk = Clk()
    eng = Engine(str(tmp_path / "a.jsonl"), cfg=CFG, soft_ns=100, hard_ns=1000, clock=clk)
    clk.tick = 5000
    eng.evaluate(GOOD, 0.95)                    # logged fine -> TRIPPED
    assert eng.bs.state is State.TRIPPED
    eng.acknowledge()
    kinds = [r["event"]["kind"] for r in records(tmp_path / "a.jsonl")]
    assert kinds == ["HARD_DEADLINE", "HUMAN_ACK"]


def test_backfill_is_written_once(tmp_path):
    eng, d = tripped_by_write_failure(tmp_path)
    d.mkdir()
    eng.acknowledge()                           # RECOVERY_PENDING
    eng.acknowledge()                           # not TRIPPED: no second backfill
    kinds = [r["event"]["kind"] for r in records(d / "a.jsonl")]
    assert kinds.count("AUDIT_WRITE_FAILED") == 1


# ---------------- Part B ----------------

class SpyLib:
    def __init__(self):
        self.calls = 0

    def var_es(self, *a):
        self.calls += 1
        return 2


def test_tripped_evaluate_refuses_without_var_es_or_append(tmp_path, monkeypatch):
    clk = Clk()
    eng = Engine(str(tmp_path / "a.jsonl"), cfg=CFG, soft_ns=100, hard_ns=1000, clock=clk)
    clk.tick = 5000
    eng.evaluate(GOOD, 0.95)
    assert eng.bs.state is State.TRIPPED
    spy = SpyLib()
    eng.lib = spy
    appended = []
    monkeypatch.setattr(audit, "append", lambda p, e: appended.append(e))
    clk.t = 0
    clk.tick = 1
    r = eng.evaluate(GOOD, 0.95)
    assert spy.calls == 0
    assert appended == []
    assert clk.t == 0                           # the clock was not even read
    assert r.var is None and r.es is None and r.kind is None
    assert r.state is State.TRIPPED and r.action is Action.NO_NEW_EXPOSURE
    assert r.note == "refused: TRIPPED" and r.latency_ns == 0
