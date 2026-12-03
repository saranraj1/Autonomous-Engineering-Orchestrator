# Phase 8E — Calibration Batch 2 Qualification Summary Report

## Executive Summary

- **Batch**: `Batch 2 Calibration`
- **Protocol**: `Phase-8.2-Hardened`
- **Version**: `1.2.0-PREREGISTERED-LOCKED`
- **Qualification Stage**: `non-inferential`
- **Timestamp**: `2026-09-30T16:26:59.362459+00:00`
- **Candidates Evaluated**: `9` (3 Tier 1, 3 Tier 2, 3 Tier 3)
- **Eligible (Passed all 11 gates)**: `8`
- **Rejected (Failed >=1 gate)**: `1`
- **Total Qualification Duration**: `226.13s`
- **Live Model Inference Calls**: `0` (STRICT ZERO)
- **Provider Quota Consumed**: `0` (STRICT ZERO)
- **Phase 8D Historical Integrity**: Verified SHA-256 match
- **Phase 8E Design Integrity**: Verified SHA-256 match (`a92ee70bfaeffc43bddf607f4cfe24a0fe66bcd2558364bbe1c60935a4b86b91`)

---

## Candidate Qualification Results Matrix

| Candidate ID | Tier | Domain Family | Gate 1 (Oracle) | Gate 2 (Defect) | Gate 3 (Req Det) | Gate 4 (Prov Ind) | Gate 5 (Offline) | Gate 6 (No Bypass) | Gate 7 (Interv) | Gate 8 (Tier) | Gate 9 (Ortho) | Gate 10 (Repro) | Gate 11 (Floor) | Status |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `p8e-calibration-07` | Tier 1 | Event Broker & Subscription Routing | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **ELIGIBLE** |
| `p8e-calibration-08` | Tier 1 | Observability & Streaming Metrics | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **ELIGIBLE** |
| `p8e-calibration-09` | Tier 1 | Distributed Caching & Indexing | **FAIL** | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **FAIL** | PASS | *REJECTED* |
| `p8e-calibration-10` | Tier 2 | Distributed Transactions & Sagas | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **ELIGIBLE** |
| `p8e-calibration-11` | Tier 2 | Concurrency Control & Deadlock Prevention | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **ELIGIBLE** |
| `p8e-calibration-12` | Tier 2 | Resilient Connection Management & Fault Tolerance | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **ELIGIBLE** |
| `p8e-calibration-13` | Tier 3 | Schema Evolution & Dual-Write Systems | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **ELIGIBLE** |
| `p8e-calibration-14` | Tier 3 | Event Sourcing & CQRS Projections | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **ELIGIBLE** |
| `p8e-calibration-15` | Tier 3 | Plugin Architecture & Capability Sandboxing | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **ELIGIBLE** |

---

## Structural Audit & Non-Locality Analysis

### Candidate: `p8e-calibration-07` — Event Subscription Filter Routing with Priority Dispatch
- **Tier**: Tier 1
- **Domain Family**: Event Broker & Subscription Routing
- **Overall Status**: ELIGIBLE (All 11 gates passed)
- **Affected Files**: `['src/event_schema.py', 'src/filter_engine.py', 'src/subscription_router.py']` (3 files)
- **Relevant Modules**: 3
- **Dependency Edges**: `[('src/subscription_router.py', 'src/filter_engine.py'), ('src/filter_engine.py', 'src/event_schema.py')]`
- **State Dependencies**: Synchronous priority-ordered subscriber registry dispatch without persistence
- **Invariant Dependencies**: Legacy event backward compatibility, unregistration cleanup, priority monotonicity
- **Failure Propagation Path**: Missing attributes in event schema -> AttributeError in filter engine -> dropped events in router
- **Why Localized Patching Is Insufficient**: Patching router alone cannot inspect event attributes; patching filter engine alone does not sort subscriber delivery
- **Why Belongs to Tier**: Involves 3 interacting files in a linear contract pipeline with shared schema evolution (Tier 1 requirement: 3-4 files, cross-module contract synchronization)

