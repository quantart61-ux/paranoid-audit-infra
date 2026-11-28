# MASTER ARCHITECTURE SPECIFICATION v3.1
System: Paranoid AI Systems & Quantitative Risk Auditor
Runtime: WSL2 Ubuntu 24.04 | C++20 core + Python 3 verification harness

## 1. Principle: enforcement beats instruction
AGENTS.md is advisory. Security rules are enforced by the OS (bwrap mount hiding, network namespace) or by automated tests.

## 2. Zones
- Zone A (vault): ~/bin/zone-a, no network except unix-socket bridge to local Ollama. Local model is currently not usable as an agent (see Known Limits).
- Zone B (cloud): ~/bin/zone-b, vault and /mnt/c masked. Synthetic data and public-grade code only.

## 3. Data classification
VAULT-ONLY: proprietary formulas, parameters, real data. PUBLIC-GRADE: headers/ABI, synthetic data, reference implementations, tests.
Anything sent to a Zone B provider is assumed retained and possibly trained on.

## 4. Known limits
- Qwen 3.5 9B on an 8GB GPU: slow, loops in agent mode. Choose a smaller non-thinking model before real vault use.
- Same-user Linux; Windows-side Ollama is not sandboxed.
- Audit hash chain detects partial edits only; anchor the head hash externally or use HMAC.

## 5. Sub-specifications
ABI_CONTRACT.md | NUMERICAL_POLICY.md | GOVERNANCE_POLICY.md
