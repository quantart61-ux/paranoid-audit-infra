# Tier 2 Specification: `audit-control-plane` (v1 / aligned with Tier 1 v3.x)

Single source of truth for designing, building, and verifying Tier 2 (`audit-control-plane`).
Supersedes all earlier drafts that referenced `"NaN"` string encoding, JSON re-serialization
hashing, or web-driven unlocking of the Tier 1 breaker.

## 0. Mandatory Pre-Read (Normative Tier 1 Sources)

Before writing any code, the implementer MUST read these files directly from
`paranoid-audit-infra` (Tier 1) and treat them as normative for exact field names,
event kinds, and fixture expectations. Never guess field names from memory:

1. `docs/STATUS_AND_PLAN.md` (sections 3 & 4)
2. `docs/GOVERNANCE_POLICY.md`
3. `governance/audit.py`, `governance/breaker.py`, `governance/risk_cli.py`
4. `tests/fixtures/audit_v2/` (all 13 `.jsonl` files and the fixture manifest)

If any detail in this spec conflicts with the verified Tier 1 code or fixtures, STOP and
ask the owner before coding.

---

## 1. Purpose & Architectural Role

`audit-control-plane` is a separate TypeScript monorepo (`pnpm` workspaces) sitting
downstream of `paranoid-audit-infra` (Tier 1).

It serves two complementary goals:
1. **Technical role:** An independent, second-language (TypeScript) forensic verifier,
   centralized multi-stream audit store, background tamper-detection worker, and
   human-approval ledger for Tier 1 `audit_v2` logs.
2. **Engineering standard:** Demonstrates end-to-end Clean Architecture + DDD with
   tool-enforced architectural boundaries (`dependency-cruiser`), strict TypeScript,
   cross-language byte-exact verification against Tier 1's 13 golden fixtures, and
   disciplined AI-assisted vertical slices (small PRs, tests red-before-green, CI).

### Hard Trust Boundaries
- **One-way data flow:** Tier 1 pushes raw `audit_v2` JSONL batches to Tier 2.
- **Tier 2 NEVER unlocks Tier 1:** Recording a recovery approval in Tier 2 writes only
  to Tier 2's own `recovery_approvals` ledger table. It MUST NOT append to Tier 1's
  hash chain and MUST NOT transition Tier 1's breaker. The operator still runs
  `risk_cli ack` manually on Tier 1; Tier 2 reflects `RECOVERY_PENDING` / `NORMAL` only
  after ingesting the verified Tier 1 log entries containing `HUMAN_ACK` and subsequent
  clean evaluations. The Web UI MUST state this explicitly.

---

## 2. Monorepo Layout & Tool-Enforced Boundaries

```text
audit-control-plane/
├── CLAUDE.md                        # Concise working rules (<200 words)
├── .claude/
│   └── commands/
│       ├── plan-slice.md            # Vertical slice planning + red test first
│       ├── arch-audit.md            # Clean Architecture & DDD boundary audit
│       └── verify-all.md            # typecheck + dep-cruise + vitest
├── docs/
│   ├── ARCHITECTURE.md              # Layer diagram & dependency rules
│   ├── DOMAIN_RULES.md              # Audit v2 contract & 4-state breaker rules
│   └── API_CONTRACT.md              # Raw NDJSON ingest & REST endpoints
├── fixtures/
│   └── audit_v2/                    # Byte-identical copy of Tier 1's 13 fixtures + manifest
├── packages/
│   ├── domain/                      # ZERO external runtime dependencies, pure TypeScript
│   │   ├── entities/                # AuditEntry, CircuitBreakerSnapshot, RecoveryApproval
│   │   ├── value-objects/           # Sha256Hash, MonotonicNs (BigInt), NonFinite
│   │   ├── parser/                  # Strict lossless JSON parser (no plain JSON.parse)
│   │   ├── services/                # HashChainVerifier, BreakerStateMachine
│   │   └── errors/                  # Branded domain errors + Result<T, E>
│   └── application/                 # Depends ONLY on packages/domain
│       ├── ports/                   # AuditRepository, BreakerRepository, ApprovalRepository, AlertBus
│       └── use-cases/               # IngestAuditBatch, VerifyChainIntegrity, RecordRecoveryApproval
├── apps/
│   ├── api/                         # Fastify + Zod + Drizzle ORM (PostgreSQL 16)
│   ├── worker/                      # Periodic background chain verifier + tamper alert
│   └── web/                         # Next.js (App Router) + Tailwind CSS dashboard
├── scripts/
│   └── demo_e2e.sh                  # Reproducible end-to-end demo script
├── .dependency-cruiser.cjs          # Hard build-gate on layer imports
├── .github/workflows/ci.yml         # Runs on every PR and push to main
└── docker-compose.yml               # PostgreSQL 16 + API + Worker + Web

```

