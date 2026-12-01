# D1, near powers of two: the noise tolerance is 4 ulps measured at raw = alpha*n.
# Just below 2^e, ulp(raw) is half of ulp(2^e); there raw < nearest, so nearest and ceil
# both give the same k and the tolerance cannot change the result. Just above 2^e,
# ulp(raw) == ulp(2^e). These cases pin both sides.
import math
import pytest
from test_var_es_tolerance import var_of_1_to_n

U64 = math.ulp(64.0)
U1024 = math.ulp(1024.0)


@pytest.mark.parametrize("n, alpha, raw, expected", [
    (100, 0.6399999999999999, math.nextafter(64.0, 0), 64.0),   # 1 ulp below 64
    (100, 0.6400000000000001, 64.0 + U64, 64.0),                 # 1 ulp above: noise
    (100, 0.6400000000000006, 64.0 + 4 * U64, 64.0),             # 4 ulps above: still noise
    (100, 0.6400000000000007, 64.0 + 5 * U64, 65.0),             # 5 ulps above: real
    (10**6, 0.0010240000000000002, 1024.0 + U1024, 1024.0),      # 1 ulp above 1024: noise
    (10**6, 0.0010240000010000002, 1024.000001, 1025.0),         # ~4.4e6 ulps above: real
])
def test_near_power_of_two(n, alpha, raw, expected):
    assert alpha * n == raw
    assert var_of_1_to_n(n, alpha) == expected
