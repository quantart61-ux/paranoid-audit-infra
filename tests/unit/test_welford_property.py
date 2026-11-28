import ctypes, math, statistics
from hypothesis import given, settings, strategies as st
from test_welford import lib, WelfordState, fresh, variance

finite = st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False)

@settings(max_examples=300, deadline=None)
@given(st.lists(finite, min_size=2, max_size=200))
def test_matches_reference(data):
    s = fresh()
    for x in data:
        assert lib.welford_update(ctypes.byref(s), x) == 0
    rc, v = variance(s)
    assert rc == 0
    assert v >= 0.0
    ref = statistics.variance(data)
    assert math.isclose(v, ref, rel_tol=1e-6, abs_tol=1e-6)

@settings(max_examples=300, deadline=None)
@given(st.lists(finite, min_size=1, max_size=50), st.sampled_from([math.nan, math.inf, -math.inf]))
def test_bad_input_never_changes_state(data, bad):
    s = fresh()
    for x in data:
        lib.welford_update(ctypes.byref(s), x)
    before = (s.count, s.mean, s.m2)
    assert lib.welford_update(ctypes.byref(s), bad) == 1
    assert (s.count, s.mean, s.m2) == before
