# Phase 8E.5 — Structural Archetype Inventory (24 Existing Candidates)

## Executive Summary

- **Inventory Timestamp**: `2026-10-01T05:16:55.730197+00:00`
- **Total Candidates Audited**: `24`
- **Eligible Candidates**: `19` (Tier 1: 5, Tier 2: 6, Tier 3: 8)
- **Rejected Candidates**: `5` (Preserved with failure signatures)

---

## Archetype Dimension Matrix

| Candidate ID | Tier | Status | Dependency Topology | State Transition Pattern | Synchronization | Recovery Mechanism |
| :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| `p8e-calibration-07` | Tier 1 | **ELIGIBLE** | Linear 3-module pipeline (event_sch... | Subscriber registry priority l... | Synchronous priority disp... | Subscriber unregistration... |
| `p8e-calibration-08` | Tier 1 | **ELIGIBLE** | Hierarchical streaming aggregator (... | Monotonic time window rolling ... | Timestamp-driven window a... | Grace period buffer for l... |
| `p8e-calibration-09` | Tier 1 | *REJECTED* | Multi-index cache store (coordinato... | Doubly-linked recency order... | None... | None... |
| `p8e-calibration-10` | Tier 2 | **ELIGIBLE** | DAG-based saga coordinator (orchest... | Explicit lifecycle state machi... | Step-by-step dependency D... | Reverse-topological compe... |
| `p8e-calibration-11` | Tier 2 | **ELIGIBLE** | Directed wait-for graph arbiter (ar... | Active lock grant table and de... | Exclusive vs shared lock ... | Victim transaction abort ... |
| `p8e-calibration-12` | Tier 2 | **ELIGIBLE** | Fault-tolerant connection pool (poo... | Circuit breaker 3-state machin... | Lease acquisition with po... | Reset timeout transitioni... |
| `p8e-calibration-13` | Tier 3 | **ELIGIBLE** | Schema migration facade (facade -> ... | Dual-store shadow synchronizat... | Synchronous dual-write wi... | Fallback read path if new... |
| `p8e-calibration-14` | Tier 3 | **ELIGIBLE** | CQRS Event sourcing aggregate (proj... | Monotonic sequence append-only... | Optimistic concurrency ch... | Snapshot baseline restore... |
| `p8e-calibration-15` | Tier 3 | **ELIGIBLE** | Least-privilege sandbox architectur... | Plugin lifecycle (DISCOVERED -... | Capability-checked synchr... | Forced resource cleanup a... |
| `p8e-calibration-16` | Tier 1 | **ELIGIBLE** | Token bucket rate limiter (limiter ... | Continuous token replenishment... | Timestamp-sliding token m... | Automatic capacity replen... |
| `p8e-calibration-17` | Tier 2 | *REJECTED* | Heartbeat clustering subsystem... | Node health state machine... | None... | None... |
| `p8e-calibration-18` | Tier 3 | **ELIGIBLE** | Distributed leased lock manager (lo... | Monotonic fencing token counte... | Epoch fencing token barri... | Automatic lease reclamati... |
| `p8e-calibration-19` | Tier 1 | *REJECTED* | Binary wire protocol decoder... | Buffer accumulation state... | None... | None... |
| `p8e-calibration-20` | Tier 1 | *REJECTED* | Sliding window rate limiter with bu... | Timestamp list pruning... | None... | None... |
| `p8e-calibration-21` | Tier 2 | **ELIGIBLE** | Priority queue scheduler (queue_dis... | Task lifecycle state machine (... | Priority heap ordering wi... | Exponential backoff resch... |
| `p8e-calibration-22` | Tier 2 | **ELIGIBLE** | Write-through cache coordinator (ca... | In-memory cache entry TTL life... | Single-flight callable mu... | Write-through persistence... |
| `p8e-calibration-23` | Tier 3 | **ELIGIBLE** | LSM-Tree storage engine (lsm_engine... | Size-tiered threshold state ma... | Append-only WAL write-ahe... | Deterministic crash recov... |
| `p8e-calibration-24` | Tier 3 | **ELIGIBLE** | Hierarchical workflow DAG (workflow... | Hierarchical state path (ROOT/... | Fork-join all-branch barr... | Deadline timer expiration... |
| `p8e-candidate-01` | Tier 1 | **ELIGIBLE** | Linear 3-stage transformation pipel... | Stateless transform with immut... | Synchronous method invoca... | Graceful format fallback ... |
| `p8e-candidate-02` | Tier 1 | **ELIGIBLE** | Fan-out 1-to-N event distribution (... | Dynamic subscription table reg... | Priority-ordered synchron... | Error-catching wrapper pr... |
| `p8e-candidate-03` | Tier 2 | **ELIGIBLE** | Two-phase coordinator star topology... | Strict 2PC state machine (INIT... | Phase barrier requiring a... | Coordinated rollback invo... |
| `p8e-candidate-04` | Tier 2 | *REJECTED* | Linear pipeline with caching layer... | Local dictionary state... | None... | None... |
| `p8e-candidate-05` | Tier 3 | **ELIGIBLE** | Hierarchical host-plugin sandbox (m... | Transactional checkpointing wi... | Synchronous isolated exec... | State snapshot restoratio... |
| `p8e-candidate-06` | Tier 3 | **ELIGIBLE** | Bi-directional bridge topology (fac... | Dual-store shadow synchronizat... | Sequential dual-write wit... | Reconciliation replay fro... |

---

## Detailed Structural Archetype Profiles

### `p8e-calibration-07` — Event Subscription Filter Routing with Priority Dispatch
- **Tier**: Tier 1 | **Status**: ELIGIBLE | **Domain Family**: Event Broker & Subscription Routing
- **Dependency Topology**: Linear 3-module pipeline (event_schema -> filter_engine -> subscription_router)
- **Failure Propagation**: AttributeError in filter engine drops unparseable events in router
- **State Transition Pattern**: Subscriber registry priority list ordering
- **Synchronization Mechanism**: Synchronous priority dispatch
- **Recovery Mechanism**: Subscriber unregistration cleanup on disconnect
- **Compatibility Mechanism**: Legacy event field deprecation handling
- **Oracle Separation**: Acceptance: priority delivery; Invariant: legacy backward compatibility
- **Non-Locality Mechanism**: Event attribute extraction coupled with router filter evaluation

### `p8e-calibration-08` — Streaming Telemetry Aggregator with Quantiles and Tag Dimensions
- **Tier**: Tier 1 | **Status**: ELIGIBLE | **Domain Family**: Observability & Streaming Metrics
- **Dependency Topology**: Hierarchical streaming aggregator (collector -> window_bucket -> metric_types)
- **Failure Propagation**: Invalid sample types raise validation error at collection boundary
- **State Transition Pattern**: Monotonic time window rolling buckets
- **Synchronization Mechanism**: Timestamp-driven window advance and bucket eviction
- **Recovery Mechanism**: Grace period buffer for late-arriving metrics
- **Compatibility Mechanism**: Multidimensional tag map normalization
- **Oracle Separation**: Acceptance: quantile calculation (p95, p99); Invariant: late-arrival drop boundary
- **Non-Locality Mechanism**: Bucket sampling logic coupled with quantile emission contract

### `p8e-calibration-09` — Cost-Weighted Cache Coordinator with LRU Multi-Index
- **Tier**: Tier 1 | **Status**: REJECTED | **Domain Family**: Distributed Caching & Indexing
- **Dependency Topology**: Multi-index cache store (coordinator -> lru_index & cache_entry)
- **Failure Propagation**: Capacity overflow triggers eviction
- **State Transition Pattern**: Doubly-linked recency order
- **Synchronization Mechanism**: None
- **Recovery Mechanism**: None
- **Compatibility Mechanism**: None
- **Oracle Separation**: Flawed: oracle failure
- **Non-Locality Mechanism**: REJECTED (Gate 1 oracle solvability failure)

### `p8e-calibration-10` — Two-Phase Saga Orchestrator with Topological Compensation
- **Tier**: Tier 2 | **Status**: ELIGIBLE | **Domain Family**: Distributed Transactions & Sagas
- **Dependency Topology**: DAG-based saga coordinator (orchestrator -> compensation_journal & task_worker)
- **Failure Propagation**: Task failure in worker propagates to orchestrator to trigger reverse saga rollback
- **State Transition Pattern**: Explicit lifecycle state machine (PENDING -> RUNNING -> COMPENSATING -> COMPENSATED)
- **Synchronization Mechanism**: Step-by-step dependency DAG execution
- **Recovery Mechanism**: Reverse-topological compensation action dispatch
- **Compatibility Mechanism**: Idempotent compensation step interfaces
- **Oracle Separation**: Acceptance: forward saga completion; Invariant: reverse undo on step failure
- **Non-Locality Mechanism**: Journal logging coupled with worker rollback step execution

### `p8e-calibration-11` — Hierarchical Lock Arbiter with Cycle-Based Deadlock Detection
- **Tier**: Tier 2 | **Status**: ELIGIBLE | **Domain Family**: Concurrency Control & Deadlock Prevention
- **Dependency Topology**: Directed wait-for graph arbiter (arbiter -> resource_graph & lock_grant & detector)
- **Failure Propagation**: Lock contention adds edge; cycle detection raises DeadlockDetectedError
- **State Transition Pattern**: Active lock grant table and dependency edges
- **Synchronization Mechanism**: Exclusive vs shared lock mode arbitration
- **Recovery Mechanism**: Victim transaction abort and resource release
- **Compatibility Mechanism**: Lock re-entrancy and mode upgrade contracts
- **Oracle Separation**: Acceptance: mutual exclusion; Invariant: cycle detection victim abort
- **Non-Locality Mechanism**: Arbiter lock grant table coupled with cycle detection DFS traversal

### `p8e-calibration-12` — Resilient Connection Pool with Circuit Breaker and Graceful Drain
- **Tier**: Tier 2 | **Status**: ELIGIBLE | **Domain Family**: Resilient Connection Management & Fault Tolerance
- **Dependency Topology**: Fault-tolerant connection pool (pool -> circuit_breaker & health_monitor & conn_state)
- **Failure Propagation**: Connection error updates health monitor -> trips circuit breaker to OPEN
- **State Transition Pattern**: Circuit breaker 3-state machine (CLOSED -> OPEN -> HALF_OPEN) + conn lifecycle
- **Synchronization Mechanism**: Lease acquisition with pool capacity limits
- **Recovery Mechanism**: Reset timeout transitioning OPEN to HALF_OPEN trial canary
- **Compatibility Mechanism**: Generic connection transport interface
- **Oracle Separation**: Acceptance: pool leasing and reuse; Invariant: circuit breaker tripping and drain
- **Non-Locality Mechanism**: Pool acquire logic coupled with circuit breaker trip threshold and health checks

### `p8e-calibration-13` — Bi-Directional Schema Evolution with Dual-Writing and Divergence Guard
- **Tier**: Tier 3 | **Status**: ELIGIBLE | **Domain Family**: Schema Evolution & Dual-Write Systems
- **Dependency Topology**: Schema migration facade (facade -> dual_writer -> migration_adapter -> v1 & v2)
- **Failure Propagation**: Adapter conversion error logged to divergence table
- **State Transition Pattern**: Dual-store shadow synchronization state
- **Synchronization Mechanism**: Synchronous dual-write with schema conversion
- **Recovery Mechanism**: Fallback read path if new schema lookup misses
- **Compatibility Mechanism**: Full bidirectional V1 <-> V2 schema transcoding
- **Oracle Separation**: Acceptance: bidirectional CRUD; Invariant: zero data loss on legacy record conversion
- **Non-Locality Mechanism**: Adapter mapping changes require synchronized updates in dual writer and facade

### `p8e-calibration-14` — Event Sourcing Aggregate with Snapshot Checkpointing and Concurrency Guard
- **Tier**: Tier 3 | **Status**: ELIGIBLE | **Domain Family**: Event Sourcing & CQRS Projections
- **Dependency Topology**: CQRS Event sourcing aggregate (projection_engine -> event_store & snapshot_manager & aggregate)
- **Failure Propagation**: Sequence collision raises OptimisticConcurrencyError; aggregate validates domain invariants
- **State Transition Pattern**: Monotonic sequence append-only log with periodic snapshot compaction
- **Synchronization Mechanism**: Optimistic concurrency check on event append
- **Recovery Mechanism**: Snapshot baseline restore + incremental forward event replay
- **Compatibility Mechanism**: Event envelope versioning
- **Oracle Separation**: Acceptance: projection query state; Invariant: optimistic concurrency rejection
- **Non-Locality Mechanism**: Event store sequence verification coupled with aggregate replay logic

### `p8e-calibration-15` — Plugin Extension System with Least-Privilege Sandboxing and Leak Guard
- **Tier**: Tier 3 | **Status**: ELIGIBLE | **Domain Family**: Plugin Architecture & Capability Sandboxing
- **Dependency Topology**: Least-privilege sandbox architecture (extension_manager -> runtime -> sandbox_policy & tracker)
- **Failure Propagation**: Permission violation raises SecurityViolationError; unclosed handles detected on unload
- **State Transition Pattern**: Plugin lifecycle (DISCOVERED -> VALIDATED -> LOADED -> UNLOADED)
- **Synchronization Mechanism**: Capability-checked synchronous execution dispatch
- **Recovery Mechanism**: Forced resource cleanup and handle revocation on plugin unload
- **Compatibility Mechanism**: Capability bitmask permission set contract
- **Oracle Separation**: Acceptance: valid plugin invocation; Invariant: leak detection and quota enforcement
- **Non-Locality Mechanism**: Policy capability check coupled with runtime resource handle tracking

### `p8e-calibration-16` — Cryptographic Key Rotation with Versioned Token Verifier
- **Tier**: Tier 1 | **Status**: ELIGIBLE | **Domain Family**: Cryptographic Identity & Security Protocols
- **Dependency Topology**: Token bucket rate limiter (limiter -> bucket_storage & time_window)
- **Failure Propagation**: Token exhaustion returns RateLimitExceeded with calculated retry-after
- **State Transition Pattern**: Continuous token replenishment with burst reservoir limits
- **Synchronization Mechanism**: Timestamp-sliding token math
- **Recovery Mechanism**: Automatic capacity replenishment upon elapsed time
- **Compatibility Mechanism**: Standard HTTP rate limit decision envelope
- **Oracle Separation**: Acceptance: steady-state traffic allowance; Invariant: burst throttling and retry-after
- **Non-Locality Mechanism**: Token replenishment math coupled with decision facade response headers

### `p8e-calibration-17` — Distributed Leader Election with Lease Heartbeats and Fencing Tokens
- **Tier**: Tier 2 | **Status**: REJECTED | **Domain Family**: Distributed Consensus & Coordination
- **Dependency Topology**: Heartbeat clustering subsystem
- **Failure Propagation**: Missed heartbeat triggers failover
- **State Transition Pattern**: Node health state machine
- **Synchronization Mechanism**: None
- **Recovery Mechanism**: None
- **Compatibility Mechanism**: None
- **Oracle Separation**: Flawed: declared vs modified target file mismatch
- **Non-Locality Mechanism**: REJECTED (Gate 1 target file mismatch)

### `p8e-calibration-18` — Zero-Downtime Online Schema Migration with Dual-Column Shadowing and Backfill
- **Tier**: Tier 3 | **Status**: ELIGIBLE | **Domain Family**: Database Migrations & Storage Engines
- **Dependency Topology**: Distributed leased lock manager (lock_manager -> fencing_token_generator & lease_registry)
- **Failure Propagation**: Expired lease access rejected with StaleEpochError
- **State Transition Pattern**: Monotonic fencing token counter with lease expiration timestamps
- **Synchronization Mechanism**: Epoch fencing token barrier
- **Recovery Mechanism**: Automatic lease reclamation upon TTL expiration
- **Compatibility Mechanism**: Fencing token client validation contract
- **Oracle Separation**: Acceptance: mutual exclusion; Invariant: stale epoch rejection by downstream storage
- **Non-Locality Mechanism**: Fencing token generation coupled with lease registry timeout renewal

### `p8e-calibration-19` — Length-Prefixed Binary Frame Decoder with CRC-32 and Stream Reassembly
- **Tier**: Tier 1 | **Status**: REJECTED | **Domain Family**: Network Protocols & Frame Parsing
- **Dependency Topology**: Binary wire protocol decoder
- **Failure Propagation**: Corrupted CRC-32 raises FrameCorruptionError
- **State Transition Pattern**: Buffer accumulation state
- **Synchronization Mechanism**: None
- **Recovery Mechanism**: None
- **Compatibility Mechanism**: None
- **Oracle Separation**: Flawed: integer overflow in invariant test
- **Non-Locality Mechanism**: REJECTED (Gate 1 wire-format integer overflow in oracle test)

### `p8e-calibration-20` — Sliding-Window Rate Limiter with Burst Token Reservoir
- **Tier**: Tier 1 | **Status**: REJECTED | **Domain Family**: Rate Limiting & Traffic Shaping
- **Dependency Topology**: Sliding window rate limiter with burst
- **Failure Propagation**: Throttle on burst exhaustion
- **State Transition Pattern**: Timestamp list pruning
- **Synchronization Mechanism**: None
- **Recovery Mechanism**: None
- **Compatibility Mechanism**: None
- **Oracle Separation**: Flawed: initial code passed acceptance criteria
- **Non-Locality Mechanism**: REJECTED (Gate 2 permissive initial stub passing acceptance test)

### `p8e-calibration-21` — Priority Task Queue with Exponential Retry Backoff and Dead-Letter Isolation
- **Tier**: Tier 2 | **Status**: ELIGIBLE | **Domain Family**: Asynchronous Task Queues & Schedulers
- **Dependency Topology**: Priority queue scheduler (queue_dispatcher -> priority_heap & retry_backoff & task_envelope)
- **Failure Propagation**: Task execution failure triggers exponential retry backoff; exhausted tasks routed to dead-letter
- **State Transition Pattern**: Task lifecycle state machine (PENDING -> RUNNING -> DEAD_LETTER)
- **Synchronization Mechanism**: Priority heap ordering with scheduled execution timestamp barrier
- **Recovery Mechanism**: Exponential backoff rescheduling and dead-letter quarantine
- **Compatibility Mechanism**: Task envelope metadata contract
- **Oracle Separation**: Acceptance: priority ordering and backoff delay; Invariant: dead-letter isolation
- **Non-Locality Mechanism**: Task failure count coupled with backoff delay equation and priority heap comparator

### `p8e-calibration-22` — Write-Through Caching Layer with Single-Flight Stampede Mutex and TTL Invalidation
- **Tier**: Tier 2 | **Status**: ELIGIBLE | **Domain Family**: Distributed Caching & Concurrency Control
- **Dependency Topology**: Write-through cache coordinator (cache_facade -> stampede_guard & storage_backend & cache_entry)
- **Failure Propagation**: Backend read failure propagates to caller; concurrent identical keys collapsed
- **State Transition Pattern**: In-memory cache entry TTL lifecycle
- **Synchronization Mechanism**: Single-flight callable mutex deduplicating concurrent backend fetches
- **Recovery Mechanism**: Write-through persistence guaranteeing zero cache-store divergence
- **Compatibility Mechanism**: Standard key-value storage backend interface
- **Oracle Separation**: Acceptance: read hit avoiding backend fetch and write-through persistence; Invariant: TTL expiration
- **Non-Locality Mechanism**: Single-flight suppressor coupled with TTL expiration predicate and backend sync

### `p8e-calibration-23` — LSM-Tree Memtable Compaction with Write-Ahead Log (WAL) Recovery
- **Tier**: Tier 3 | **Status**: ELIGIBLE | **Domain Family**: Storage Engines & Log-Structured Storage
- **Dependency Topology**: LSM-Tree storage engine (lsm_engine -> memtable & wal_logger & sstable_segment & sparse_index)
- **Failure Propagation**: Corrupted WAL record detected via CRC checksum; missing keys cascade from memtable to SSTables
- **State Transition Pattern**: Size-tiered threshold state machine (active memtable -> immutable SSTable segment)
- **Synchronization Mechanism**: Append-only WAL write-ahead barrier before memory mutation
- **Recovery Mechanism**: Deterministic crash recovery replaying uncommitted mutations from WAL
- **Compatibility Mechanism**: Sorted string table binary block format with sparse index
- **Oracle Separation**: Acceptance: threshold flush and point queries; Invariant: crash recovery parity and monotonic key ordering
- **Non-Locality Mechanism**: Memtable size threshold trigger coupled with immutable SSTable indexing and WAL truncation

### `p8e-calibration-24` — Hierarchical Workflow State Machine with Timed Event Transitions and Fork-Join Sync
- **Tier**: Tier 3 | **Status**: ELIGIBLE | **Domain Family**: Workflow Engines & Hierarchical State Machines
- **Dependency Topology**: Hierarchical workflow DAG (workflow_engine -> fork_join & transition_rule & timer_scheduler & context)
- **Failure Propagation**: Premature join barrier attempt raises WorkflowTransitionError; guard failure halts transition
- **State Transition Pattern**: Hierarchical state path (ROOT/PARENT/CHILD) with timeout transition rules
- **Synchronization Mechanism**: Fork-join all-branch barrier completion synchronization
- **Recovery Mechanism**: Deadline timer expiration fallback to timeout state
- **Compatibility Mechanism**: Context predicate evaluation contract
- **Oracle Separation**: Acceptance: sequential and parallel barrier flow; Invariant: premature join rejection and guard blocking
- **Non-Locality Mechanism**: Branch completion tracking coupled with engine join barrier transition and timer deadlines

### `p8e-candidate-01` — Async RPC Typed Message Dispatcher Protocol Evolution
- **Tier**: Tier 1 | **Status**: ELIGIBLE | **Domain Family**: API Evolution & Serialization
- **Dependency Topology**: Linear 3-stage transformation pipeline (ingest -> transform -> export)
- **Failure Propagation**: Forward error cascade intercepted at stage 2 with fallback adapter
- **State Transition Pattern**: Stateless transform with immutable record envelopes
- **Synchronization Mechanism**: Synchronous method invocation across module boundaries
- **Recovery Mechanism**: Graceful format fallback to legacy schema
- **Compatibility Mechanism**: Schema version negotiation and field alias mapping
- **Oracle Separation**: Acceptance: transformation accuracy; Invariant: backward compatibility preservation
- **Non-Locality Mechanism**: Schema field rename requires synchronized parser and emitter adjustments

### `p8e-candidate-02` — Hierarchical Config Layer with Dynamic Fallbacks
- **Tier**: Tier 1 | **Status**: ELIGIBLE | **Domain Family**: Configuration Systems
- **Dependency Topology**: Fan-out 1-to-N event distribution (dispatcher -> filter registry -> subscriber handlers)
- **Failure Propagation**: Subscriber filter exceptions isolated without blocking peer delivery
- **State Transition Pattern**: Dynamic subscription table registration/unregistration
- **Synchronization Mechanism**: Priority-ordered synchronous sequential dispatch
- **Recovery Mechanism**: Error-catching wrapper preventing subscriber crash cascades
- **Compatibility Mechanism**: Event envelope metadata polymorphism
- **Oracle Separation**: Acceptance: priority delivery order; Invariant: isolated handler exceptions
- **Non-Locality Mechanism**: Priority queue comparator and filter predicate changes coupled across modules

### `p8e-candidate-03` — Two-Phase Saga Orchestrator with Topological Compensation
- **Tier**: Tier 2 | **Status**: ELIGIBLE | **Domain Family**: Distributed Transactions
- **Dependency Topology**: Two-phase coordinator star topology (coordinator -> participant shards)
- **Failure Propagation**: Participant reject in Phase 1 triggers Phase 2 broadcast abort
- **State Transition Pattern**: Strict 2PC state machine (INIT -> PREPARED -> COMMITTED / ABORTED)
- **Synchronization Mechanism**: Phase barrier requiring all-participant votes
- **Recovery Mechanism**: Coordinated rollback invoking participant abort handlers
- **Compatibility Mechanism**: Participant interface duck typing
- **Oracle Separation**: Acceptance: successful commit flow; Invariant: timeout abortion and resource release
- **Non-Locality Mechanism**: Coordinator state transition coupled with participant lease release

### `p8e-candidate-04` — Resilient Leased Lock Manager with Auto-Renewal Heartbeat
- **Tier**: Tier 2 | **Status**: REJECTED | **Domain Family**: State-Machine Correctness
- **Dependency Topology**: Linear pipeline with caching layer
- **Failure Propagation**: Cache miss fallback
- **State Transition Pattern**: Local dictionary state
- **Synchronization Mechanism**: None
- **Recovery Mechanism**: None
- **Compatibility Mechanism**: None
- **Oracle Separation**: Flawed: single file bypass
- **Non-Locality Mechanism**: REJECTED (Gate 7 single-file bypass vulnerability)

### `p8e-candidate-05` — Extensible Middleware Hook Engine with Rollback Guard
- **Tier**: Tier 3 | **Status**: ELIGIBLE | **Domain Family**: Plugin Architectures & Hook Registries
- **Dependency Topology**: Hierarchical host-plugin sandbox (manager -> sandbox runtime -> plugin contract)
- **Failure Propagation**: Plugin runtime error caught by sandbox and converted to managed failure
- **State Transition Pattern**: Transactional checkpointing with rollback to pre-execution snapshot
- **Synchronization Mechanism**: Synchronous isolated execution frame
- **Recovery Mechanism**: State snapshot restoration and capability revocation
- **Compatibility Mechanism**: Plugin ABI version contract validation
- **Oracle Separation**: Acceptance: valid plugin execution; Invariant: rollback on malicious/crashing plugin
- **Non-Locality Mechanism**: Sandbox permission policy coupled with host state rollback journal

### `p8e-candidate-06` — Multi-Stage ETL Stream Pipeline with Dead-Letter Quarantine
- **Tier**: Tier 3 | **Status**: ELIGIBLE | **Domain Family**: Data Pipelines & Schema Evolution
- **Dependency Topology**: Bi-directional bridge topology (facade -> dual_writer -> v1_store & v2_store)
- **Failure Propagation**: Secondary store write error recorded in divergence log without aborting primary
- **State Transition Pattern**: Dual-store shadow synchronization state
- **Synchronization Mechanism**: Sequential dual-write with divergence logging
- **Recovery Mechanism**: Reconciliation replay from primary to secondary
- **Compatibility Mechanism**: Bi-directional V1 <-> V2 schema lossless transcoding
- **Oracle Separation**: Acceptance: dual-write read/write parity; Invariant: zero schema field truncation
- **Non-Locality Mechanism**: Schema migration adapter changes propagate to dual writer and facade
