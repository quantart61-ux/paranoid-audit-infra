#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
g++ -std=c++20 -O2 -Wall -Wextra -Wpedantic -Werror -ffp-contract=off -fno-fast-math \
  -Iruntime_shield/include \
  tests/alloc/alloc_test.cpp runtime_shield/src/welford.cpp runtime_shield/src/neumaier.cpp \
  -o build/alloc_test
./build/alloc_test
echo ALLOC_OK