### Mandatory Static Gates

* **TypeScript (`tsconfig.base.json`):** `strict: true`, `noUncheckedIndexedAccess: true`,
`exactOptionalPropertyTypes: true`, `noImplicitOverride: true`.
* **Dependency rules (`.dependency-cruiser.cjs`):**
* `packages/domain` MUST NOT import `packages/application`, `apps/*`, `node:*`, or any
third-party npm package. Cryptography is injected via a pure port type
`type Sha256HexFn = (chunks: readonly Uint8Array[]) => string` so `domain` remains
100% pure and runtime-agnostic.
* `packages/application` MUST NOT import `apps/*`, database drivers, Drizzle, Fastify,
or Next.js.
* `apps/web` MUST NOT import `apps/api`, `apps/worker`, or database modules.


* **No unchecked throws in domain:** `packages/domain` returns explicit `Result<T, DomainError>`.

---

## 3. Cross-Language Audit Log v2 Verification Contract

This is the highest-priority technical contract. `HashChainVerifier` MUST match Tier 1's
Python verifier on **13/13 golden fixtures** in `fixtures/audit_v2/` (verified via Vitest).

### 3.1. Line Framing (Operating on Raw `Uint8Array` Bytes)

1. Never verify from parsed-and-re-serialized JSON. Accept raw bytes (`Uint8Array`).
2. Empty input (0 bytes) = valid empty stream (0 records).
3. Reject if ANY byte `0x0D` (`\r`) appears anywhere in the line/stream (`CRLF_REJECTED`).
4. Every record line MUST terminate with exactly one `0x0A` (`\n`). If the final bytes do
not end with `0x0A`, reject as `TORN_LINE`.
5. Strip that single trailing `0x0A`. Validate UTF-8 strictly (`TextDecoder('utf-8', { fatal: true })`);
invalid UTF-8 = reject (`INVALID_UTF8`).
6. Match the suffix `,"entry_hash":"([0-9a-f]{64})"}` anchored at absolute end of string
(`$` WITHOUT the `m` flag, after verifying no `\n` remains in the line).
7. Reconstruct `body_bytes` directly from raw UTF-8 bytes:
`body_bytes = concat(line_bytes.subarray(0, suffixByteOffset), Uint8Array.of(0x7D))`
(i.e. everything before `,"entry_hash":...` plus closing `}`).
8. Compute `expected = sha256(ascii(prev_hash), body_bytes)`.
* Genesis record (`seq_id` = first record per Tier 1): `prev_hash` MUST be exactly
64 ASCII `'0'` characters.
* Subsequent records: `prev_hash` MUST equal the previous record's `entry_hash`.
* If `expected !== suffix_hash`, reject (`HASH_MISMATCH`).



### 3.2. Strict Lossless JSON Parsing of `body_bytes`

**Do NOT use native `JSON.parse` for verification.** Native `JSON.parse` silently keeps
the last duplicate key, rounds integers above `2^53 - 1`, and parses `1e999` as `Infinity`.

Implement a small, dedicated strict RFC 8259 recursive-descent JSON parser inside
`packages/domain/parser/` (~200–250 LOC) with these exact rules:

