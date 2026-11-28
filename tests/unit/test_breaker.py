import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import pytest
from hypothesis import given, settings, strategies as st
from governance.breaker import (BreakerState, Config, Kind, State, Action, step, HARD_FAULTS)

CFG = Config(window_m=5, slow_n=2, clean_k=3)

def run(events, cfg=CFG, bs=None):
    bs = bs or BreakerState()
    out = []
    for i, k in enumerate(events):
        bs, act = step(bs, k, now_ns=i + 1, cfg=cfg)
        out.append((bs.state, act))
    return bs, out

def test_starts_normal_and_allows():
    bs, out = run([Kind.OK])
    assert out[-1] == (State.NORMAL, Action.ALLOW)

def test_slow_spikes_degrade_and_cap():
    bs, out = run([Kind.SOFT_SLOW, Kind.OK, Kind.SOFT_SLOW])
    assert out[-1] == (State.DEGRADED, Action.CAP_EXPOSURE)

def test_single_slow_does_not_degrade():
    bs, out = run([Kind.SOFT_SLOW, Kind.OK, Kind.OK])
    assert bs.state is State.NORMAL

def test_degraded_recovers_after_k_clean():
    bs, _ = run([Kind.SOFT_SLOW, Kind.SOFT_SLOW])
    assert bs.state is State.DEGRADED
    bs, _ = run([Kind.OK] * 3, bs=bs)
    assert bs.state is State.NORMAL

@pytest.mark.parametrize("fault", sorted(HARD_FAULTS, key=lambda k: k.value))
@pytest.mark.parametrize("start", [State.NORMAL, State.DEGRADED, State.RECOVERY_PENDING])
def test_hard_fault_trips_from_anywhere(fault, start):
    bs = BreakerState(state=start)
    bs, act = step(bs, fault, 10, CFG)
    assert bs.state is State.TRIPPED and act is Action.NO_NEW_EXPOSURE

def test_tripped_needs_human_ack_not_clean_evals():
    bs, _ = run([Kind.NON_FINITE] + [Kind.OK] * 50)
    assert bs.state is State.TRIPPED

def test_ack_then_k_clean_returns_to_normal():
    bs, _ = run([Kind.NON_FINITE, Kind.HUMAN_ACK])
    assert bs.state is State.RECOVERY_PENDING
    bs, _ = run([Kind.OK] * 3, bs=bs)
    assert bs.state is State.NORMAL

def test_fault_during_recovery_trips_again():
    bs, _ = run([Kind.NON_FINITE, Kind.HUMAN_ACK, Kind.OK, Kind.SOFT_SLOW])
    assert bs.state is State.TRIPPED

def test_ack_outside_tripped_is_noop():
    bs, _ = run([Kind.OK, Kind.HUMAN_ACK])
    assert bs.state is State.NORMAL

def test_pure_function_is_deterministic():
    seq = [Kind.SOFT_SLOW, Kind.OK, Kind.SOFT_SLOW, Kind.NON_FINITE, Kind.HUMAN_ACK]
    assert run(seq) == run(seq)

@settings(max_examples=300, deadline=None)
@given(st.lists(st.sampled_from(list(Kind)), max_size=60))
def test_safety_invariants_hold_for_any_sequence(events):
    bs = BreakerState()
    for i, k in enumerate(events):
        prev = bs.state
        bs, act = step(bs, k, i + 1, CFG)
        if k in HARD_FAULTS:
            assert bs.state is State.TRIPPED
        if prev is State.TRIPPED and k is not Kind.HUMAN_ACK:
            assert bs.state is State.TRIPPED
        if prev is State.TRIPPED and bs.state is not State.TRIPPED:
            assert bs.state is State.RECOVERY_PENDING and k is Kind.HUMAN_ACK
        if bs.state in (State.TRIPPED, State.RECOVERY_PENDING):
            assert act is Action.NO_NEW_EXPOSURE
