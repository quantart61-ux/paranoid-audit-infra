import ctypes, math
import pytest
from hypothesis import given, settings, strategies as st
from test_welford import lib

class NeumaierState(ctypes.Structure):
    _fields_ = [("struct_size", ctypes.c_uint32), ("abi_version", ctypes.c_uint32),
                ("count", ctypes.c_uint64), ("sum", ctypes.c_double), ("comp", ctypes.c_double)]

P = ctypes.POINTER(NeumaierState)
lib.neumaier_init.argtypes = [P]; lib.neumaier_init.restype = ctypes.c_int32
lib.neumaier_add.argtypes = [P, ctypes.c_double]; lib.neumaier_add.restype = ctypes.c_int32
lib.neumaier_result.argtypes = [P, ctypes.POINTER(ctypes.c_double)]; lib.neumaier_result.restype = ctypes.c_int32

def total(data):
    s = NeumaierState()
    assert lib.neumaier_init(ctypes.byref(s)) == 0
    for x in data:
        assert lib.neumaier_add(ctypes.byref(s), x) == 0
    out = ctypes.c_double()
    assert lib.neumaier_result(ctypes.byref(s), ctypes.byref(out)) == 0
    return out.value

def naive(data):
    acc = 0.0
    for x in data:
        acc += x
    return acc

def test_layout():
    assert ctypes.sizeof(NeumaierState) == 32
    assert NeumaierState.sum.offset == 16 and NeumaierState.comp.offset == 24

def test_catastrophic_cancellation():
    assert naive([1e100, 1.0, -1e100]) == 0.0    # cong thuong mat so 1
    assert total([1e100, 1.0, -1e100]) == 1.0
    assert total([1.0, 1e100, 1.0, -1e100]) == 2.0

def test_many_small_values():
    assert total([0.1] * 10) == pytest.approx(1.0, abs=1e-15)

@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_rejects_non_finite_and_keeps_state(bad):
    s = NeumaierState(); lib.neumaier_init(ctypes.byref(s))
    lib.neumaier_add(ctypes.byref(s), 1.0)
    before = (s.count, s.sum, s.comp)
    assert lib.neumaier_add(ctypes.byref(s), bad) == 1
    assert (s.count, s.sum, s.comp) == before

def test_null_and_abi_mismatch():
    assert lib.neumaier_add(None, 1.0) == 5
    s = NeumaierState(); lib.neumaier_init(ctypes.byref(s)); s.abi_version = 99
    assert lib.neumaier_add(ctypes.byref(s), 1.0) == 4

finite = st.floats(min_value=-1e12, max_value=1e12, allow_nan=False, allow_infinity=False)

@settings(max_examples=300, deadline=None)
@given(st.lists(finite, min_size=1, max_size=300))
def test_close_to_exact_fsum(data):
    bound = 1e-12 * sum(abs(x) for x in data) + 1e-300
    assert abs(total(data) - math.fsum(data)) <= bound
