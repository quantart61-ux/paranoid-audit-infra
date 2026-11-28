import sys, pathlib, math
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import orjson, pytest
from hypothesis import given, settings, strategies as st
from governance import audit
from governance.breaker import Action, Config, Kind, State
from governance.engine import Engine

GOOD = [float(x) for x in range(1, 101)]
CFG = Config(window_m=5, slow_n=2, clean_k=3)


class Clk:
    """Fake clock: each call advances by `tick`, so one evaluate() measures latency == tick."""
    def __init__(self):
        self.t = 0
        self.tick = 0

    def __call__(self):
        v = self.t
        self.t += self.tick
        return v


def make(tmp_path, cfg=CFG, name="a.jsonl"):
    clk = Clk()
    return Engine(str(tmp_path / name), cfg=cfg, soft_ns=100, hard_ns=1000, clock=clk), clk


def records(path):
    return [orjson.loads(x) for x in pathlib.Path(path).read_bytes().splitlines()]


def test_normal_serves_and_logs_nothing(tmp_path):
    eng, clk = make(tmp_path)
    clk.tick = 10
    r = eng.evaluate(GOOD, 0.95)
    assert r.var == 95.0 and r.state is State.NORMAL and r.action is Action.ALLOW
    assert r.es == pytest.approx(sum(range(95, 101)) / 6)
    assert not (tmp_path / "a.jsonl").exists()


def test_nan_trips_withholds_logs_and_refuses_next(tmp_path):
    eng, clk = make(tmp_path)
    clk.tick = 10
    bad = GOOD[:]
    bad[3] = math.nan
    r = eng.evaluate(bad, 0.95)
    assert r.var is None and r.es is None
    assert r.state is State.TRIPPED and r.kind is Kind.NON_FINITE
    recs = records(tmp_path / "a.jsonl")
    assert len(recs) == 1 and recs[0]["event"]["kind"] == "NON_FINITE" and recs[0]["event"]["to"] == "TRIPPED"
    r2 = eng.evaluate(GOOD, 0.95)
    assert r2.var is None and r2.state is State.TRIPPED and r2.kind is None
    assert len(records(tmp_path / "a.jsonl")) == 1
    assert audit.verify_chain(str(tmp_path / "a.jsonl"))[0] is True


def test_hard_deadline_trips(tmp_path):
    eng, clk = make(tmp_path)
    clk.tick = 5000
    r = eng.evaluate(GOOD, 0.95)
    assert r.var is None and r.state is State.TRIPPED and r.kind is Kind.HARD_DEADLINE


def test_soft_slow_degrades_but_still_serves(tmp_path):
    eng, clk = make(tmp_path)
    clk.tick = 200
    r1 = eng.evaluate(GOOD, 0.95)
    assert r1.state is State.NORMAL and r1.var == 95.0
    r2 = eng.evaluate(GOOD, 0.95)
    assert r2.state is State.DEGRADED and r2.action is Action.CAP_EXPOSURE and r2.var == 95.0
    assert records(tmp_path / "a.jsonl")[-1]["event"]["to"] == "DEGRADED"


def test_audit_failure_escalates_to_tripped(tmp_path):
    clk = Clk()
    eng = Engine(str(tmp_path / "no_dir" / "a.jsonl"), cfg=Config(window_m=3, slow_n=1, clean_k=2),
                 soft_ns=100, hard_ns=1000, clock=clk)
    clk.tick = 200
    r = eng.evaluate(GOOD, 0.95)
    assert r.state is State.TRIPPED and r.var is None and "audit" in r.note


def test_invalid_alpha_fails_closed(tmp_path):
    eng, clk = make(tmp_path)
    clk.tick = 10
    r = eng.evaluate(GOOD, 1.5)
    assert r.state is State.TRIPPED and r.kind is Kind.INVARIANT_BREACH and r.var is None


def test_recovery_needs_ack_then_clean_evals_and_withholds_until_normal(tmp_path):
    eng, clk = make(tmp_path)
    clk.tick = 10
    bad = GOOD[:]
    bad[0] = math.inf
    eng.evaluate(bad, 0.95)
    assert eng.bs.state is State.TRIPPED
    eng.acknowledge()
    assert eng.bs.state is State.RECOVERY_PENDING
    r1 = eng.evaluate(GOOD, 0.95)
    r2 = eng.evaluate(GOOD, 0.95)
    assert r1.var is None and r2.var is None and r2.state is State.RECOVERY_PENDING
    r3 = eng.evaluate(GOOD, 0.95)
    assert r3.state is State.NORMAL and r3.var == 95.0
    assert audit.verify_chain(str(tmp_path / "a.jsonl")) == (True, "ok, 3 entries")


@settings(max_examples=50, deadline=None)
@given(st.lists(st.sampled_from(["good", "nan", "slow", "ack"]), max_size=25))
def test_never_emits_unless_allowed_and_chain_stays_valid(tmp_path_factory, ops):
    d = tmp_path_factory.mktemp("e")
    eng, clk = make(d)
    for op in ops:
        if op == "ack":
            eng.acknowledge()
            continue
        clk.tick = 200 if op == "slow" else 10
        data = GOOD[:]
        if op == "nan":
            data[0] = math.nan
        r = eng.evaluate(data, 0.95)
        if r.var is not None:
            assert r.action in (Action.ALLOW, Action.CAP_EXPOSURE)
            assert r.state in (State.NORMAL, State.DEGRADED)
        if op == "nan":
            assert r.state is State.TRIPPED
    p = d / "a.jsonl"
    if p.exists():
        assert audit.verify_chain(str(p))[0] is True
