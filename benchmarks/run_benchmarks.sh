#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
./build.sh >/dev/null
.venv/bin/python benchmarks/run_benchmarks.py
