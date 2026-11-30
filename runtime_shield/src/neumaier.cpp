#include "neumaier.h"
#include <cmath>

namespace {
int32_t check(const NeumaierState* s) noexcept {
    if (s == nullptr) return 5;
    if (s->struct_size != sizeof(NeumaierState) || s->abi_version != NEUMAIER_ABI_VERSION) return 4;
    return 0;
}
}  // namespace

extern "C" {

int32_t neumaier_init(NeumaierState* s) noexcept {
    if (s == nullptr) return 5;
    s->struct_size = sizeof(NeumaierState);
    s->abi_version = NEUMAIER_ABI_VERSION;
    s->count = 0;
    s->sum = 0.0;
    s->comp = 0.0;
    return 0;
}

int32_t neumaier_add(NeumaierState* s, double x) noexcept {
    int32_t rc = check(s);
    if (rc != 0) return rc;
    if (!std::isfinite(x)) return 1;
    const double t = s->sum + x;
    double c = s->comp;
    if (std::fabs(s->sum) >= std::fabs(x)) c += (s->sum - t) + x;
    else c += (x - t) + s->sum;
    if (s->count == UINT64_MAX) return 2;  // counter saturated
    if (!std::isfinite(t) || !std::isfinite(c)) return 2;
    s->sum = t;  // commit only after checks pass
    s->comp = c;
    s->count += 1;
    return 0;
}

int32_t neumaier_result(const NeumaierState* s, double* out) noexcept {
    int32_t rc = check(s);
    if (rc != 0) return rc;
    if (out == nullptr) return 5;
    const double r = s->sum + s->comp;
    if (!std::isfinite(r)) return 2;
    *out = r;
    return 0;
}

}  // extern "C"
