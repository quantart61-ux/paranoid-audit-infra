#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
g++ -std=c++20 -O1 -g -Wall -Wextra -Wpedantic -Werror \
  -fno-exceptions -fno-rtti -ffp-contract=off \
  -fsanitize=address,undefined,float-divide-by-zero,float-cast-overflow \
  -fno-sanitize=vptr -fno-sanitize-recover=undefined -fno-omit-frame-pointer \
  -fPIC -shared -Iruntime_shield/include \
  runtime_shield/src/welford.cpp runtime_shield/src/neumaier.cpp runtime_shield/src/var_es.cpp -o build/libwelford_san.so
ASAN_RT="$(g++ -print-file-name=libasan.so)"
WELFORD_LIB="$PWD/build/libwelford_san.so" \
ASAN_OPTIONS=detect_leaks=0:abort_on_error=0 \
LD_PRELOAD="$ASAN_RT" \
  .venv/bin/pytest -q tests
echo SANITIZER_OK
