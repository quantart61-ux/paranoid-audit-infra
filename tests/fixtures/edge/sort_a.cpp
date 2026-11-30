#include <algorithm>
#include <cmath>
bool ok(double x) { return std::isfinite(x); }
void order(double* a, int n) { std::sort(a, a + n); }
