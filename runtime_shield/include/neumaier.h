#pragma once
#include <cstddef>
#include <cstdint>
#include <type_traits>

constexpr uint32_t NEUMAIER_ABI_VERSION = 1;

struct NeumaierState {
    uint32_t struct_size;
    uint32_t abi_version;
    uint64_t count;
    double sum;
    double comp;
};

static_assert(sizeof(NeumaierState) == 32);
static_assert(offsetof(NeumaierState, count) == 8);
static_assert(offsetof(NeumaierState, sum) == 16);
static_assert(offsetof(NeumaierState, comp) == 24);
static_assert(std::is_trivially_copyable_v<NeumaierState>);
static_assert(std::is_standard_layout_v<NeumaierState>);

extern "C" {
int32_t neumaier_init(NeumaierState* s) noexcept;
int32_t neumaier_add(NeumaierState* s, double x) noexcept;
int32_t neumaier_result(const NeumaierState* s, double* out) noexcept;
}