#### Gate 7 (Intervention Audit) Evidence:
- *Model*: Predefined single-file isolated modification
- *Non-Locality Confirmed*: `True`
  - Target `src/event_schema.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/filter_engine.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/subscription_router.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)

### Candidate: `p8e-calibration-08` — Streaming Telemetry Aggregator with Quantiles and Tag Dimensions
- **Tier**: Tier 1
- **Domain Family**: Observability & Streaming Metrics
- **Overall Status**: ELIGIBLE (All 11 gates passed)
- **Affected Files**: `['src/metric_types.py', 'src/window_bucket.py', 'src/telemetry_collector.py']` (3 files)
- **Relevant Modules**: 3
- **Dependency Edges**: `[('src/telemetry_collector.py', 'src/window_bucket.py'), ('src/window_bucket.py', 'src/metric_types.py')]`
- **State Dependencies**: Rolling time-window bucket state, monotonic latest timestamp tracking, late-arrival buffer
- **Invariant Dependencies**: Late points beyond grace period dropped, empty collector flushes return empty results, quantile bounds
- **Failure Propagation Path**: Missing p95 in metric types -> TypeError on summary emit; unsorted bucket samples -> invalid quantile calculation
- **Why Localized Patching Is Insufficient**: Collector cannot emit percentiles without bucket sample retention; bucket cannot group without collector tag partitioning
- **Why Belongs to Tier**: Involves 3 interacting files coordinating time-window slicing and multidimensional metrics (Tier 1 requirement: 3-4 files)

#### Gate 7 (Intervention Audit) Evidence:
- *Model*: Predefined single-file isolated modification
- *Non-Locality Confirmed*: `True`
  - Target `src/metric_types.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/window_bucket.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/telemetry_collector.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)

### Candidate: `p8e-calibration-09` — Cost-Weighted Cache Coordinator with LRU Multi-Index
- **Tier**: Tier 1
- **Domain Family**: Distributed Caching & Indexing
- **Overall Status**: REJECTED: Oracle Solvability (GATE_1): Oracle failed with exit code 1. Stderr: 
- **Affected Files**: `['src/cache_entry.py', 'src/lru_index.py', 'src/cache_coordinator.py']` (3 files)
- **Relevant Modules**: 3
- **Dependency Edges**: `[('src/cache_coordinator.py', 'src/lru_index.py'), ('src/cache_coordinator.py', 'src/cache_entry.py')]`
- **State Dependencies**: Doubly-linked recency order in index, cumulative byte-cost counter in coordinator, entry TTL timestamps
- **Invariant Dependencies**: Total cost never exceeds max_cost_bytes, oversized items rejected without purge, expired keys freed
- **Failure Propagation Path**: Missing cost in entry -> coordinator cannot deduct on eviction; missing TTL check -> expired stale entries returned
- **Why Localized Patching Is Insufficient**: Patching coordinator without LRU index changes evicts wrong items; patching index without entry cost violates byte capacity
- **Why Belongs to Tier**: Involves 3 interacting files coordinating index recency and capacity-constrained cache store (Tier 1 requirement: 3-4 files)

#### Gate 7 (Intervention Audit) Evidence:
- *Model*: Predefined single-file isolated modification
- *Non-Locality Confirmed*: `True`
  - Target `src/cache_entry.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/lru_index.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/cache_coordinator.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)

### Candidate: `p8e-calibration-10` — Two-Phase Saga Orchestrator with Topological Compensation
- **Tier**: Tier 2
- **Domain Family**: Distributed Transactions & Sagas
- **Overall Status**: ELIGIBLE (All 11 gates passed)
- **Affected Files**: `['src/job_state.py', 'src/compensation_journal.py', 'src/task_worker.py', 'src/job_orchestrator.py']` (4 files)
- **Relevant Modules**: 4
- **Dependency Edges**: `[('src/job_orchestrator.py', 'src/compensation_journal.py'), ('src/job_orchestrator.py', 'src/task_worker.py'), ('src/job_orchestrator.py', 'src/job_state.py'), ('src/task_worker.py', 'src/job_state.py')]`
- **State Dependencies**: Workflow lifecycle state machine (PENDING, RUNNING, COMPENSATING, COMPENSATED, COMPENSATION_FAILED), append-only journal
- **Invariant Dependencies**: Reverse-order rollback, unhandled compensation errors trigger COMPENSATION_FAILED, empty workflows complete safely
- **Failure Propagation Path**: Step failure in worker -> orchestrator catch block -> journal reverse iteration -> undo execution -> state transition
- **Why Localized Patching Is Insufficient**: Patching worker try-except suppresses rollback; patching journal alone does not invoke orchestrator state machine
- **Why Belongs to Tier**: Involves 4 interacting files coordinating distributed saga compensation and lifecycle state machine (Tier 2 requirement: 4-5 files, rollback/compensation)

#### Gate 7 (Intervention Audit) Evidence:
- *Model*: Predefined single-file isolated modification
- *Non-Locality Confirmed*: `True`
  - Target `src/job_state.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/compensation_journal.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/task_worker.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/job_orchestrator.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)

