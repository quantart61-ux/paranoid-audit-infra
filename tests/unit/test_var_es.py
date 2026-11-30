import ctypes, math
import numpy as np
import pytest
from hypothesis import given, settings, strategies as st
from test_welford import lib

D = ctypes.c_double
PD = ctypes.POINTER(D)
lib.var_es.argtypes = [PD, ctypes.c_uint64, D, PD, PD, PD]
lib.var_es.restype = ctypes.c_int32

def call(losses, alpha):
    n = len(losses)
    arr = (D * n)(*losses); work = (D * n)()
    v, e = D(-1.0), D(-1.0)
    rc = lib.var_es(arr, n, alpha, work, ctypes.byref(v), ctypes.byref(e))
    return rc, v.value, e.value, list(arr)

def reference(losses, alpha):
    n = len(losses)
    s = sorted(losses)
    k = min(max(math.ceil(round(alpha * n, 9)), 1), n)
    return s[k - 1], math.fsum(s[k - 1:]) / (n - k + 1)

def test_rounding_trap_95_of_100():
    data = list(range(1, 101))
    rc, v, e, _ = call([float(x) for x in data], 0.95)
    assert rc == 0 and v == 95.0
    assert e == pytest.approx(sum(range(95, 101)) / 6)

def test_small_example():
    rc, v, e, _ = call([5.0, 1.0, 3.0, 2.0, 4.0], 0.8)
    assert (rc, v, e) == (0, 4.0, 4.5)

def test_matches_numpy_inverted_cdf():
    rng = np.random.default_rng(7)
    data = rng.normal(size=1000).tolist()
    rc, v, _, _ = call(data, 0.99)
    assert rc == 0 and v == float(np.quantile(data, 0.99, method="inverted_cdf"))

def test_input_not_modified():
    data = [3.0, 1.0, 2.0]
    rc, _, _, after = call(data, 0.5)
    assert rc == 0 and after == data

@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_rejected_and_outputs_untouched(bad):
    rc, v, e, _ = call([1.0, bad, 3.0], 0.9)
    assert rc == 1 and v == -1.0 and e == -1.0

@pytest.mark.parametrize("alpha", [0.0, 1.0, -0.1, 1.5, math.nan, math.inf])
def test_bad_alpha_rejected(alpha):
    rc, v, e, _ = call([1.0, 2.0, 3.0], alpha)
    assert rc == 5 and v == -1.0

def test_invalid_pointers_and_n():
    d = (D * 1)(1.0); w = (D * 1)(); v, e = D(), D()
    assert lib.var_es(None, 1, 0.5, w, ctypes.byref(v), ctypes.byref(e)) == 5
    assert lib.var_es(d, 0, 0.5, w, ctypes.byref(v), ctypes.byref(e)) == 5

def test_single_element():
    rc, v, e, _ = call([7.0], 0.95)
    assert (rc, v, e) == (0, 7.0, 7.0)

finite = st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False)

@settings(max_examples=300, deadline=None)
@given(st.lists(finite, min_size=1, max_size=200), st.floats(min_value=0.01, max_value=0.99))
def test_property_vs_reference_and_es_ge_var(data, alpha):
    rc, v, e, _ = call(data, alpha)
    assert rc == 0
    assert e >= v - 1e-9 * (abs(v) + 1.0)
    rv, re = reference(data, alpha)
    assert v == rv
    assert e == pytest.approx(re, rel=1e-9, abs=1e-6)


def test_rounding_trap_alpha_007_of_100():
    # 0.07 * 100 == 7.000000000000001 in binary floating point; a bare ceil would pick k=8
    assert 0.07 * 100 > 7.0
    rc, v, e, _ = call([float(x) for x in range(1, 101)], 0.07)
    assert rc == 0 and v == 7.0
