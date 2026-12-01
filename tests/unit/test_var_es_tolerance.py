# D1: the "absorb rounding noise" tolerance in var_es must be a few ulps of alpha*n,
# not a constant that grows with n (old: 1e-9*n). Spec: k = ceil(alpha*n), clamped to [1, n].
import math
import pytest
from test_var_es import call


def var_of_1_to_n(n, alpha):
    rc, v, _, _ = call([float(x) for x in range(1, n + 1)], alpha)
    assert rc == 0
    return v


def test_large_n_real_fraction_not_absorbed():
    # 0.9500000005 * 1e6 = 950000.0005; ceil -> 950001. Old 1e-9*n = 1e-3 absorbed it -> 950000.
    assert 0.9500000005 * 10**6 - 950000 > 4e-4
    assert var_of_1_to_n(10**6, 0.9500000005) == 950001.0


def test_mid_n_real_fraction_not_absorbed():
    # 900.0000000005: ceil -> 901. Old 1e-9*n = 1e-6 absorbed it -> 900.
    assert 0.9000000000005 * 1000 - 900 > 4e-10
    assert var_of_1_to_n(1000, 0.9000000000005) == 901.0


def test_decimal_representation_noise_still_absorbed():
    # 0.07 * 100 == 7.000000000000001 (1 ulp above 7): must still be k=7.
    assert 0.07 * 100 - 7.0 == math.ulp(7.0)
    assert var_of_1_to_n(100, 0.07) == 7.0


@pytest.mark.parametrize("n, alpha, expected", [
    (100, 0.57, 57.0),             # 0.57*100 == 56.99999999999999 (just below an integer)
    (10**6, 0.9499999995, 950000.0),  # 949999.9995: real fraction below an integer
])
def test_just_below_integer(n, alpha, expected):
    assert alpha * n < expected
    assert var_of_1_to_n(n, alpha) == expected


@pytest.mark.parametrize("n, alpha", [
    (10, 0.05),   # raw == 0.5, nearbyint (half-even) -> nearest = 0
    (10, 0.01),   # raw == 0.1 < 0.5, nearest = 0
    (1000, 1e-300),  # raw tiny, nearest = 0
])
def test_tiny_alpha_n_clamps_to_k1(n, alpha):
    assert round(alpha * n) == 0
    assert var_of_1_to_n(n, alpha) == 1.0