1. **Root type:** Must be a JSON object; reject arrays/primitives (`INVALID_ROOT_TYPE`).
2. **Duplicate keys:** Reject duplicate keys at ANY nesting depth (`DUPLICATE_KEY`),
including any `entry_hash` key inside `body_bytes` (`EMBEDDED_ENTRY_HASH`).
3. **Non-standard literals:** Reject bare `NaN`, `Infinity`, `-Infinity` (`INVALID_LITERAL`).
4. **Numbers:**
* Integers (no `.` and no `e`/`E`): parse losslessly as `BigInt`. Reject any integer
outside signed 64-bit range `[-2^63, 2^63 - 1]` (`INT64_OUT_OF_RANGE`). Preserve
values above `2^53 - 1` (e.g., `monotonic_ns`) exactly as `BigInt`.
* Floating-point numbers (contains `.` or `e`/`E`): parse to IEEE-754 `number`;
if `!Number.isFinite(val)` (e.g., `1e999`, `-1e999`), reject (`FLOAT_OVERFLOW`).


5. **`$`-key invariant (recursive across all objects inside objects and arrays):**
* Reject ANY object containing a key starting with `$`, **EXCEPT** an object whose
ONLY key is `"$nf"` and whose value is strictly one of `"NaN"`, `"+Inf"`, or `"-Inf"`
(`FORBIDDEN_DOLLAR_KEY`).
* Map valid `{"$nf": ...}` into the `NonFinite` value object so it can NEVER collide
with the plain string `"NaN"`.


6. **Record invariants (align exact field names with Tier 1 `governance/audit.py`):**
* `"v"` MUST equal `2n` (`UNSUPPORTED_VERSION`).
* `seq_id`: strict consecutive integer sequence (verify exact genesis index and any
`REBASELINE` rules against Tier 1 `governance/audit.py` and `risk_cli.py`).
* `monotonic_ns`: `BigInt`, strictly non-decreasing (`monotonic_ns[i] >= monotonic_ns[i-1]`).
* `prev_hash`: exact 64 lowercase hex chars matching expected chain link.



---

## 4. Domain Services & Application Use Cases

### 4.1. `BreakerStateMachine` (`packages/domain/services/`)

States: `NORMAL`, `DEGRADED`, `TRIPPED`, `RECOVERY_PENDING`.
Exact transition rules MUST mirror `governance/breaker.py` and `docs/GOVERNANCE_POLICY.md`:

* `TRIPPED -> NORMAL` directly MUST return `Result.err(INVALID_TRANSITION)`.
* `TRIPPED -> RECOVERY_PENDING` ONLY upon processing a verified `HUMAN_ACK` event from Tier 1.
* `RECOVERY_PENDING -> NORMAL` ONLY after `K` consecutive clean evaluations; any fault
during `RECOVERY_PENDING` transitions immediately back to `TRIPPED`.
* Fault classification (`OK`, `SOFT_SLOW`, `HARD_DEADLINE`, `NON_FINITE`,
`INVARIANT_BREACH`, `ABI_MISMATCH`, `AUDIT_WRITE_FAILED`, `HUMAN_ACK`, etc.) MUST be
read directly from Tier 1 `governance/breaker.py`.

### 4.2. Application Use Cases (`packages/application/use-cases/`)

1. **`IngestAuditBatch`:**
* Input: `streamId`, raw `Uint8Array` payload (`application/x-ndjson`).
* Loads current stream tail (`lastSeqId`, `lastEntryHash`, `lastMonotonicNs`,
`breakerSnapshot`) from repositories inside a DB transaction (or locks the stream row).
* **Idempotency & Conflict safety:**
* If incoming records overlap existing `(stream_id, seq_id)`:
* Exact byte-for-byte match on `raw_line` -> skip safely (idempotent retry).
* Any byte mismatch for an existing `(stream_id, seq_id)` -> abort transaction,
return `CONFLICT_TAMPER` (HTTP `409`), emit alert via `AlertBus`.




