#include "var_es.h"
#include <algorithm>
#include <cmath>

extern "C" {

int32_t var_es(const double* losses, uint64_t n, double alpha,
               double* work, double* out_var, double* out_es) noexcept {
    if (losses == nullptr || work == nullptr || out_var == nullptr || out_es == nullptr) return 5;
    if (n == 0 || n > (1ULL << 40)) return 5;
    if (!std::isfinite(alpha) || !(alpha > 0.0) || !(alpha < 1.0)) return 5;

    // Validate EVERYTHING before sorting (NaN would break strict weak ordering).
    for (uint64_t i = 0; i < n; ++i) {
        if (!std::isfinite(losses[i])) return 1;
        work[i] = losses[i];
    }
    std::sort(work, work + n);

    const double dn = static_cast<double>(n);
    const double raw = alpha * dn;
    const double nearest = std::nearbyint(raw);
    uint64_t k;
    // Absorb only real rounding noise: alpha's decimal representation (<=0.5 ulp) plus the
    // product rounding (<=0.5 ulp) is ~1-2 ulps of raw; 4 ulps gives margin. Must not grow with n.
    const double ulp_raw = std::nextafter(raw, HUGE_VAL) - raw;
    if (std::fabs(raw - nearest) <= 4.0 * ulp_raw) k = static_cast<uint64_t>(nearest);
    else k = static_cast<uint64_t>(std::ceil(raw));
    if (k < 1) k = 1;
    if (k > n) k = n;

    double sum = 0.0, comp = 0.0;  // Neumaier
    for (uint64_t i = k - 1; i < n; ++i) {
        const double x = work[i];
        const double t = sum + x;
        if (std::fabs(sum) >= std::fabs(x)) comp += (sum - t) + x;
        else comp += (x - t) + sum;
        sum = t;
    }
    const double es = (sum + comp) / static_cast<double>(n - k + 1);
    if (!std::isfinite(es)) return 2;

    *out_var = work[k - 1];
    *out_es = es;
    return 0;
}

}  // extern "C"
