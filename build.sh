#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
g++ -std=c++20 -O2 -Wall -Wextra -Wpedantic -Werror \
  -fno-exceptions -fno-rtti -ffp-contract=off -fno-fast-math \
  -fPIC -shared -Iruntime_shield/include \
  runtime_shield/src/welford.cpp runtime_shield/src/neumaier.cpp runtime_shield/src/var_es.cpp -o build/libwelford.so
echo BUILD_OK
