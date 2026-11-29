#include <algorithm>
#include <cmath>
bool order(double* a, int n) {
    for (int i = 0; i < n; ++i) if (!std::isfinite(a[i])) return false;
    std::sort(a, a + n);
    return true;
}
