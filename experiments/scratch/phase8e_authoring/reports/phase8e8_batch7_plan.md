# Phase 8E.8 — Batch 7 Controlled Authoring Plan (6 Tasks)
**Protocol**: Phase-8.2-Hardened | **Status**: PLANNING ONLY (NO CODE GENERATED) | **Timestamp**: 2026-10-10T20:04:27.265486+00:00

> [!CAUTION]
> **HARD PROTOCOL GUARD**: This document represents an architectural specification and pre-authoring plan ONLY. No candidate code, tests, or workspaces for Batch 7 have been generated or instantiated. Execution is strictly blocked until authorized in Phase 8E.9.

## 1. Batch 7 Allocation & Objectives
- **Target Size**: Exactly 6 candidates (`p8e-calibration-37` through `42`)
- **Tier Distribution**: 2 Tier 1, 2 Tier 2, 2 Tier 3
- **Primary Objective**: Diversify portfolio mechanisms by expanding into streaming probabilistic algorithms, SemVer constraint solving, standalone circuit breaking, work-stealing scheduling, Raft consensus, and quorum read-repair cache meshes.

---

## 2. Planned Batch 7 Candidate Specifications

### Candidate 37: `p8e-calibration-37` (Tier 1)
- **Structural Family**: `FAM-12` (Streaming Probabilistic Data Structures)
- **Archetype**: Reservoir Sampling Stream with Dynamic Replacement Probabilities
- **Nearest Existing**: `p8e-calibration-08` (Telemetry Aggregator)
- **Target Files (3)**: `sampler.py`, `reservoir_buffer.py`, `probability_engine.py`
- **Distinction Rationale**: Maintains uniform random sample of size K over unbounded stream using Algorithm R / A-Chao index math, completely distinct from time-bucket quantiles.
- **Oracle Coupling**: `test_acceptance.py` asserts sample distribution; `test_invariants.py` asserts strict capacity bound maintenance.

### Candidate 38: `p8e-calibration-38` (Tier 1)
- **Structural Family**: `FAM-13` (Constraint Satisfaction & Dependency Resolution)
- **Archetype**: Semantic Version Range Constraint Solver & Compatibility Matrix
- **Nearest Existing**: `p8e-candidate-01` (RPC Evolution)
- **Target Files (3)**: `solver.py`, `version_parser.py`, `constraint_evaluator.py`
- **Distinction Rationale**: Evaluates SemVer 2.0 range bounds (^1.2.0, ~2.0.0, >=1.0 <2.0) across package dependency matrices, structurally distinct from message serialization.
- **Oracle Coupling**: `test_acceptance.py` asserts SemVer caret/tilde resolution; `test_invariants.py` asserts conflict path identification.

### Candidate 39: `p8e-calibration-39` (Tier 2)
- **Structural Family**: `FAM-T2-01` (Fault Tolerance & Resilience Engineering)
- **Archetype**: Circuit Breaker with Half-Open Probing & Failure Rate Sliding Window
- **Nearest Existing**: `p8e-calibration-12` (Connection Pool with Breaker)
- **Target Files (4)**: `circuit_breaker.py`, `state_manager.py`, `failure_window.py`, `canary_probe.py`
- **Distinction Rationale**: Standalone resilience library managing call execution wrappers, sliding error percentages, and probe timeouts across 4 files without connection leasing.
- **Oracle Coupling**: `test_acceptance.py` asserts closed-to-open and half-open recovery; `test_invariants.py` asserts immediate call rejection when open.

### Candidate 40: `p8e-calibration-40` (Tier 2)
- **Structural Family**: `FAM-T2-02` (Concurrent Scheduling & Work-Stealing)
- **Archetype**: Bounded Work-Stealing Task Scheduler with Thief Contention Arbitration
- **Nearest Existing**: `p8e-calibration-21` (Priority Queue)
- **Target Files (4)**: `scheduler.py`, `worker_thread.py`, `work_deque.py`, `thief_arbiter.py`
- **Distinction Rationale**: Multi-threaded worker pool where each worker owns a local deque and steals from peers on idle with random backoff, distinct from single priority heap.
- **Oracle Coupling**: `test_acceptance.py` asserts multi-worker throughput and work-stealing balancing; `test_invariants.py` asserts zero duplicate execution.

### Candidate 41: `p8e-calibration-41` (Tier 3)
- **Structural Family**: `FAM-T3-01` (Distributed Consensus & State Machine Replication)
- **Archetype**: Raft Consensus State Machine with AppendEntries RPC & Leader Heartbeats
- **Nearest Existing**: `p8e-candidate-03` (2PC Coordinator)
- **Target Files (5)**: `raft_node.py`, `election_timer.py`, `rpc_transport.py`, `log_manager.py`, `state_machine.py`
- **Distinction Rationale**: Full Raft consensus protocol implementing leader election, randomized election timers, term tracking, log replication matching, and commit index advancement across 5 files.
- **Oracle Coupling**: `test_acceptance.py` asserts leader election and log replication commit; `test_invariants.py` asserts rejection of stale terms and leader completeness.

### Candidate 42: `p8e-calibration-42` (Tier 3)
- **Structural Family**: `FAM-T3-02` (Distributed Storage & Mesh Coordination)
- **Archetype**: Distributed Read-Repair Cache Mesh with Version Vectors & Quorum Invalidation
- **Nearest Existing**: `p8e-calibration-22` (Write-Through Cache)
- **Target Files (5)**: `cache_mesh.py`, `mesh_node.py`, `quorum_evaluator.py`, `version_tracker.py`, `repair_worker.py`
- **Distinction Rationale**: Coordinated cache mesh across N nodes that sends quorum reads (R=2, W=2, N=3), detects stale data using version vectors, and triggers asynchronous read-repair writes across 5 files.
- **Oracle Coupling**: `test_acceptance.py` asserts quorum read/write consistency; `test_invariants.py` asserts asynchronous read-repair of stale node versions.

---

## 3. Post-Batch 7 Projected Portfolio Balance

| Tier | Current Eligible | Batch 7 Planned | Projected Eligible | Target Eligible | Remaining Required After Batch 7 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Tier 1** | 12 | +2 | 14 | 20 | 6 |
| **Tier 2** | 9 | +2 | 11 | 20 | 9 |
| **Tier 3** | 9 | +2 | 11 | 20 | 9 |
| **Total** | **30** | **+6** | **36** | **60** | **24** |