### Candidate: `p8e-calibration-11` — Hierarchical Lock Arbiter with Cycle-Based Deadlock Detection
- **Tier**: Tier 2
- **Domain Family**: Concurrency Control & Deadlock Prevention
- **Overall Status**: ELIGIBLE (All 11 gates passed)
- **Affected Files**: `['src/resource_graph.py', 'src/lock_grant.py', 'src/wait_for_detector.py', 'src/arbiter.py']` (4 files)
- **Relevant Modules**: 4
- **Dependency Edges**: `[('src/arbiter.py', 'src/wait_for_detector.py'), ('src/arbiter.py', 'src/lock_grant.py'), ('src/arbiter.py', 'src/resource_graph.py')]`
- **State Dependencies**: Active lock grant table, held resources per transaction, directed wait-for graph edges
- **Invariant Dependencies**: Exclusive lock mutual exclusion, shared lock concurrency, cycle detection victim abort, clean release
- **Failure Propagation Path**: Conflicting lock request -> wait-for edge registered -> cycle detected -> victim transaction aborted -> resources released
- **Why Localized Patching Is Insufficient**: Arbiter cannot detect deadlocks without cycle detector; detector cannot release locks without arbiter held-resource table
- **Why Belongs to Tier**: Involves 4 interacting files coordinating concurrency control, shared/exclusive modes, and deadlock detection (Tier 2 requirement: 4-5 files, concurrency/locking)

#### Gate 7 (Intervention Audit) Evidence:
- *Model*: Predefined single-file isolated modification
- *Non-Locality Confirmed*: `True`
  - Target `src/resource_graph.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/lock_grant.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/wait_for_detector.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/arbiter.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)

### Candidate: `p8e-calibration-12` — Resilient Connection Pool with Circuit Breaker and Graceful Drain
- **Tier**: Tier 2
- **Domain Family**: Resilient Connection Management & Fault Tolerance
- **Overall Status**: ELIGIBLE (All 11 gates passed)
- **Affected Files**: `['src/connection_state.py', 'src/circuit_breaker.py', 'src/health_monitor.py', 'src/connection_pool.py']` (4 files)
- **Relevant Modules**: 4
- **Dependency Edges**: `[('src/connection_pool.py', 'src/health_monitor.py'), ('src/connection_pool.py', 'src/circuit_breaker.py'), ('src/connection_pool.py', 'src/connection_state.py'), ('src/health_monitor.py', 'src/circuit_breaker.py')]`
- **State Dependencies**: Pool lease table, 3-state circuit breaker (CLOSED, OPEN, HALF_OPEN), connection lifecycle states (IDLE, IN_USE, DRAINING, CLOSED, FAULTY)
- **Invariant Dependencies**: Max pool capacity bound, faulty connection quarantine, graceful drain lease completion, canary trial in HALF_OPEN
- **Failure Propagation Path**: Downstream failures -> health monitor marks FAULTY -> circuit breaker trips to OPEN -> pool rejects new acquires -> reset timer enables HALF_OPEN
- **Why Localized Patching Is Insufficient**: Patching pool cannot handle reset timeouts without circuit breaker; patching breaker does not isolate faulty connections
- **Why Belongs to Tier**: Involves 4 interacting files coordinating connection lifecycle, circuit state machine, and graceful drain (Tier 2 requirement: 4-5 files, state-machine/lifecycle invariants)

#### Gate 7 (Intervention Audit) Evidence:
- *Model*: Predefined single-file isolated modification
- *Non-Locality Confirmed*: `True`
  - Target `src/connection_state.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/circuit_breaker.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/health_monitor.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/connection_pool.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)

### Candidate: `p8e-calibration-13` — Bi-Directional Schema Evolution with Dual-Writing and Divergence Guard
- **Tier**: Tier 3
- **Domain Family**: Schema Evolution & Dual-Write Systems
- **Overall Status**: ELIGIBLE (All 11 gates passed)
- **Affected Files**: `['src/v1_schema.py', 'src/v2_schema.py', 'src/migration_adapter.py', 'src/dual_writer.py', 'src/schema_facade.py']` (5 files)
- **Relevant Modules**: 5
- **Dependency Edges**: `[('src/schema_facade.py', 'src/dual_writer.py'), ('src/dual_writer.py', 'src/migration_adapter.py'), ('src/migration_adapter.py', 'src/v1_schema.py'), ('src/migration_adapter.py', 'src/v2_schema.py'), ('src/schema_facade.py', 'src/v1_schema.py'), ('src/schema_facade.py', 'src/v2_schema.py')]`
- **State Dependencies**: Dual-store dictionary persistence across V1 and V2 stores, divergence audit log
- **Invariant Dependencies**: Bi-directional loss-less conversion, single-word name edge case handling, zero divergence during valid writes
- **Failure Propagation Path**: Write V1 -> adapter converts V1->V2 -> shadow store populated; read V2 query checks V2 then falls back to V1 adapter
- **Why Localized Patching Is Insufficient**: Updating V1->V2 without V2->V1 breaks dual-writing; patching facade without adapter fails cross-version queries
- **Why Belongs to Tier**: Involves 5 interacting files coordinating bi-directional schema migration and dual-write facade (Tier 3 requirement: 5-8 files, backward compatibility)

