#pragma once
#include <cstddef>
#include <cstdint>

// Losses: positive = loss. VaR = k-th smallest, k = ceil(alpha*n), 1-based. No interpolation.
// ES = mean of the (n-k+1) largest losses (Neumaier sum).
// work: caller-allocated buffer of n doubles (input is copied there and sorted). Input is never modified.
// On any non-zero return, out_var/out_es are NOT written.
extern "C" {
int32_t var_es(const double* losses, uint64_t n, double alpha,
               double* work, double* out_var, double* out_es) noexcept;
}
