# C++20 <-> PYTHON ABI CONTRACT
1. Flat extern "C" functions, noexcept, return int32_t status. Built -fno-exceptions.
2. No ownership transfer across the boundary: caller-allocated structs, null checked -> 5.
3. Boundary structs: trivially copyable, standard layout, fixed-width types, first fields uint32 struct_size; uint32 abi_version.
   static_assert on sizeof/offsetof. Python test compares layout via ctypes.
4. Status codes: 0 OK, 1 NON_FINITE_INPUT, 2 INVARIANT_BREACH, 4 ABI_VERSION_MISMATCH, 5 INVALID_ARGUMENT.
   Reserved: 3 CIRCUIT_TRIPPED, 6 LATENCY_BUDGET_EXCEEDED, 7 AUDIT_WRITE_FAILED.
5. State is committed only after every check passes (a rejected input never changes state).
