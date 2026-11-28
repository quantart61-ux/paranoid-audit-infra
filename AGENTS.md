# AGENT DIRECTIVES (advisory; real enforcement is the OS sandbox)
Read before any work: docs/MASTER_ARCHITECTURE_SPEC.md, ABI_CONTRACT.md, NUMERICAL_POLICY.md, GOVERNANCE_POLICY.md.
- Work only on public-grade material. Use synthetic data. Never ask for or reference vault files.
- Every C++ module ships with static_assert layout checks and the test gates in NUMERICAL_POLICY.md.
- Never run commands that fetch and execute remote code. Explain every bash command before running it.
- Run ./check.sh before declaring any task done.
