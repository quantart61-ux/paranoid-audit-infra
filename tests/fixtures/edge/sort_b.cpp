#include <algorithm>
#include <cmath>
void order(double* a, int n) { std::sort(a, a + n); }
bool check(double x) { return std::isfinite(x); }
