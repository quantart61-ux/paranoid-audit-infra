# NUMERICAL & MEMORY POLICY
1. Release: -std=c++20 -O2 -Wall -Wextra -Wpedantic -Werror -fno-exceptions -fno-rtti -ffp-contract=off -fno-fast-math. No -ffast-math, no -march=native.
2. Verification: ASan+UBSan build (san.sh). TSan and libFuzzer: not yet done.
3. Input gate: std::isfinite on every boundary double before computation. Never sort unvalidated data.
4. Algorithms: Neumaier sums, Welford variance. VaR/ES: not yet done.
5. Zero hot-path allocation must be a test: not yet done.
6. Gates per module: unit + hypothesis property + NaN/Inf injection + reference comparison + ABI layout test.