* Verifies all new lines via `HashChainVerifier` chained to the stored head hash.
* Persists each entry's exact `raw_line` bytes (`BYTEA`), indexed metadata (`seq_id`,
`monotonic_ns` as `BIGINT`, `wall_utc`, `event_kind`, `prev_hash`, `entry_hash`),
and updated `CircuitBreakerSnapshot` atomically.


2. **`VerifyChainIntegrity`:**
* Streams all stored `raw_line` rows ordered by `seq_id ASC` for a `streamId`.
* Re-runs `HashChainVerifier` from genesis using ONLY `raw_line` bytes.
* Records verification run result (`HEALTHY` or `TAMPER_DETECTED` with failing
`seq_id` and error code) and dispatches `AlertBus` on failure.


3. **`RecordRecoveryApproval`:**
* Validates `operatorId` (non-empty) and `reason` (non-empty) and checks stream is
currently in `TRIPPED` state.
* Appends an immutable row to `recovery_approvals` referencing `(streamId, trippedSeqId)`.
* Returns the saved approval record + exact CLI command hint for Tier 1 (`risk_cli ack`).
* Does NOT modify `audit_entries` and does NOT change breaker state.



---

## 5. Infrastructure (`apps/`) & Persistence

### 5.1. PostgreSQL 16 Schema (Drizzle ORM in `apps/api`)

* `audit_streams`: `stream_id` (PK), `breaker_state`, `clean_streak`, `head_seq_id`
(`BIGINT`), `head_hash` (`CHAR(64)`), `last_monotonic_ns` (`BIGINT`),
`integrity_status` (`HEALTHY | TAMPER_DETECTED | UNCHECKED`), `last_verified_at`.
* `audit_entries`: `stream_id`, `seq_id` (`BIGINT`), `raw_line` (`BYTEA NOT NULL`),
`prev_hash` (`CHAR(64)`), `entry_hash` (`CHAR(64)`), `monotonic_ns` (`BIGINT`),
`wall_utc` (`TIMESTAMPTZ`), `event_kind` (`TEXT`), `ingested_at` (`TIMESTAMPTZ`).
Primary key / unique constraint: `(stream_id, seq_id)`.
* `recovery_approvals`: `id` (UUID PK), `stream_id`, `tripped_seq_id` (`BIGINT`),
`operator_id` (`TEXT NOT NULL`), `reason` (`TEXT NOT NULL`),
`approved_at` (`TIMESTAMPTZ NOT NULL`).

### 5.2. `apps/api` (Fastify + Zod)

Register a custom raw-buffer content-type parser for `application/x-ndjson` (never parse
ingest body as JSON). Enforce a configurable max body size limit.

* `POST /v1/streams/:streamId/ingest` (`Content-Type: application/x-ndjson`) -> `201`
(with `{ ingested, skipped, headSeqId, headHash, breakerState }`), `409` on byte conflict,
`422` on verification error (returning exact domain error code + line number).
* `GET /v1/streams/:streamId/status` -> stream breaker snapshot, head hash, latest worker
integrity status, and recent approvals.
* `GET /v1/streams/:streamId/entries?afterSeq=&limit=` -> paginated entries (including
structured `NonFinite` markers).
* `POST /v1/streams/:streamId/approvals` (JSON validated with Zod) -> `201` (or `409` if
stream is not `TRIPPED`).
* `GET /health` -> DB connectivity check.

### 5.3. `apps/worker`

* Independent Node/TS process polling PostgreSQL on a configurable interval (default 10s,
plus a `--once` flag for deterministic tests and E2E scripts).
* Runs `VerifyChainIntegrity` on all streams, updates `integrity_status` and
`last_verified_at`, and logs structured alerts on `TAMPER_DETECTED`.

### 5.4. `apps/web` (Next.js App Router + Tailwind CSS)

Single clean operational dashboard (no bloat, no fake metrics):

