# Case study 5: my "naive sum" test passed for the wrong reason

## Context
Neumaier summation exists because naive floating-point addition loses small terms: 1e100 + 1 - 1e100 should be 1.

## What went wrong
The test used Python's `sum([1e100, 1, -1e100])` as the naive baseline. It failed to show the difference, because Python 3.12's `sum()` for floats is itself compensated.

## Fix
Use an explicit loop (`acc += x`) as the baseline. The loop gives 0.0; Neumaier gives 1.0.

## Lesson
A baseline is an assumption. Check that the "bad" version really is bad on your interpreter version before claiming your fix improves on it.

## Interview Q&A
- **Why Neumaier and not Kahan?** Kahan fails when a new term is larger than the running sum; Neumaier handles both orders.
- **Why does this matter for risk code?** Silent precision loss in totals is wrong output with no error.
- **What flags are needed in C++?** `-ffp-contract=off -fno-fast-math`; otherwise the compiler may remove the compensation algebraically.
