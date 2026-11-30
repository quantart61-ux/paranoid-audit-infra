#include <algorithm>
#include "guard.h"
void order(double* a, int n) { if (!all_finite(a, n)) return; std::sort(a, a + n); }