* Stream selector + large Circuit Breaker state badge (`NORMAL` / `DEGRADED` / `TRIPPED` /
`RECOVERY_PENDING`) + Worker Integrity badge (`HEALTHY` / `TAMPER_DETECTED`).
* Event table displaying `seq_id`, `event_kind`, truncated `entry_hash`, `wall_utc`, and
visually distinct badges for `NonFinite` (`$nf: NaN/+Inf/-Inf`) vs string `"NaN"`.
* Recovery Approval panel (enabled when `TRIPPED`): form (`operatorId`, `reason`),
approval history list, and a permanent prominent notice:
> **"Approval Ledger Only — Approving here does NOT unlock the Tier 1 circuit breaker.
> Run `risk_cli ack` manually on Tier 1 and ingest the resulting log batch."**



---

## 6. End-to-End Demo Script (`scripts/demo_e2e.sh`)

Must run reproducibly against `docker compose up -d` (using real logs generated by Tier 1
`risk_cli` or exported fixtures):

1. Push 20 clean Tier 1 entries -> API returns `201`; status shows `NORMAL`, worker `--once`
marks `HEALTHY`.
2. Push a Tier 1 batch containing a `NaN` fault (`{"$nf":"NaN"}` -> `TRIPPED`) -> status
transitions to `TRIPPED`.
3. Tamper test: modify 1 byte of `raw_line` directly in PostgreSQL via `psql` -> run
worker `--once` -> status flips to `TAMPER_DETECTED` (then restore the byte to continue).
4. Submit a recovery approval via `POST /v1/streams/:id/approvals` -> verify approval is
stored AND breaker state remains `TRIPPED` (proving Tier 2 never unlocks Tier 1).
5. Push the subsequent Tier 1 `HUMAN_ACK` + `K` clean entries -> status transitions
`TRIPPED -> RECOVERY_PENDING -> NORMAL`, worker `--once` marks `HEALTHY`.

---

## 7. Delivery Order & Stop Gates (Vertical Slices)

Do NOT jump ahead to later phases until the current phase passes all checks and mutation
tests:

1. **Phase 1 — Repo Scaffold & Guardrails:** pnpm monorepo, strict `tsconfig`,
`.dependency-cruiser.cjs` (proven with a deliberate forbidden import that fails lint),
`CLAUDE.md`, `.claude/commands/*`, copy 13 golden fixtures byte-identically from Tier 1
(verify with `sha256sum`), CI workflow skeleton.
2. **Phase 2 — `packages/domain` + 13/13 Golden Fixtures (HARD STOP GATE):**
Strict JSON parser, `NonFinite`, `Sha256Hash`, `MonotonicNs`, `HashChainVerifier`,
`BreakerStateMachine`. Must pass **13/13 golden fixtures** plus mutation tests (breaking
duplicate-key check, `$`-key check, `1e999` overflow check, `2^53` BigInt precision,
CRLF check, or `TRIPPED -> NORMAL` guard must turn Vitest red).
3. **Phase 3 — `packages/application` + Drizzle Schema & Postgres Integration Tests:**
Use cases + real PostgreSQL container tests covering batch ingest, idempotent retry,
byte-conflict rejection (`409`), and approval ledger isolation.
4. **Phase 4 — `apps/api` + `apps/worker` + `docker-compose.yml`:**
Raw `application/x-ndjson` endpoint, worker `--once` tamper detection proven by 1-byte
SQL mutation test.
5. **Phase 5 — `apps/web`:** Operational dashboard + explicit non-unlocking banner.
6. **Phase 6 — E2E Demo, Docs & Release Hygiene:** `scripts/demo_e2e.sh` green from a clean
checkout, `docs/ARCHITECTURE.md` / `DOMAIN_RULES.md` / `API_CONTRACT.md`, concise
`README.md` with verified commands only.

---

## 8. Out of Scope (Do Not Add Without Owner Request)

Signed reverse-channel unlock tokens to Tier 1, multi-tenant auth/SSO/RBAC, WebSockets/SSE,
Kubernetes/Helm/Terraform, Prometheus/Grafana stack, S3 cold storage, AI/LLM calls inside
Tier 2, 0–100 compliance scores, SARIF export.

