import ctypes, math, struct
import pytest
from hypothesis import given, settings, strategies as st
from test_welford import lib, WelfordState
from test_neumaier import NeumaierState
import test_var_es  # noqa: F401  (registers var_es argtypes on lib)

D = ctypes.c_double
ALLOWED = {0, 1, 2, 4, 5}
U32 = st.integers(0, 2**32 - 1)
ANYFLOAT = st.floats(allow_nan=True, allow_infinity=True)
TAIL = st.binary(min_size=24, max_size=24)   # raw bytes for count, mean, m2


def wbuild(tail, size=None, ver=None):
    s = WelfordState()
    ctypes.memmove(ctypes.addressof(s) + 8, tail, 24)
    s.struct_size = ctypes.sizeof(WelfordState) if size is None else size
    s.abi_version = 1 if ver is None else ver
    return s


@settings(max_examples=500, deadline=None)
@given(TAIL, ANYFLOAT)
def test_welford_update_random_state(tail, x):
    s = wbuild(tail)
    before = bytes(s)
    rc = lib.welford_update(ctypes.byref(s), x)
    assert rc in ALLOWED
    if rc != 0:
        assert bytes(s) == before
    else:
        assert math.isfinite(s.mean) and math.isfinite(s.m2)


@settings(max_examples=500, deadline=None)
@given(TAIL)
def test_welford_variance_random_state(tail):
    s = wbuild(tail)
    out = D(-1.0)
    rc = lib.welford_variance(ctypes.byref(s), ctypes.byref(out))
    assert rc in ALLOWED
    if rc != 0:
        assert out.value == -1.0
    else:
        assert math.isfinite(out.value) and out.value >= 0.0


@settings(max_examples=300, deadline=None)
@given(U32, U32, TAIL)
def test_welford_bad_header_always_rejected(size, ver, tail):
    s = wbuild(tail, size, ver)
    before = bytes(s)
    rc = lib.welford_update(ctypes.byref(s), 1.0)
    if size == ctypes.sizeof(WelfordState) and ver == 1:
        assert rc in ALLOWED
    else:
        assert rc == 4 and bytes(s) == before


def test_welford_counter_saturation_rejected():
    s = wbuild(struct.pack("<Qdd", 2**64 - 1, 1.0, 1.0))
    before = bytes(s)
    assert lib.welford_update(ctypes.byref(s), 2.0) == 2
    assert bytes(s) == before


@settings(max_examples=200, deadline=None)
@given(st.integers(0, 2**32 - 1))
def test_layout_buffer_length_gate(n):
    buf = (ctypes.c_uint64 * 7)()
    rc = lib.welford_layout(buf, n)
    assert rc == (5 if n < 7 else 0)


def test_layout_null_pointer():
    assert lib.welford_layout(None, 7) == 5


@pytest.mark.parametrize("n", [0, 2**40 + 1, 2**63, 2**64 - 1])
def test_var_es_rejects_absurd_n_without_touching_memory(n):
    d = (D * 1)(1.0)
    w = (D * 1)()
    v, e = D(-1.0), D(-1.0)
    rc = lib.var_es(d, n, 0.5, w, ctypes.byref(v), ctypes.byref(e))
    assert rc == 5 and v.value == -1.0 and e.value == -1.0 and w[0] == 0.0


def raw_var_es(losses, alpha):
    n = len(losses)
    arr = (D * n)(*losses)
    work = (D * n)()
    before = bytes(arr)
    v, e = D(-1.0), D(-1.0)
    rc = lib.var_es(arr, n, alpha, work, ctypes.byref(v), ctypes.byref(e))
    return rc, v.value, e.value, bytes(arr) == before


@settings(max_examples=600, deadline=None)
@given(st.lists(ANYFLOAT, min_size=1, max_size=64), ANYFLOAT)
def test_var_es_is_total_and_deterministic_about_errors(losses, alpha):
    rc, v, e, intact = raw_var_es(losses, alpha)
    assert intact and rc in ALLOWED
    alpha_ok = math.isfinite(alpha) and 0.0 < alpha < 1.0
    data_ok = all(math.isfinite(x) for x in losses)
    if not alpha_ok:
        assert rc == 5
    elif not data_ok:
        assert rc == 1
    else:
        assert rc in (0, 2)
    if rc != 0:
        assert v == -1.0 and e == -1.0
    else:
        assert math.isfinite(v) and math.isfinite(e)
        assert e >= v - 1e-9 * (abs(v) + 1.0)


def nbuild(tail):
    s = NeumaierState()
    ctypes.memmove(ctypes.addressof(s) + 8, tail, 24)
    s.struct_size = ctypes.sizeof(NeumaierState)
    s.abi_version = 1
    return s


@settings(max_examples=500, deadline=None)
@given(TAIL, ANYFLOAT)
def test_neumaier_add_random_state(tail, x):
    s = nbuild(tail)
    before = bytes(s)
    rc = lib.neumaier_add(ctypes.byref(s), x)
    assert rc in ALLOWED
    if rc != 0:
        assert bytes(s) == before


@settings(max_examples=500, deadline=None)
@given(TAIL)
def test_neumaier_result_random_state(tail):
    s = nbuild(tail)
    out = D(-1.0)
    rc = lib.neumaier_result(ctypes.byref(s), ctypes.byref(out))
    assert rc in ALLOWED
    if rc != 0:
        assert out.value == -1.0
    else:
        assert math.isfinite(out.value)


def test_neumaier_counter_saturation_rejected():
    s = nbuild(struct.pack("<Qdd", 2**64 - 1, 1.0, 0.0))
    before = bytes(s)
    assert lib.neumaier_add(ctypes.byref(s), 1.0) == 2
    assert bytes(s) == before
