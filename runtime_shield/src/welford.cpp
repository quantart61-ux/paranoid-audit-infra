#include "welford.h"
#include <cmath>

namespace {
int32_t check_state(const WelfordState* s) noexcept {
    if (s == nullptr) return WELFORD_ERR_INVALID_ARGUMENT;
    if (s->struct_size != sizeof(WelfordState) || s->abi_version != WELFORD_ABI_VERSION)
        return WELFORD_ERR_ABI_VERSION_MISMATCH;
    // a state that can never be produced by this API must not be trusted
    if (!std::isfinite(s->mean) || !std::isfinite(s->m2) || s->m2 < 0.0)
        return WELFORD_ERR_INVARIANT_BREACH;
    return WELFORD_OK;
}
}  // namespace

extern "C" {

int32_t welford_init(WelfordState* s) noexcept {
    if (s == nullptr) return WELFORD_ERR_INVALID_ARGUMENT;
    s->struct_size = sizeof(WelfordState);
    s->abi_version = WELFORD_ABI_VERSION;
    s->count = 0;
    s->mean = 0.0;
    s->m2 = 0.0;
    s->_reserved = 0;
    return WELFORD_OK;
}

int32_t welford_update(WelfordState* s, double x) noexcept {
    int32_t rc = check_state(s);
    if (rc != WELFORD_OK) return rc;
    if (!std::isfinite(x)) return WELFORD_ERR_NON_FINITE_INPUT;
    if (s->count == UINT64_MAX) return WELFORD_ERR_INVARIANT_BREACH;  // counter saturated
    const uint64_t n = s->count + 1;
    const double delta = x - s->mean;
    const double new_mean = s->mean + delta / static_cast<double>(n);
    const double new_m2 = s->m2 + delta * (x - new_mean);
    if (!std::isfinite(new_mean) || !std::isfinite(new_m2)) return WELFORD_ERR_INVARIANT_BREACH;
    s->count = n;  // commit only after every check passes
    s->mean = new_mean;
    s->m2 = new_m2;
    return WELFORD_OK;
}

int32_t welford_variance(const WelfordState* s, double* out) noexcept {
    int32_t rc = check_state(s);
    if (rc != WELFORD_OK) return rc;
    if (out == nullptr || s->count < 2) return WELFORD_ERR_INVALID_ARGUMENT;
    const double v = s->m2 / static_cast<double>(s->count - 1);
    if (!std::isfinite(v)) return WELFORD_ERR_INVARIANT_BREACH;
    *out = v;
    return WELFORD_OK;
}

int32_t welford_layout(uint64_t* out, uint32_t n) noexcept {
    if (out == nullptr || n < 7) return WELFORD_ERR_INVALID_ARGUMENT;
    out[0] = sizeof(WelfordState);
    out[1] = offsetof(WelfordState, struct_size);
    out[2] = offsetof(WelfordState, abi_version);
    out[3] = offsetof(WelfordState, count);
    out[4] = offsetof(WelfordState, mean);
    out[5] = offsetof(WelfordState, m2);
    out[6] = offsetof(WelfordState, _reserved);
    return WELFORD_OK;
}

}  // extern "C"
