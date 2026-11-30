# NUMERICAL & MEMORY POLICY
1. Release: -std=c++20 -O2 -Wall -Wextra -Wpedantic -Werror -fno-exceptions -fno-rtti -ffp-contract=off -fno-fast-math. No -ffast-math, no -march=native.
2. Verification: ASan+UBSan build (san.sh). ABI fuzzing: hypothesis (tests/unit/test_fuzz_abi.py). libFuzzer: not done. TSan: not applicable, the core has no threads or shared state of its own.
3. Input gate: std::isfinite on every boundary double before computation. Never sort unvalidated data.
4. Algorithms: Neumaier sums, Welford variance. VaR/ES: done (var_es.cpp). Convention: k=ceil(alpha*n), 1-based, no interpolation, caller-allocated work buffer, validate-before-sort.
5. Zero hot-path allocation: enforced by alloc.sh (operator new counter, 0 allowed).
6. Gates per module: unit + hypothesis property + NaN/Inf injection + reference comparison + ABI layout test.