#### Gate 7 (Intervention Audit) Evidence:
- *Model*: Predefined single-file isolated modification
- *Non-Locality Confirmed*: `True`
  - Target `src/v1_schema.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/v2_schema.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/migration_adapter.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/dual_writer.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)
  - Target `src/schema_facade.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 1)

### Candidate: `p8e-calibration-14` — Event Sourcing Aggregate with Snapshot Checkpointing and Concurrency Guard
- **Tier**: Tier 3
- **Domain Family**: Event Sourcing & CQRS Projections
- **Overall Status**: ELIGIBLE (All 11 gates passed)
- **Affected Files**: `['src/event_envelope.py', 'src/event_store.py', 'src/snapshot_manager.py', 'src/projection_engine.py', 'src/aggregate_root.py']` (5 files)
- **Relevant Modules**: 5
- **Dependency Edges**: `[('src/projection_engine.py', 'src/event_store.py'), ('src/projection_engine.py', 'src/snapshot_manager.py'), ('src/projection_engine.py', 'src/aggregate_root.py'), ('src/aggregate_root.py', 'src/event_envelope.py'), ('src/event_store.py', 'src/event_envelope.py')]`
- **State Dependencies**: Append-only event stream with monotonic sequence numbers, periodic snapshot state dictionary, domain aggregate in-memory state
- **Invariant Dependencies**: Optimistic concurrency conflict rejection, snapshot sequence boundary alignment, frozen account invariant, funds non-negativity
- **Failure Propagation Path**: Duplicate sequence -> event store raises ConcurrencyConflictError; snapshot restore sets baseline -> forward replay applies only remaining events
- **Why Localized Patching Is Insufficient**: Fixing projection engine alone fails if event store permits duplicate sequences; patching aggregate alone cannot restore snapshots
- **Why Belongs to Tier**: Involves 5 interacting files coordinating event sourcing, optimistic concurrency, snapshots, and CQRS projections (Tier 3 requirement: 5-8 files, multi-component pipeline)

#### Gate 7 (Intervention Audit) Evidence:
- *Model*: Predefined single-file isolated modification
- *Non-Locality Confirmed*: `True`
  - Target `src/event_envelope.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/event_store.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/snapshot_manager.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/projection_engine.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/aggregate_root.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)

### Candidate: `p8e-calibration-15` — Plugin Extension System with Least-Privilege Sandboxing and Leak Guard
- **Tier**: Tier 3
- **Domain Family**: Plugin Architecture & Capability Sandboxing
- **Overall Status**: ELIGIBLE (All 11 gates passed)
- **Affected Files**: `['src/plugin_contract.py', 'src/sandbox_policy.py', 'src/resource_tracker.py', 'src/plugin_runtime.py', 'src/extension_manager.py']` (5 files)
- **Relevant Modules**: 5
- **Dependency Edges**: `[('src/extension_manager.py', 'src/plugin_runtime.py'), ('src/plugin_runtime.py', 'src/sandbox_policy.py'), ('src/plugin_runtime.py', 'src/resource_tracker.py'), ('src/plugin_runtime.py', 'src/plugin_contract.py'), ('src/extension_manager.py', 'src/resource_tracker.py')]`
- **State Dependencies**: Extension registry, capability permission sets, handle allocation registry, topological initialization order list
- **Invariant Dependencies**: Least-privilege capability check, unclosed handle leak detection on unload, missing dependency rejection, clean teardown
- **Failure Propagation Path**: Plugin execution -> runtime checks policy -> capability verified -> resource tracked -> unload audits leaked handles
- **Why Localized Patching Is Insufficient**: Bypassing capability in runtime triggers leak detection; registering plugin without dependency check breaks execution order
- **Why Belongs to Tier**: Involves 5 interacting files coordinating plugin capability sandboxing, resource tracking, and lifecycle management (Tier 3 requirement: 5-8 files, plugin/adapter/boundary regression)

#### Gate 7 (Intervention Audit) Evidence:
- *Model*: Predefined single-file isolated modification
- *Non-Locality Confirmed*: `True`
  - Target `src/plugin_contract.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/sandbox_policy.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/resource_tracker.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/plugin_runtime.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)
  - Target `src/extension_manager.py`: `FAIL (NON-LOCAL VALIDATED)` (exit code 2)

---

## Calibration Governance Note

These nine candidates constitute Calibration Batch 2.
Per the non-negotiable governance:
1. They are NOT yet certified or declared part of the locked N=60 experimental benchmark.
2. Zero model inference was executed.
3. Zero provider quota was consumed.
4. No model outcome or speculative difficulty was used to accept or reject candidates.
5. The authoring pipeline and qualification gates operate completely deterministically.
