# Task Plan: AEO Stage 0.6.24 — Artifact Integrity, Secure Staging & Durable Recovery Engineering

## Product & Architecture North Star
Make artifact transfer, staging, validation, import preparation, and worker-attempt recovery reliable under malformed inputs, interrupted transfers, duplicate messages, process crashes, and adversarial filesystem conditions:
1. **Workstream A — Protocol Compatibility & Wire-Contract Verification:** Verify the actual 24-byte big-endian wire protocol in `src/bridge/protocol.py`, correct documentation discrepancies, preserve full backward compatibility with Stage 0.6.22/0.6.23 valid frames, validate header, sequence arithmetic, CRC-32C Castagnoli, and ACK semantics.
2. **Workstream B — Hardened Artifact Staging:** Implement `src/runtime/secure_staging.py` (or within `src/orchestration/`) providing centralized Windows-safe path validation, ADS rejection, reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9`), trailing dot/space normalization, short 8.3 alias prevention, Unicode normalization, reparse point / junction detection, and handle-relative or safe non-escaping containment. Ensure deterministic attempt-bound staging directories (`scratch/staging/<task_id>/<attempt_id>/`).
3. **Workstream C — Artifact Transfer Integrity:** Implement end-to-end artifact transfer protocol binding: `task_id`, `attempt_id`, `dispatch_id`, `artifact_id`, `relative_path`, `chunk_index`, `total_chunks`, `chunk_length`, `artifact_length`, `artifact_sha256`. Handle chunk ordering, duplicates, missing chunks, length bounds, and atomic transition from partial to staged file.
4. **Workstream D — Durable Dispatch & Crash Recovery:** Implement durable dispatch intent (outbox pattern in SQLite `task_attempts` and `control_plane_tasks`), distinguishing created, attempt persisted, intent persisted, transmitted, acknowledged, executing, result received, validated, committed, outcome unknown. Recovery must reconcile ALL nonterminal attempts and tasks across all transient crash points.
5. **Workstream E — Verification & Completion Semantics:** Refine lifecycle and morning report to formally enforce the evidence hierarchy: `RESULT_RECEIVED` -> `STRUCTURALLY_VALIDATED` -> `ARTIFACTS_VERIFIED` -> `EXECUTION_VERIFIED` -> `ENGINEERING_ACCEPTED`. Ensure synthetic hashes are never reported as independent engineering proof.
6. **Workstream F — Git Quarantine Import Preparation (`src/worktree/git_plumbing.py`):** Implement isolated quarantine Git object importer that ingests validated staged artifact bytes into a detached quarantine bare Git repository, validating object identities, trees, and commit structures without worktree checkout or canonical ref modification.
7. **Workstream G — Heartbeat, Watchdog & Cancellation:** Implement worker heartbeat tracking with timeouts and distinct silence detection, alongside attempt-bound task cancellation requests and confirmations.
8. **Workstream H & Testing — Comprehensive Test Battery & Demonstration:** Deliver `tests/test_stage0_6_24_artifact_integrity.py`, fix `test_stage0_6_23_worker_bridge.py` test timeout, run regression battery across all stages, and execute standalone demonstration `scratch/demonstrate_stage_0_6_24_artifact_integrity.py`.
9. **Master Report & Working Memory:** Author single consolidated report `scratch/stage_0_6_24_engineering_master_report.md` covering all sections A through O, publish identical brain artifact, update `findings.md` and `progress.md`.

---

## Mandatory Host Safety Invariants
- Host: Windows 11 Home Single Language (OS Build 26200.9711, AMD64, NTFS, CPython 3.11.5).
- Standard unprivileged user: `tamil` (`HPV\tamil`, `is_admin: false`).
- Zero Administrator Elevation / UAC prompts.
- Zero Worker Account creation (`aeo-worker*` accounts strictly absent from local SAM).
- `seclogon` service: State `Running / Manual` (`DEMAND_START` undisturbed).
- Zero QEMU, KVM, VirtualBox, or Docker installations on Windows host.
- Zero external network listeners: strictly loopback `127.0.0.1` binding, never `0.0.0.0`.
- Zero arbitrary candidate-code execution: worker process is a functional IPC prototype, not an isolated OS sandbox.
- Canonical Git worktree: preserve all 38 pre-existing historical tracked modifications; zero destructive operations.

---

## Phases & Execution Progress
- [x] **Phase 1: Baseline Preservation & Reconnaissance Audit** <!-- id: p1 -->
  - Verify host invariants and Git baseline (38 tracked modifications, 284+ untracked files).
  - Investigate `seclogon` test behavior on host and resolve `test_multi_process_happy_path` timing limit.
  - Audit source files across `src/bridge/`, `src/tasks/`, `src/orchestration/`, `src/worktree/`, `src/runtime/`.
- [x] **Phase 2: Workstream A — Protocol Wire-Contract Verification & Framing Tests** <!-- id: p2 -->
  - Verify actual wire format in `src/bridge/protocol.py` (24-byte header: magic, version, ftype, flags, res, stream_id, seq, payload_len, crc32c).
  - Add compatibility tests verifying Stage 0.6.22/0.6.23 frame handling, ACK semantics, invalid magic/version/CRC rejection, oversized payloads.
- [x] **Phase 3: Workstream B — Hardened Artifact Staging & Path Sanitization** <!-- id: p3 -->
  - Implement `src/orchestration/secure_staging.py`:
    - Rigorous path sanitization rejecting `../`, absolute paths, UNC paths (`\\`), device paths (`\\.\`), NT paths (`\??\`), ADS (`:`), reserved names (`CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9`), trailing dots/spaces, short 8.3 aliases, and Unicode normalization pitfalls.
    - Junction and reparse-point detection preventing filesystem escapes.
    - Attempt-isolated directory structure: `<staging_root>/<task_id>/<attempt_id>/`.
    - Safe cleanup and directory deletion.
- [x] **Phase 4: Workstream C — Artifact Transfer Integrity with 10-Tuple Binding** <!-- id: p4 -->
  - Update `src/bridge/messages.py` and `src/runtime/ipc_client.py` with full transfer identity: `task_id`, `attempt_id`, `dispatch_id`, `artifact_id`, `relative_path`, `chunk_index`, `total_chunks`, `chunk_length`, `artifact_length`, `artifact_sha256`.
  - Implement chunk validation, sequential assembly, duplicate/missing chunk detection, and atomic staging transition in `src/orchestration/control_plane.py`.
- [x] **Phase 5: Workstream D — Durable Dispatch Intent, Outbox & Comprehensive Recovery** <!-- id: p5 -->
  - Extend `src/tasks/lifecycle.py` schema with dispatch intent persistence in `task_attempts`.
  - Reconcile all nonterminal attempts and tasks during crash recovery (`recover_interrupted_tasks`).
  - Implement deterministic deduplication preventing duplicate task completion or cross-attempt injection.
- [x] **Phase 6: Workstream E — Verification & Completion Semantics** <!-- id: p6 -->
  - Refine lifecycle states and result validation: `RESULT_RECEIVED`, `STRUCTURALLY_VALIDATED`, `ARTIFACTS_VERIFIED`, `EXECUTION_VERIFIED`, `ENGINEERING_ACCEPTED`.
  - Update `src/reporting/morning_report.py` to reflect precise assurance levels.
- [x] **Phase 7: Workstream F — Git Quarantine Import Preparation** <!-- id: p7 -->
  - Implement `src/worktree/git_plumbing.py`:
    - Disconnected temporary Git quarantine repo.
    - Safe ingestion of staged artifacts into Git blobs via `git hash-object -w`.
    - Tree synthesis via `git mktree`.
    - Commit creation and ancestry checking without worktree checkout or canonical ref modification.
- [x] **Phase 8: Workstream G — Heartbeat, Watchdog & Cancellation** <!-- id: p8 -->
  - Implement heartbeat tracking in `AEOControlPlane` with configurable timeout and silence detection.
  - Implement attempt-bound cancellation protocol (`TASK_CANCEL` -> `TASK_CANCELLED`).
- [x] **Phase 9: Workstream H & Testing — Comprehensive Tests & Live Demonstration** <!-- id: p9 -->
  - Implement `tests/test_stage0_6_24_artifact_integrity.py`.
  - Fix timeout in `tests/test_stage0_6_23_worker_bridge.py`.
  - Run all regression test suites across stages.
  - Implement and run standalone demonstration `scratch/demonstrate_stage_0_6_24_artifact_integrity.py`.
- [x] **Phase 10: Master Report Generation & Working Memory Closure** <!-- id: p10 -->
  - Author `scratch/stage_0_6_24_engineering_master_report.md` covering sections A through O.
  - Publish identical brain artifact.
  - Update `findings.md` and `progress.md`.
  - Append mandatory Skill Execution & Provenance Ledger.

---

# AEO Stage 0.6.25 — Execution Reliability & Recovery Correctness Plan

**Stage Goal:** Make local multi-process orchestration reliable across Control Plane crashes, worker restarts/crashes, IPC disconnects, interrupted/duplicate artifact transfers, cancellation races, duplicate/stale/conflicting results, and resource exhaustion within Scope A (Windows Control Plane + loopback synthetic worker).

- [x] **Phase 0: Baseline Inspection & Host/Git Safety Gate** <!-- id: p25-0 -->
  - Verify `is_admin == False`, SAM `aeo-worker*` absent, `seclogon` untouched, `HEAD` & tracked modifications preserved.
  - Inspect Stage 0.6.24 protocol, lifecycle, worker, control plane, staging, result collector, morning report, and git plumbing implementations.
- [x] **Phase 1: Workstream D Core — Deterministic Fault-Injection Hook Infrastructure** <!-- id: p25-1 -->
  - Implement `src/orchestration/fault_injection.py` with all 17 named checkpoints (disabled by default; exception and process termination hooks).
- [x] **Phase 2: Workstream A — Recoverable, Idempotent Dispatch Delivery & Worker Ledger** <!-- id: p25-2 -->
  - Extend `src/bridge/messages.py` with `dispatch_digest`, `TASK_CANCEL_ACK`, `DISPATCH_REJECTED`, `WORKER_STATE_QUERY`, `WORKER_STATE_RESPONSE`.
  - Extend `src/tasks/lifecycle.py` with `TRANSMISSION_ATTEMPTED`, `WORKER_ACCEPTED`, `dispatch_digest`, durable outbox transitions, and recovery reconciliation without pre-transmission blind re-queue when socket send was attempted.
  - Extend `src/runtime/worker_process.py` & `src/runtime/ipc_client.py` with persistent bounded worker-side SQLite acceptance/result ledger (`--state-dir`), duplicate idempotent replay, mismatch/stale rejection, and `WORKER_STATE_QUERY` handling.
- [x] **Phase 3: Workstream B — Cancellation Semantics & Race Handling** <!-- id: p25-3 -->
  - Extend `AttemptStatus`/`ControlPlaneTaskStatus` & `cancellation_requests` table (`CANCEL_REQUESTED`, `CANCEL_DELIVERED`, `CANCEL_ACKNOWLEDGED`, `CANCELLED`, `CANCEL_OUTCOME_UNKNOWN`, race `COMPLETED`).
  - Wire `cancel_task()` in `control_plane.py` + `TASK_CANCEL` cooperative handling & `TASK_CANCEL_ACK`/`TASK_CANCELLED` in `worker_process.py`.
- [x] **Phase 4: Workstream C — Operational Heartbeat Watchdog** <!-- id: p25-4 -->
  - Implement `src/orchestration/watchdog.py` (`WorkerHealthState` state machine, monotonic clock, background daemon thread with clean shutdown, health callbacks/transitions).
  - Add periodic worker heartbeats during idle/active waits in `worker_process.py` and integrate watchdog lifecycle + `worker_health` persistence into `control_plane.py`.
- [x] **Phase 5: Workstream E — Duplicate, Stale & Conflicting Result Handling** <!-- id: p25-5 -->
  - Add SQLite `task_results` table with uniqueness constraints on `result_id` and `(task_id, attempt_number, dispatch_id)` + `result_digest`.
  - Enforce idempotent replay vs `CONFLICTING_RESULT` conflict flagging vs stale/late result rejection and cancel-race resolution.
- [x] **Phase 6: Workstream F — Artifact Transfer Resource Limits & Partial Transfer Recovery** <!-- id: p25-6 -->
  - Add configurable `ArtifactResourceLimits` enforcing pre-allocation checks on all 8 required bounds in `SecureStagingManager`, `worker_process.py`/`ipc_client.py` (where applicable), and `AEOControlPlane`.
  - Persist partial artifact chunk state in SQLite (`artifact_transfers`) and reconcile/cleanup `.part` temps safely after CP/worker crashes without deleting committed artifacts.
- [x] **Phase 7: Workstreams G & H — 6-Level Evidence Taxonomy, Morning Report & Event History** <!-- id: p25-7 -->
  - Upgrade `ResultCollector` and `MorningReportGenerator` to the 6-stage taxonomy (`RESULT_RECEIVED`, `STRUCTURALLY_VALIDATED`, `ARTIFACT_INTEGRITY_VERIFIED`, `GIT_OBJECTS_STRUCTURALLY_VALIDATED`, `EXECUTION_VERIFIED`, `ENGINEERING_ACCEPTED`).
  - Fix misleading Base64 JSON chunk wording; expose cancellation outcome, worker health, recovery actions, and summarized operational event history.
- [x] **Phase 8: Comprehensive Test Suite, Fault Matrix & Obsolete Test Alignment** <!-- id: p25-8 -->
  - Create `tests/test_stage0_6_25_execution_reliability.py` testing Workstreams A–H + all 17 checkpoints (including real subprocess `Popen.kill()` crash/restart tests).
  - Document and align any Stage 0.6.24 tests made obsolete by Stage 0.6.25 truthful cancellation / 6-stage taxonomy requirements.
  - Run full regression battery (Stages 0.6.18–0.6.25) with exact metrics.
- [x] **Phase 9: Live Demonstration & Master Report Deliverables** <!-- id: p25-9 -->
  - Build and run `scratch/demonstrate_stage_0_6_25_execution_reliability.py` (22 assertions).
  - Write `scratch/stage_0_6_25_engineering_master_report.md` (Sections A–O) + matching brain artifact.
  - Update `findings.md`, `progress.md`, `task_plan.md`, re-verify invariants, and emit final response + `Skills Execution & Provenance Ledger`.

---

# AEO Stage 0.6.25.1 — Recovery Integrity & Crash-Consistency Closure Plan

**Stage Goal:** Resolve specific reliability defects found in Stage 0.6.25 review and empirically prove recovery consistency across real OS Control Plane crashes (`Popen.kill()`), lost acknowledgements, interrupted transfers, ledger compaction/tombstones, watchdog scenarios, and concurrent atomic quota reservations within Scope A (Windows Control Plane).

- [x] **Phase 0: Baseline Inspection & Host/Git Safety Gate** <!-- id: p251-0 -->
  - Inspect Stage 0.6.25 recovery, dispatch, result commit, worker ledger, watchdog, and staging quota implementations.
  - Run Stage 0.6.22–0.6.25 baseline tests and capture exact pre-change defect telemetry.
- [x] **Phase 1: Workstream A (P0) — Recovery Semantics Closure** <!-- id: p251-1 -->
  - Reconcile `TaskLifecycleStore.recover_interrupted_tasks()` so ALL post-transmission/execution/staging/result states (`TRANSMISSION_ATTEMPTED`, `TRANSMITTED`, `DISPATCHED`, `WORKER_ACCEPTED`, `ACKNOWLEDGED`, `PROGRESS_REPORTED`, `RESULT_RECEIVED`) recover strictly to `OUTCOME_UNKNOWN` (never blind `QUEUED`), preserving `INTENT_PERSISTED -> QUEUED` abort and pre-attempt Stage 0.6.22 unit-test compatibility.
  - Fix `AEOControlPlane.process_result_payload()`, `reconcile_with_worker()`, `reconcile_local_results()`, and `dispatch_task_to_worker_process()` disconnect staging cleanup (`_cleanup_aborted_attempt_staging`) so interrupted `BEFORE_FINAL_RESULT_COMMIT` results (`DUPLICATE_IDEMPOTENT` against un-finalized `RECEIVED` result rows or local already-persisted results) and mid-transfer IPC disconnects recover idempotently without `VALIDATION_FAILED`, `CaseCollisionError`, or duplicate execution.
  - Reconcile IPC disconnect during `RUNNING` vs known-dead child process vs live worker, and unconfirmed cancel -> `CANCEL_OUTCOME_UNKNOWN`.
- [x] **Phase 2: Workstream B (P0) — Real Control Plane OS Process Termination Harness & 13-Boundary Matrix** <!-- id: p251-2 -->
  - Implemented `src/orchestration/cp_runner.py` (`dispatch-pause`, `recover-reconcile`) with atomic `--signal-file` + `--port-file` handoff so parent kills the real CP1 OS process via `Popen.kill()` (`TerminateProcess` on Windows, distinct from hardware power-loss durability).
  - Verified all 13 `BOUNDARY_NAMES` against live surviving `--reconnect` worker OS subprocesses (`execution_count == 1`, 4 distinct OS PIDs `pytest`/`driver` != `cp1_pid` != `cp2_pid` != `worker_pid`, quarantine `git fsck --full --strict` rc=0 where `COMPLETED`).
- [x] **Phase 3: Workstream C (P1) — Worker Execution Ledger Compaction & Tombstones** <!-- id: p251-3 -->
  - Replaced destructive FIFO deletion in `WorkerExecutionLedger` with durable compaction + `worker_dispatch_tombstones` + `worker_task_watermarks` + `reconciled` flags (`RESULT_ACK`).
  - Protected nonterminal & unreconciled entries; preserved tombstone metadata (`dispatch_id`, `task_id`, `attempt_id`, `dispatch_digest`, `terminal_status`, `result_digest`, `completed_at`, `reconciled`, `compacted_at`, etc.) across finite horizon (`max_entries`, `max_tombstones`, `tombstone_ttl_seconds`); fails closed beyond horizon (`COMPACTION_HORIZON_EXCEEDED`, `RECONCILE_HORIZON_EXCEEDED_FAIL_CLOSED`).
- [x] **Phase 4: Workstream D (P1) — Heartbeat Watchdog Operational Verification Matrix** <!-- id: p251-4 -->
  - Audited multi-worker & CP-restart reconnect behavior in `HeartbeatWatchdog` / `AEOControlPlane`; enforced `DISCONNECTED` non-inference of process death (`process death NOT inferred`) and two-beat reconnect (`RECONNECTED -> HEALTHY`).
  - Passed all 10 watchdog operational scenarios (`TestWorkstreamD_WatchdogOperationalMatrix`), multi-worker isolation, and zero leaked threads.
- [x] **Phase 5: Workstream E (P1) — Atomic Artifact Quota Reservations & Concurrency Verification** <!-- id: p251-5 -->
  - Backed `SecureStagingManager` quota accounting with `threading.RLock` + SQLite transactional `artifact_quota_reservations` (`BEGIN IMMEDIATE`), atomic check-and-reserve across all 8 `ArtifactResourceLimits`, restart state reconstruction (`cleanup_partial_files` + `_release_by_target_path`), and idempotent release on commit/validation failure/disconnect/expiry.
  - Passed all 9 barrier-synchronized deterministic concurrency & release scenarios (`TestWorkstreamE_AtomicStagingQuotasConcurrency`).
- [x] **Phase 6: Workstream F — Reporting Discrepancies & Evidence Reconciliation** <!-- id: p251-6 -->
  - Updated `MorningReportGenerator` disclosures (OS `Popen.kill()` vs hardware power-loss durability, heartbeat silence != process death, finite worker ledger retention & `RECONCILE_HORIZON_EXCEEDED_FAIL_CLOSED`, atomic SQLite staging quotas, `PROMOTION_NOT_AVAILABLE`).
- [x] **Phase 7: Full Stage 0.6.25.1 Test Suite, Live Demonstration & Master Report** <!-- id: p251-7 -->
  - Verified `tests/test_stage0_6_25_1_recovery_closure.py` (`44/44` passed) and unified 8-suite Stage 0.6.18–0.6.25.1 regression (`190/190` passed in `319.43s`), plus separate preflight check (`tests/test_stage0_6_18_provisioning_preflight.py`: `19 passed, 1 failed` on pre-existing `seclogon` `Running` host check).
  - Executed `scratch/demonstrate_stage_0_6_25_1_recovery_closure.py` (`20/20` scenarios passed in `142.80s`).
  - Written `scratch/stage_0_6_25_1_engineering_master_report.md` and brain artifact, updated `findings.md` & `progress.md`, and audited clean host/Git invariants.


---

# AEO Stage 0.6.26 — Operational Integrity & Security Readiness Plan

**Stage Goal:** Advance AEO within Scope A (Windows Control Plane + local multi-process IPC worker) from a reliable recovery prototype into a hardened, authenticated, durable, provenance-verifiable, observable, and fuzz-resilient operational system without expanding Scope B or breaking Stage 0.6.18–0.6.25.1 regression behavior.

- [x] **Phase 1: Baseline Preservation & Source Inspection** <!-- id: p26-1 -->
  - Capture & verify baseline manifest (`scratch/stage_0_6_26_baseline_manifest.json`): `HEAD` `678dd226739257849bf62f8b14cd5cdb4946cdc9`, `38` historical tracked `M` modifications, untracked list, relevant `src/` hashes, SQLite PRAGMAs/schemas across `TaskLifecycleStore`, `WorkerExecutionLedger`, `SecureStagingManager`, and `DatabaseManager`, host invariants (`is_admin=False`, `aeo-worker` absent, `seclogon` untouched).
  - Inspect all IPC, SQLite, lifecycle, staging, verification, morning report, and migration source paths.
- [x] **Phase 2: Workstream A (P0) — IPC Session Identity, Challenge-Response Auth & Centralized Authorization** <!-- id: p26-2 -->
  - Design & implement per-launch authenticated IPC session (`src/bridge/session_auth.py` + `messages.py`, `transport.py`/`control_plane.py`, `ipc_client.py`, `worker_process.py`, `cp_runner.py`).
  - Cryptographically random capability + secure parent-to-worker bootstrap + challenge-response (`HELLO` nonce <-> `HELLO_CHALLENGE`/`HELLO_PROOF` or integrated `HELLO_ACK` mutual/challenge auth) + session-bound HMAC message tag + monotonic sequence/replay protection + expiry/invalidation + reconnect authorization + centralized 6-role authorization matrix.
  - Document the 7 security distinctions honestly (reachability vs capability vs integrity vs authorization vs worker process identity vs OS identity isolation vs execution isolation).
  - Implement and pass all 16 required Workstream A synthetic & subprocess tests.
- [x] **Phase 3: Workstream B (P0) — SQLite Persistence Durability & Recovery Validation** <!-- id: p26-3 -->
  - Audit all SQLite creation/connection sites (`TaskLifecycleStore`, `WorkerExecutionLedger`, `SecureStagingManager`, `DatabaseManager`), document exact 8-domain durability profiles & journal/sync/timeout/FK tradeoffs.
  - Add startup integrity checks (`PRAGMA quick_check`/`integrity_check`), schema/migration validation, fail-closed corrupt DB/schema mismatch rejection, optional WAL/checkpoint helpers, and deterministic fault-injection checkpoints across all 11 DB boundaries.
  - Execute deterministic transaction + OS subprocess crash-consistency tests and publish the 8-row recovery matrix (explicitly distinguishing process kill from hardware power loss).
- [x] **Phase 4: Workstream C (P0) — Provenance Integrity & Hash-Linked Evidence Chain** <!-- id: p26-4 -->
  - Implement `OBJECTIVE -> PLAN -> TASK -> ATTEMPT -> DISPATCH -> WORKER_SESSION -> RESULT -> ARTIFACT -> VERIFICATION -> HUMAN_ACCEPTANCE` evidence records and hash-linked `provenance_events` sequence (`src/verification/provenance.py` + `TaskLifecycleStore`).
  - Enforce canonical JSON, deterministic serialized append ordering, chain verification (fail closed on modification/removal/reordering/missing predecessor/digest mismatch/session mismatch/downgrade/unauthorized acceptance), explicit historical record migration, and preserved 6-stage `VerificationStage` hierarchy.
  - Document trust model limits honestly (integrity detection vs cryptographic authenticity vs tamper-evidence vs independent trusted storage vs hardware attestation).
  - Implement and pass all 14 required Workstream C tests.
- [x] **Phase 5: Workstream D (P1) — Operational Observability & Performance Benchmarks** <!-- id: p26-5 -->
  - Instrument Control Plane, Worker, Artifact pipeline, and Reliability metrics (`src/observability/metrics.py`) with strict monotonic clocks, bounded cardinality (no raw task IDs), full metric catalog definitions, and DB/report integration.
  - Extend `MorningReportGenerator` with all required sections and explicit `[MEASURED]` vs `[ESTIMATE]` vs `[MISSING_DATA]` provenance tags.
  - Build and run `scratch/benchmark_stage_0_6_26.py` measuring small/medium/sustained workloads across all 10 operations (p50/p95/p99, throughput, peak RSS, CPU, failures) before deriving justified budgets.
- [x] **Phase 6: Workstream E (P1) — Protocol Security Testing & Deterministic Fuzzing** <!-- id: p26-6 -->
  - Harden `src/bridge/protocol.py` & `src/bridge/messages.py` (nesting depth, integer/float bounds, strict field types, secret-free error logging, zero state mutation on rejection).
  - Build & run deterministic seed-based fuzzer `scratch/fuzz_stage_0_6_26_protocol.py` covering all 25 malformed/oversized/replayed/injection/conflict classes independently across decoder, handlers, and live IPC boundaries.
- [x] **Phase 7: Workstream F — Integrated E2E Demo, Full Regression & Consolidated Master Report** <!-- id: p26-7 -->
  - Implement and pass `tests/test_stage0_6_26_operational_integrity.py` and `scratch/demonstrate_stage_0_6_26_operational_integrity.py` (all 22 steps + required identities).
  - After final source edit, execute full 9-suite regression (Stage `0.6.18`–`0.6.26`) + separate `test_stage0_6_18_provisioning_preflight.py` + baseline/Git/host/process hygiene verification.
  - Update `task_plan.md`, `findings.md`, `progress.md`, publish one consolidated `scratch/stage_0_6_26_engineering_master_report.md` (Sections A–N) + matching brain artifact + `/gstack` Skills Execution & Provenance Ledger.

---

# AEO Stage 0.6.26.1 — Security & Evidence Validation Closure Plan

**Stage Goal:** Independently validate the security, persistence, provenance, protocol robustness, and operational measurement claims introduced in Stage 0.6.26 through empirical attack, process crash, tamper injection, expanded fuzzing, and benchmark disambiguation under the doctrine: `ATTACK -> OBSERVE -> REPRODUCE -> FIX -> VERIFY -> DEMONSTRATE`.

- [x] **Phase 1: Baseline & Host Safety Preservation** <!-- id: p261-1 -->
  - Verify Git HEAD `678dd226739257849bf62f8b14cd5cdb4946cdc9`, 40 tracked modifications preserved byte-for-byte, unprivileged user `HPV\tamil`, `aeo-worker` account absent, Scope B disabled.
  - Create `scratch/stage_0_6_26_1_baseline_manifest.json` recording SHA-256 hashes of tracked files and key implementation files.
- [x] **Phase 2: Workstream A (P0) — Session Authentication Adversarial Validation** <!-- id: p261-2 -->
  - Inspect `src/bridge/session_auth.py`, `src/bridge/messages.py`, `src/bridge/protocol.py`, `src/runtime/ipc_client.py`, `src/runtime/worker_process.py`, `src/orchestration/control_plane.py`.
  - Cryptographic review: RNG entropy, token length, HMAC-SHA256, constant-time compare (`hmac.compare_digest`), replay resistance, sequence monotonicity, session/dispatch binding.
  - Implement 25 attack scenarios in `tests/test_stage0_6_26_1_session_security.py` (missing/empty/invalid/expired/revoked capability, replayed handshake/message, cross-worker/cross-dispatch session reuse, stale reconnect, invalid parent lineage, wrong worker ID, payload/seq tampering, out-of-order, unauthorized result/cancel/state query, secret non-leakage in exceptions/logs/DB/reports/fuzzer).
  - Document security matrix and ensure any unauthorized action fails closed. All 26 tests passed in 4.05s.
- [x] **Phase 3: Workstream B (P0) — SQLite Durability & Crash-Recovery Validation** <!-- id: p261-3 -->
  - Audit live PRAGMAs across all 8 durability domains (`journal_mode=WAL`, `synchronous=FULL`, `busy_timeout`, `wal_autocheckpoint=100`, `foreign_keys`).
  - Exercise all 11 persistence fault checkpoints (`TRANSACTION_BEGIN` through `EVENT_RECORDING`) with actual process termination (`OS_EXIT`) and restart verification against the same DB.
  - Execute recovery matrix across all 8 domains (lifecycle, dispatch intent, transmission, worker ledger, results, quota reservations, transfer state, events).
  - Test corruption resilience on disposable DB copies (truncated WAL, header corruption, page corruption, schema mismatch).
  - Deliver `tests/test_stage0_6_26_1_persistence_validation.py`. All 18 tests passed (67.06s).
- [x] **Phase 4: Workstream C (P0) — Provenance Anchor & Lineage Adversarial Validation** <!-- id: p261-4 -->
  - Inspect `src/verification/provenance.py` and test 20 attack scenarios in `tests/test_stage0_6_26_1_provenance_validation.py` (payload/digest mutation, middle/final deletion, reorder, duplicate, insert, predecessor modification, genesis tampering, anchor substitution, wrong worker session, forged parent session, cross-worker artifact, cross-dispatch result, wrong artifact digest, verification downgrade, unauthorized human acceptance, acceptance without verification, incomplete chain, chain restart).
  - Reconnection lineage invariants: preserve same-worker reconnect with explicit parent lineage while rejecting forged/cross-worker sessions.
  - Document anchor trust model limits honestly (local anchor vs external trusted storage / hardware attestation).
  - All 22 tests passed in 6.54s.
- [x] **Phase 5: Workstream D (P1) — Benchmark Accuracy & Operational Measurement** <!-- id: p261-5 -->
  - Inspect timing ambiguities (IPC p50 0.0ms timer quantization, worker startup vs auth handshake boundary overlap).
  - Implement high-res monotonic timing (`time.perf_counter_ns()`), separate process startup, worker init, auth handshake, registration, dispatch, IPC roundtrip, result submission, staging, hashing, quarantine import, provenance verification, morning report.
  - Expand benchmark workload (5, 15, 30, 50, 100, up to 200 synthetic operations) in `scratch/benchmark_stage_0_6_26_1.py` and store results in `scratch/stage_0_6_26_1_benchmark_results.json`.
  - All 5 tiers + 200 synthetic ops passed cleanly with 0 failures, verified provenance, and disambiguated timings (crypto handshake: ~0.3 ms, IPC roundtrip: 4-6 ms, throughput: 101.1 ops/sec).
- [x] **Phase 6: Workstream E (P1) — Protocol Fuzzing Expansion & Persistent Regression Corpus** <!-- id: p261-6 -->
  - Retain original 25 classes and expand with framing mutations, CRC, truncation, state transitions, sequence wraparound, artifact reordering, deep JSON nesting, numeric overflow, non-finite floats, invalid enums/types.
  - Implement sequence-based fuzzing (handshake + invalid msg, stale result, result before acceptance, duplicate ack, etc.).
  - Establish persistent regression corpus in `scratch/fuzz_corpus/stage_0_6_26_1/`.
  - Deliver `scratch/fuzz_stage_0_6_26_1_protocol.py` (6,250 cases executed: 5,250 individual mutations across 35 classes + 1,000 sequence mutations across 10 classes, 0 failures) and `tests/test_stage0_6_26_1_protocol_validation.py` (47 passed in 2.71s).
- [x] **Phase 7: Workstream F (Mandatory) — Unified Evidence Registry** <!-- id: p261-7 -->
  - Build `scratch/stage_0_6_26_1_evidence_registry.json` tracking Claim ID, description, file, symbol, test ref, command, exit code, artifact, result, limitations, and classification (`IMPLEMENTED`, `TESTED`, `INTEGRATION_VERIFIED`, `ENVIRONMENT_VERIFIED`, `UNVERIFIED`, `DEFERRED`) across all 15 Stage 0.6.26 claims.
  - Successfully created: 15 claims tracked, 12 INTEGRATION_VERIFIED, 3 ENVIRONMENT_VERIFIED, 0 UNVERIFIED, 0 DEFERRED.
- [x] **Phase 8: Integrated End-to-End Demonstration** <!-- id: p261-8 -->
  - Created and executed `scratch/demonstrate_stage_0_6_26_1_validation_closure.py` covering all 26 verification steps with live process IDs, timestamps, and exit code 0.
- [x] **Phase 9: Full Post-Final-Edit Regression & Host Audit** <!-- id: p261-9 -->
  - Executed full regression across all 10 suites: 349 tests passed with 100% success rate in 431.15s. Preflight passed 19/20 with 1 expected failure on host `seclogon` service status (untouched, running in manual start mode).
  - Verified host invariants (`hpv\tamil`, SAM `aeo-worker` absent, zero elevation, Git HEAD `678dd226...` preserved, 0 orphaned processes, clean directory hygiene).
- [x] **Phase 10: Consolidated Engineering Master Report & Brain Artifact** <!-- id: p261-10 -->
  - Published `scratch/stage_0_6_26_1_engineering_master_report.md` (Sections A through N) + identical brain artifact + final response with `/gstack` Skills Execution & Provenance Ledger.

---

# AEO Stage 0.6.26.2 — Verification Integrity & Evidence Reconciliation Closure Plan

**Stage Goal:** Resolve the outstanding verification inconsistencies identified in Stage 0.6.26.1 by establishing a consistent, independently inspectable evidence trail for the existing Scope A implementation under the engineering doctrine: `PRESERVE -> REPRODUCE -> RECONCILE -> CORRECT -> VERIFY -> CERTIFY`.

- [x] **Phase 1: Baseline Preservation & Reconnaissance Manifest** <!-- id: p262-1 -->
  - Inspected Git HEAD (`678dd226739257849bf62f8b14cd5cdb4946cdc9`), 40 tracked modifications, untracked files, SHA-256 of all historical files, test inventory, database schemas, and host invariants (`hpv\tamil`, SAM absent, `seclogon` running/manual untouched, Scope B inactive).
  - Generated `scratch/stage_0_6_26_2_baseline_manifest.json`.
- [x] **Phase 2: Workstream A (P0) — Restore Original Worker Ledger Crash Checkpoint** <!-- id: p262-2 -->
  - Reconciled the 12 persistence checkpoints: restored original `WORKER_LEDGER_UPDATE` and retained `SESSION_STATE_SAVE`.
  - Identified durable transaction boundary in `WorkerExecutionLedger` (`src/runtime/worker_process.py`).
  - Wired deterministic fault injection hook for `WORKER_LEDGER_UPDATE` before commit and after commit.
  - Implemented and passed `tests/test_stage0_6_26_2_worker_ledger_crash.py` with real OS subprocess crashes (`os._exit(88)`), rollback verification, and duplicate dispatch prevention (6/6 passed in 21.36s).
- [x] **Phase 3: Workstream B (P1) — Windows Clock & Measurement Accuracy** <!-- id: p262-3 -->
  - Inspected actual Python runtime clock info (`monotonic` uses `GetTickCount64` with 15.625 ms resolution; `perf_counter` uses `QueryPerformanceCounter` with 100 ns resolution).
  - Authored and ran `scratch/validate_stage_0_6_26_2_windows_clocks.py` collecting 100,000 samples across all 5 scenarios (demonstrated 99.7%-100% zero-delta under `monotonic` vs 0% zero-delta and 0.1-37.9 µs median under `perf_counter`).
  - Generated `scratch/stage_0_6_26_2_clock_results.json` and passed `tests/test_stage0_6_26_2_clock_measurement.py` (5/5 passed in 0.31s).
  - Formulated correct technical explanation of timer behavior preserving coarse monotonic timeouts while using high-resolution perf_counter for sub-millisecond metrics.
- [x] **Phase 4: Workstream C (P1) — Cryptographic Handshake & IPC Timing Reconciliation** <!-- id: p262-4 -->
  - Reconciled 0.305 ms crypto computation vs 4.059-5.938 ms IPC roundtrip: disambiguated into Metric A (`ipc_crypto_handshake_compute_ms`, pure HMAC), Metric B (`ipc_auth_protocol_roundtrip_ms`, loopback socket exchange), and Metric C (`worker_process_startup_ms`, full OS subprocess lifecycle).
  - Updated `src/observability/metrics.py` with explicit definitions and transparent backwards-compatible aliases (`ipc_crypto_handshake_ms`, `ipc_handshake_roundtrip_ms`, `worker_startup_latency_ms`).
  - Delivered `tests/test_stage0_6_26_2_handshake_metrics.py` (4/4 passed in 0.32s) and generated `scratch/stage_0_6_26_2_handshake_benchmark.json` confirming the strict ordering invariant: 0.114 ms < 2.066 ms < 3694.977 ms.
- [x] **Phase 5: Workstream D (P1) — Provenance Anchor Trust Boundary Validation** <!-- id: p262-5 -->
  - Inspected `src/verification/provenance.py` storage and tip anchor mechanism; introduced explicit `ProvenanceAnchor` class with atomic file persistence.
  - Authored and passed `tests/test_stage0_6_26_2_provenance_anchor.py` covering all 12 controlled attack scenarios on disposable SQLite DBs (12/12 passed in 3.70s).
  - Formally classified anchor trust boundary as `LOCAL_HASH_CHAIN` / `LOCAL_ANCHOR` and authored comprehensive assessment `scratch/stage_0_6_26_2_provenance_trust_assessment.md`.
- [x] **Phase 6: Workstream E (Mandatory) — Raw Verification Evidence & Claim Registry Reconciliation** <!-- id: p262-6 -->
  - Reconciled all historical conflicting numbers (durability duration 50.71s vs 67.06s; worker spawn 17.40ms vs 3,694.98ms; throughput 67.5 vs 101.1 ops/s; 40-file baseline).
  - Created dedicated raw evidence directory `scratch/evidence/stage_0_6_26_2/` with raw logs and JUnit XML reports for all 4 test suites.
  - Authored machine-readable registry `scratch/stage_0_6_26_2_evidence_registry.json` tracking 15 claims (12 INTEGRATION_VERIFIED, 3 ENVIRONMENT_VERIFIED, 0 UNVERIFIED, 0 DEFERRED).
- [x] **Phase 7: Workstream F (Mandatory) — Final Integrated Verification & Demonstration** <!-- id: p262-7 -->
  - Implemented and executed `scratch/demonstrate_stage_0_6_26_2_closure.py` covering all 30 steps with live process IDs and timestamps (30/30 passed with exit code 0).
- [x] **Phase 8: Full Post-Final-Edit Regression & Host Audit** <!-- id: p262-8 -->
  - Executed full 17-suite regression battery (`tests/test_stage0_6_18_vm_harness_specification.py` through `tests/test_stage0_6_26_2_provenance_anchor.py`): **`376 passed in 508.48s` (0 failures, 0 warnings)**.
  - Executed preflight host audit (`tests/test_stage0_6_18_provisioning_preflight.py`): **`19 passed, 1 failed`** (expected host invariant on untouched `seclogon` service state preserved).
  - Confirmed host safety invariants: `HPV\tamil` (`is_admin: False`), SAM worker accounts strictly absent, zero UAC elevation, Git HEAD `678dd226...` intact, 40 tracked modifications preserved byte-for-byte, zero temporary directories/files leaked.
- [x] **Phase 9: Consolidated Engineering Master Report & Brain Artifact** <!-- id: p262-9 -->
  - Authored primary report `scratch/stage_0_6_26_2_engineering_master_report.md` (Sections 1 through 13).
  - Published identical brain artifact: `C:\Users\tamil\.gemini\antigravity\brain\b8b92b92-7ab9-4f23-bdbf-9c4f04b49df2\stage_0_6_26_2_engineering_master_report.md`.
  - Certified final disposition: **`VERIFICATION_INTEGRITY_CERTIFIED` / `EVIDENCE_RECONCILED` / `SCOPE_A_SECURITY_CLOSED`**.

---

# AEO Stage 0.6.26.3 — Evidence Integrity & Final Claim Certification Plan

**Stage Goal:** Resolve remaining inconsistencies from Stage 0.6.26.2 review, establish an inspectable evidence package, and produce a technically defensible final certification report under governing doctrine: `PRESERVE -> INSPECT -> REPRODUCE -> CORRECT -> VERIFY -> RECONCILE -> CERTIFY`.

- [x] **Phase 1: Baseline Preservation & Reconnaissance Manifest** <!-- id: p263-1 -->
  - Inspected Git HEAD (`678dd226739257849bf62f8b14cd5cdb4946cdc9`), 40 tracked baseline modifications, and Stage 0.6.26.2 artifacts.
  - Read `stage_0_6_26_2_engineering_master_report.md`, `evidence_registry.json`, `clock_results.json`, `handshake_benchmark.json`, `provenance_trust_assessment.md`.
  - Inspected implementation in `fault_injection.py`, `worker_process.py`, `metrics.py`, `provenance.py`, `morning_report.py`.
  - Generated `scratch/stage_0_6_26_3_baseline_manifest.json`.
- [x] **Phase 2: Workstream A (P0) — Windows Clock Measurement Integrity** <!-- id: p263-2 -->
  - Inspected `scratch/validate_stage_0_6_26_2_windows_clocks.py` and `scratch/stage_0_6_26_2_clock_results.json` to identify how 100% zero-delta ratio and 16.000 ms median coexisted.
  - Implemented correct statistical reporting distinguishing: total samples, zero-delta count, zero-delta ratio, positive-delta count, positive-only median, all-sample median (including zero-deltas), p50, p90, p95, p99, min, max, mean, stddev, units, methodology.
  - Benchmarked `time.monotonic_ns()` and `time.perf_counter_ns()` with >=100,000 samples per clock across idle, CPU-load, crypto, and IPC loopback workloads.
  - Recorded `time.get_clock_info` for both clocks.
  - Authored and verified `tests/test_stage0_6_26_3_clock_statistics.py` (7/7 passed in 0.33s).
  - Saved `scratch/validate_stage_0_6_26_3_windows_clocks.py` and `scratch/stage_0_6_26_3_clock_results.json`.
- [x] **Phase 3: Workstream B (P0) — Provenance Anchor Adversarial Closure (12-Scenario Matrix)** <!-- id: p263-3 -->
  - Inspected `src/verification/provenance.py` and `tests/test_stage0_6_26_2_provenance_anchor.py`.
  - Executed full 12-scenario attack matrix (P01 through P12) including P10 (rewrite chain + matching anchor), P11 (rollback DB + anchor together), and P12 (substitute DB + anchor pair).
  - Explicitly documented that P10/P11 legitimately succeed under a local trust model when the attacker has equivalent write access to both DB and anchor (no artificial 12/12 security claim).
  - Classified as `LOCAL_HASH_CHAIN` / `LOCAL_ANCHOR` with precise boundary statement: tamper-evident against modifications that do not also replace the trusted local anchor, but no independent non-repudiation against same-user attackers.
  - Authored and verified `tests/test_stage0_6_26_3_provenance_attack_matrix.py` (13/13 passed in 4.37s).
  - Saved `scratch/stage_0_6_26_3_provenance_attack_results.json` and `scratch/stage_0_6_26_3_provenance_trust_assessment.md`.
- [x] **Phase 4: Workstream C (P1) — Metric Semantics and Evidence Registry Audit** <!-- id: p263-4 -->
  - Corrected metric ordering claims: removed any implication that `A < B < C` is a universal correctness invariant; documented it as an observed benchmark ordering under Scope A Windows configuration.
  - Documented exact boundaries for Metric A (HMAC compute), Metric B (IPC socket roundtrip), Metric C1 (`subprocess.Popen` return), and Metric C2 (full worker boot/registration).
  - Reclassified all claims in `scratch/stage_0_6_26_3_evidence_registry.json` using only allowed statuses (12 INTEGRATION_VERIFIED, 3 ENVIRONMENT_VERIFIED, 0 UNVERIFIED, 0 DEFERRED).
  - Authored and verified `tests/test_stage0_6_26_3_metric_semantics.py` (4/4 passed) and `tests/test_stage0_6_26_3_evidence_registry.py` (5/5 passed; total 9/9 passed in 0.56s).
- [x] **Phase 5: Workstream D (P1) — Raw Evidence Capture & Bundle** <!-- id: p263-5 -->
  - Created directory `scratch/evidence/stage_0_6_26_3/`.
  - Executed and captured all 4 test suites with logs and JUnit XML reports (29/29 passed).
  - Staged raw benchmark JSONs, attack results, evidence registry, baseline manifest, and evidence manifest.
- [x] **Phase 6: Workstream D (P1) — Complete Multi-Suite Regression Battery** <!-- id: p263-6 -->
  - Executed full 21-suite Stage 0.6 regression battery: **`405 passed in 583.26s (0:09:43)` with exit code 0** (0 failures, 0 errors, 0 skipped). Full JUnit XML saved to `scratch/evidence/stage_0_6_26_3/full_regression_battery_junit.xml`.
  - Executed preflight audit (`tests/test_stage0_6_18_provisioning_preflight.py`): 19 passed, 1 expected failure on untouched `seclogon` service state preserved.
- [x] **Phase 7: Workstream D (P1) — Integrated Demonstration** <!-- id: p263-7 -->
  - Authored and executed `scratch/demonstrate_stage_0_6_26_3_certification.py` verifying all 14 certification checks in sequence: **`14/14 passed with exit code 0`**.
  - Demonstration log saved to `scratch/evidence/stage_0_6_26_3/demonstration.log`.
- [x] **Phase 8: Consolidated Engineering Master Report & Brain Artifact** <!-- id: p263-8 -->
  - Authored `scratch/stage_0_6_26_3_engineering_master_report.md` covering all 14 required sections.
  - Published identical brain artifact: `C:\Users\tamil\.gemini\antigravity\brain\b8b92b92-7ab9-4f23-bdbf-9c4f04b49df2\stage_0_6_26_3_engineering_master_report.md`.
- [x] **Phase 9: Final Consistency Audit & Disposition Certification** <!-- id: p263-9 -->
  - Certified final disposition under Section 9 rules: **`IMPLEMENTED_WITH_DOCUMENTED_LIMITATIONS`**.
  - Updated `findings.md` (Section 24) and `progress.md` (Stage 0.6.26.3 completion entry).
  - Delivered final completion summary with `/gstack` Skills Execution & Provenance Ledger.





---

# AEO v1.0 Productionization Plan — Real Engineering Execution

**Goal:** Transform AEO from a research/audit prototype into a fully functioning, installable CLI tool capable of taking a prompt, planning, executing code edits via multiple LLM backends (Antigravity SDK, Gemini API, Dahl Inference / custom OpenAI-compatible models, Ollama), running automated verification tests, and committing verified progress to Git.

- [x] **Sprint 1: Packaging, Ergonomics & Protobuf Bypass** <!-- id: aeo-s1 -->
  - Create standard `pyproject.toml` with `aeo` console script pointing to `src.cli.main:cli`.
  - Inject `TEMPORARILY_DISABLE_PROTOBUF_VERSION_CHECK="true"` into `src/__init__.py`.
  - Create `.env.example` documenting all configuration keys (`AEO_DB_PATH`, `GEMINI_API_KEYS`, `DAHL_API_KEYS`, `DAHL_API_BASE`, custom models).
  - Verify `pip install -e .` and `aeo --help` (Exit code 0).
- [x] **Sprint 2: Multi-Provider LLM Fallback & Custom Models Engine** <!-- id: aeo-s2 -->
  - Enhance `src/runtime/custom_models.py` with thread-safe `ModelEndpointConfig` (multi-key pool, round-robin rotation with `RLock`) and `CustomModelRegistry`.
  - Enhance `src/runtime/provider_adapter.py` with multi-key, multi-endpoint support:
    - `GeminiProviderAdapter`: direct Gemini API client supporting multiple API keys and custom model names.
    - `DahlInferenceProviderAdapter`: generic OpenAI-compatible inference client supporting Dahl Inference with custom base URL, API keys, and model names.
    - `CustomModelProviderAdapter`: dynamic adapter dispatching to any model registered in `CustomModelRegistry`.
    - `FallbackProviderAdapter`: composite provider trying configured fallback tiers sequentially upon failure.
  - Implement `ResilientAgentRuntime` in `src/runtime/resilient_runtime.py` wiring runtime failover across tiers.
  - Author and pass tests in `tests/test_multi_provider_fallback.py` (9/9 passed).
- [x] **Sprint 3: End-to-End Pilot Execution & Verification** <!-- id: aeo-s3 -->
  - Author `tests/test_end_to_end_pilot_real_repo.py` executing the complete cycle on a real Git repository (2/2 passed in 31s).
  - Build `scratch/run_live_pilot_demo.py` for instant interactive validation (8/8 stages passed).
  - Verify complete task completion, test assertion, and Git commit creation.
- [x] **Sprint 4: Operator Reporting & Release Polish** <!-- id: aeo-s4 -->
  - Add `aeo report` command to `src/cli/main.py` with `--morning` and `--output` options.
  - Author `HOW_TO_USE_AEO.md` comprehensive operator manual.
  - Clean up stale test databases in root directory.
  - Execute full regression verification across fallback and pilot suites (11/11 passed in 32s).

---

# AEO v2.0 Enterprise Scaling Plan — Distributed, Multi-Agent & Cloud Ready

**Goal:** Expand AEO from single-node local execution into an enterprise-scale distributed orchestrator with multi-node remote execution, remote PostgreSQL persistence, multi-agent specialized team choreography, dynamic multi-factor model routing, and sandboxed documentation testing.

- [x] **Sprint 1: PostgreSQL Remote Database Adapter & Storage Abstraction** <!-- id: aeo2-s1 -->
  - Abstract `BaseDatabaseBackend` in `src/persistence/backend.py` with `get_connection`, `transaction`, and `claim_next_task`.
  - Implement `SQLiteBackend` maintaining 100% backward compatibility for local/in-memory runs.
  - Implement `PostgreSQLBackend` in `src/persistence/postgres_backend.py` with `psycopg2.pool.ThreadedConnectionPool`, query parameter translation (`?` to `%s`), `RealDictCursor`, and atomic `SELECT ... FOR UPDATE SKIP LOCKED` task leasing.
  - Create complete PostgreSQL DDL migrations in `src/persistence/postgres_migrations.py`.
  - Create universal backend factory `create_database_backend` in `src/persistence/factory.py` with `AEO_DATABASE_URL` routing.
  - Wire `PersistenceRepository.claim_next_task` and update `src/cli/factory.py`.
  - Author and pass tests in `tests/test_postgresql_adapter.py` (10/10 passed in 2.16s).
- [ ] **Sprint 2: Dynamic Model Router & Complexity Predictor** <!-- id: aeo2-s2 -->
  - Implement multi-objective scoring function $S(m) = w_q Q - w_c C - w_l L + H$.
  - Implement AST and prompt-based task complexity analyzer.
  - Implement adaptive circuit breakers and moving average latency tracking.
- [ ] **Sprint 3: Multi-Agent System & Team Choreography** <!-- id: aeo2-s3 -->
  - Implement specialized agent roles (Architect, Coder, Critic, Verifier, Documenter).
  - Implement structured artifact handoff protocol with turn budgets.
- [ ] **Sprint 4: Advanced Documentation Testing Engine** <!-- id: aeo2-s4 -->
  - Implement sandboxed DocTest execution runner.
  - Implement AST symbol drift analyzer between markdown and codebase.
- [ ] **Sprint 5: Multi-Node Distributed Worker Network** <!-- id: aeo2-s5 -->
  - Upgrade binary wire framing to mTLS encrypted transport.
  - Implement remote worker heartbeat daemon and lease renewal failover.
