#include "welford.h"
#include "neumaier.h"
#include <cstdio>
#include <cstdlib>
#include <new>

static volatile unsigned long g_allocs = 0;
static volatile bool g_count = false;

void* operator new(std::size_t n) {
    if (g_count) g_allocs = g_allocs + 1;
    void* p = std::malloc(n ? n : 1); // audit-gate: ignore AG002
    if (!p) std::abort();
    return p;
}
void* operator new[](std::size_t n) { return operator new(n); }
void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
void operator delete[](void* p, std::size_t) noexcept { std::free(p); }

int main() {
    WelfordState w;
    NeumaierState s;
    welford_init(&w);
    neumaier_init(&s);
    double var = 0.0, tot = 0.0;

    g_count = true;                       // bắt đầu đếm: hot loop
    for (int i = 0; i < 2000000; ++i) {
        const double x = 0.001 * (i % 1000) - 0.5;
        welford_update(&w, x);
        neumaier_add(&s, x);
    }
    welford_variance(&w, &var);
    neumaier_result(&s, &tot);
    g_count = false;                      // dừng đếm

    std::printf("allocations_in_hot_loop=%lu var=%g sum=%g\n", g_allocs, var, tot);
    return g_allocs == 0 ? 0 : 1;
}
