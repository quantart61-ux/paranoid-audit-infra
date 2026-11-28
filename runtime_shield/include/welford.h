#pragma once
#include <cstddef>
#include <cstdint>
#include <type_traits>

constexpr uint32_t WELFORD_ABI_VERSION = 1;
constexpr int32_t WELFORD_OK = 0;
constexpr int32_t WELFORD_ERR_NON_FINITE_INPUT = 1;
constexpr int32_t WELFORD_ERR_INVARIANT_BREACH = 2;
constexpr int32_t WELFORD_ERR_ABI_VERSION_MISMATCH = 4;
constexpr int32_t WELFORD_ERR_INVALID_ARGUMENT = 5;

struct WelfordState {
    uint32_t struct_size;
    uint32_t abi_version;
    uint64_t count;
    double mean;
    double m2;
    uint64_t _reserved;
};

static_assert(sizeof(WelfordState) == 40);
static_assert(offsetof(WelfordState, struct_size) == 0);
static_assert(offsetof(WelfordState, abi_version) == 4);
static_assert(offsetof(WelfordState, count) == 8);
static_assert(offsetof(WelfordState, mean) == 16);
static_assert(offsetof(WelfordState, m2) == 24);
static_assert(offsetof(WelfordState, _reserved) == 32);
static_assert(std::is_trivially_copyable_v<WelfordState>);
static_assert(std::is_standard_layout_v<WelfordState>);

extern "C" {
int32_t welford_init(WelfordState* s) noexcept;
int32_t welford_update(WelfordState* s, double x) noexcept;
int32_t welford_variance(const WelfordState* s, double* out) noexcept;
int32_t welford_layout(uint64_t* out, uint32_t n) noexcept;
}
