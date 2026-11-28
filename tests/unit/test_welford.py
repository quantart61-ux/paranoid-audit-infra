import ctypes, math, pathlib, statistics
import pytest

import os
LIB = os.environ.get("WELFORD_LIB") or str(pathlib.Path(__file__).resolve().parents[2] / "build" / "libwelford.so")
lib = ctypes.CDLL(str(LIB))

class WelfordState(ctypes.Structure):
    _fields_ = [("struct_size", ctypes.c_uint32), ("abi_version", ctypes.c_uint32),
                ("count", ctypes.c_uint64), ("mean", ctypes.c_double),
                ("m2", ctypes.c_double), ("_reserved", ctypes.c_uint64)]

P = ctypes.POINTER(WelfordState)
lib.welford_init.argtypes = [P];                                   lib.welford_init.restype = ctypes.c_int32
lib.welford_update.argtypes = [P, ctypes.c_double];                lib.welford_update.restype = ctypes.c_int32
lib.welford_variance.argtypes = [P, ctypes.POINTER(ctypes.c_double)]; lib.welford_variance.restype = ctypes.c_int32
lib.welford_layout.argtypes = [ctypes.POINTER(ctypes.c_uint64), ctypes.c_uint32]; lib.welford_layout.restype = ctypes.c_int32

def fresh():
    s = WelfordState()
    assert lib.welford_init(ctypes.byref(s)) == 0
    return s

def variance(s):
    out = ctypes.c_double()
    rc = lib.welford_variance(ctypes.byref(s), ctypes.byref(out))
    return rc, out.value

def test_layout_matches_cpp():
    buf = (ctypes.c_uint64 * 7)()
    assert lib.welford_layout(buf, 7) == 0
    f = WelfordState
    expected = [ctypes.sizeof(f), f.struct_size.offset, f.abi_version.offset,
                f.count.offset, f.mean.offset, f.m2.offset, f._reserved.offset]
    assert list(buf) == expected

def test_init_sets_header():
    s = fresh()
    assert s.struct_size == ctypes.sizeof(WelfordState) and s.abi_version == 1 and s.count == 0

def test_matches_exact_reference():
    data = [0.1 * i - 3.7 for i in range(1, 501)]
    s = fresh()
    for x in data:
        assert lib.welford_update(ctypes.byref(s), x) == 0
    rc, v = variance(s)
    assert rc == 0
    assert v == pytest.approx(statistics.variance(data), rel=1e-12)

def test_large_offset_is_stable():
    data = [1e9 + d for d in (4.0, 7.0, 13.0, 16.0)]
    s = fresh()
    for x in data:
        lib.welford_update(ctypes.byref(s), x)
    rc, v = variance(s)
    assert rc == 0 and v == pytest.approx(30.0, rel=1e-9)

@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_rejects_non_finite_and_keeps_state(bad):
    s = fresh()
    lib.welford_update(ctypes.byref(s), 1.0)
    before = (s.count, s.mean, s.m2)
    assert lib.welford_update(ctypes.byref(s), bad) == 1
    assert (s.count, s.mean, s.m2) == before

def test_variance_needs_two_samples():
    s = fresh()
    lib.welford_update(ctypes.byref(s), 1.0)
    assert variance(s)[0] == 5

def test_null_pointer_rejected():
    assert lib.welford_update(None, 1.0) == 5

def test_abi_mismatch_rejected():
    s = fresh()
    s.abi_version = 99
    assert lib.welford_update(ctypes.byref(s), 1.0) == 4
