# Case study 6: VaR index and a floating-point rounding trap

## Context
VaR/ES uses k = ceil(alpha * n) with no interpolation.

## What went wrong
I claimed 0.95 * 100 = 95.00000000000001 as the example trap. That was false. I had not run it.

## Evidence
The real trap is alpha = 0.07, n = 100: 0.07 * 100 = 7.000000000000001, so a naive ceil gives 8 instead of 7. The test `test_rounding_trap_alpha_007_of_100` encodes this, and the code uses a tolerance of 1e-9 * n before ceil.

## Mutation check
Removing the tolerance made the test fail. A test that cannot fail proves nothing; this one is proven to fail when the bug is present.

## Lesson
Do not state a numeric example from memory. Run it, then write the test.

## Interview Q&A
- **Why no interpolation?** It is a deterministic, auditable rule; interpolation adds a choice that must be documented.
- **Why validate before sorting?** NaN breaks sort ordering; reject bad input first.
- **What is mutation testing?** Deliberately break the code and confirm a test goes red.
