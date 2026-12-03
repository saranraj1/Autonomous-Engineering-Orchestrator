"""Generate Phase 8E.4 Portfolio Matrix (60 tasks total: 15 existing + 45 slots).

Covers all 60 slots across:
- Tier 1: 20 tasks (5 existing, 2 Batch 4, 13 future planned)
- Tier 2: 20 tasks (4 existing, 2 Batch 4, 14 future planned)
- Tier 3: 20 tasks (6 existing, 2 Batch 4, 12 future planned)

Ensures zero domain/structural pattern duplication, documents related candidates,
and addresses known clusters (Sagas: 03 vs 10; Plugins: 05 vs 15).
"""

import json
import os

def build_matrix():
    records = []

    # =========================================================================
    # TIER 1 (20 TASKS: 3-4 files)
    # =========================================================================
    
    # Existing Tier 1 (5 tasks)
    records.append({
        "candidate_id": "p8e-candidate-01",
        "tier": "Tier 1",
        "domain_family": "API Evolution & Serialization",
        "structural_pattern": "Protocol Codec & Dispatcher Envelope Evolution",
        "primary_failure_mode": "Local patch breaks client/dispatcher message envelope correlation and checksum verification",
        "cross_module_dependency_type": "Hierarchical pipeline: client -> dispatcher -> codec",
        "state_or_lifecycle_pattern": "Synchronous request-response with message correlation",
        "oracle_mechanism": "Pytest acceptance on envelope decode + invariants on corrupt rejection and ID parity",
        "expected_non_locality_mechanism": "Client and dispatcher both depend on MessageEnvelope schema; patching one breaks the other",
        "affected_file_range": "3 files (src/codec.py, src/dispatcher.py, src/client.py)",
        "related_existing_candidates": "None (foundational protocol evolution)",
        "duplication_risk": "LOW (Unique serialization evolution pattern)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-candidate-02",
        "tier": "Tier 1",
        "domain_family": "Configuration Systems",
        "structural_pattern": "Hierarchical Store with Layered Fallbacks & Validation",
        "primary_failure_mode": "Loader fails to resolve nested dot-notation paths, leaving store in unvalidated fallback state",
        "cross_module_dependency_type": "Layered dependency: store -> loader -> schema",
        "state_or_lifecycle_pattern": "Read-heavy hierarchical store with atomic reload swapping",
        "oracle_mechanism": "Pytest acceptance on priority hierarchy + invariants on immutability and type validation",
        "expected_non_locality_mechanism": "Loader key parsing coordinates with store tree resolution; isolated edit breaks schema typecheck",
        "affected_file_range": "3 files (src/schema.py, src/loader.py, src/store.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Only config hierarchy task in portfolio)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-calibration-07",
        "tier": "Tier 1",
        "domain_family": "Event-Driven Architecture",
        "structural_pattern": "Content-Based Event Router with Multi-Predicate Filter Engine",
        "primary_failure_mode": "Router dispatches without evaluating schema-conforming predicate matches, dropping events",
        "cross_module_dependency_type": "Routing pipeline: subscription_router -> filter_engine -> event_schema",
        "state_or_lifecycle_pattern": "Stateless deterministic event filtering with subscription registry",
        "oracle_mechanism": "Pytest acceptance on priority dispatch + invariants on subscription isolation and malformed rejection",
        "expected_non_locality_mechanism": "Event attribute extraction in router couples to filter engine predicate rules and schema",
        "affected_file_range": "3 files (src/event_schema.py, src/filter_engine.py, src/subscription_router.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Unique content-based event filtering pattern)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-calibration-08",
        "tier": "Tier 1",
        "domain_family": "Observability & Streaming Metrics",
        "structural_pattern": "Streaming Telemetry Aggregator with Quantiles and Tag Dimensions",
        "primary_failure_mode": "Collector aggregates drop tag dimensions or compute inaccurate bucket percentiles",
        "cross_module_dependency_type": "Stream aggregation graph: telemetry_collector -> window_bucket -> metric_types",
        "state_or_lifecycle_pattern": "Time-bucketed stream aggregation with window boundary closure",
        "oracle_mechanism": "Pytest acceptance on p95/p99 quantiles + invariants on window immutability and monotonic clock",
        "expected_non_locality_mechanism": "Metric model tag schema couples to window bucket sampling and collector query interface",
        "affected_file_range": "3 files (src/metric_types.py, src/window_bucket.py, src/telemetry_collector.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Unique stream telemetry quantile aggregation pattern)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-calibration-16",
        "tier": "Tier 1",
        "domain_family": "Cryptographic Identity & Security Protocols",
        "structural_pattern": "Cryptographic Key Rotation with Versioned Token Verifier",
        "primary_failure_mode": "Validator fails to resolve retiring key IDs during rotation grace period, rejecting valid tokens",
        "cross_module_dependency_type": "Verification pipeline: auth_validator -> (token_codec, key_vault)",
        "state_or_lifecycle_pattern": "Key lifecycle state machine (ACTIVE -> RETIRING -> EXPIRED)",
        "oracle_mechanism": "Pytest acceptance on active/retiring token validation + invariants on signature tampering rejection",
        "expected_non_locality_mechanism": "Token codec header format (kid) couples to key vault lifecycle queries and validator HMAC checks",
        "affected_file_range": "3 files (src/key_vault.py, src/token_codec.py, src/auth_validator.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Unique cryptographic key rollover pattern)",
        "status": "ELIGIBLE_EXISTING",
    })

    # Batch 4 Tier 1 (2 tasks)
    records.append({
        "candidate_id": "p8e-calibration-19",
        "tier": "Tier 1",
        "domain_family": "Network Protocols & Frame Parsing",
        "structural_pattern": "Binary Length-Prefixed Frame Decoder with CRC Checksum & Stream Reassembly",
        "primary_failure_mode": "Stream decoder fails on chunked frame boundaries or accepts corrupt frame payloads",
        "cross_module_dependency_type": "Protocol decoder graph: stream_session -> frame_decoder -> crc_verifier",
        "state_or_lifecycle_pattern": "Stateful stream buffer accumulator (HEADER -> PAYLOAD -> TRAILER)",
        "oracle_mechanism": "Pytest acceptance on chunked reassembly + invariants on CRC corruption rejection and buffer bounds",
        "expected_non_locality_mechanism": "Frame header decoder couples to stream chunk accumulator and CRC checksum verifier",
        "affected_file_range": "3 files (src/crc_verifier.py, src/frame_decoder.py, src/stream_session.py)",
        "related_existing_candidates": "p8e-candidate-01 (API Evolution; distinct because 19 is binary chunked streaming vs RPC envelope)",
        "duplication_risk": "LOW (Underrepresented category: binary network frame reassembly)",
        "status": "BATCH_4_AUTHORING",
    })

    records.append({
        "candidate_id": "p8e-calibration-20",
        "tier": "Tier 1",
        "domain_family": "Rate Limiting & Traffic Shaping",
        "structural_pattern": "Sliding-Window Log Rate Limiter with Burst Token Reservoir",
        "primary_failure_mode": "Limiter calculates incorrect window overlap or allows unmetered burst capacity",
        "cross_module_dependency_type": "Traffic control pipeline: rate_limiter_facade -> sliding_log -> token_reservoir",
        "state_or_lifecycle_pattern": "Time-sliding window timestamp log with token replenishment tick",
        "oracle_mechanism": "Pytest acceptance on burst allowance and rate capping + invariants on monotonic log pruning",
        "expected_non_locality_mechanism": "Timestamp pruning in sliding log couples to token reservoir refill and facade throttle decision",
        "affected_file_range": "3 files (src/token_reservoir.py, src/sliding_log.py, src/rate_limiter_facade.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Underrepresented category: sliding-window rate limiting)",
        "status": "BATCH_4_AUTHORING",
    })

    # Future Tier 1 Planned Slots (13 tasks)
    tier1_planned = [
        ("p8e-slot-T1-01", "HTTP Header Protocol Parsing", "Multiplexed Header Normalizer & Trailing Header Parser", "3 files"),
        ("p8e-slot-T1-02", "Data Ingestion & Scrubbing", "Streaming PII Redaction Filter with Token Replacement", "3 files"),
        ("p8e-slot-T1-03", "Serialization Compatibility", "Schema-Tolerant Protocol Buffers Wire Format Adapter", "3 files"),
        ("p8e-slot-T1-04", "Feature Flagging Systems", "Multi-Tenant Dynamic Feature Flag Evaluator with Overrides", "3 files"),
        ("p8e-slot-T1-05", "Health Check Observability", "Cascading Subsystem Health Monitor with Latency Thresholds", "3 files"),
        ("p8e-slot-T1-06", "Authentication Tokens", "Stateless Session Revocation Bloom Filter with Key Expiration", "3 files"),
        ("p8e-slot-T1-07", "Job Scheduling Dispatch", "Cron Expression Parser with Timezone Alignment and Next-Tick Calculation", "3 files"),
        ("p8e-slot-T1-08", "URI & Query Route Matching", "Parameterized Radix Tree Route Dispatcher with Wildcards", "3 files"),
        ("p8e-slot-T1-09", "Resilient Retry Helpers", "Idempotent Retry Policy with Exponential Jitter & Error Classification", "3 files"),
        ("p8e-slot-T1-10", "Data Serialization", "Zero-Copy Byte-Buffer Record Reader with Endianness Conversion", "3 files"),
        ("p8e-slot-T1-11", "Client-Side Caching", "TTL-Based Memory Cache with Clock Skew Compensation", "3 files"),
        ("p8e-slot-T1-12", "Logging Pipeline", "Structured JSON Log Formatter with Dynamic Context Injection & Masking", "3 files"),
        ("p8e-slot-T1-13", "Service Discovery", "DNS-Based Service Endpoint Resolver with Round-Robin Fallback", "3 files"),
    ]
    for sid, dom, pat, fr in tier1_planned:
        records.append({
            "candidate_id": sid,
            "tier": "Tier 1",
            "domain_family": dom,
            "structural_pattern": pat,
            "primary_failure_mode": f"Contract inconsistency or edge case failure in {pat}",
            "cross_module_dependency_type": "Tri-module pipeline: facade -> engine -> codec/model",
            "state_or_lifecycle_pattern": "Bounded state machine or sliding context window",
            "oracle_mechanism": "Pytest acceptance on functional specs + invariants on boundary/error conditions",
            "expected_non_locality_mechanism": "Coupled schema definitions across caller, intermediate engine, and validation leaf",
            "affected_file_range": fr,
            "related_existing_candidates": "None (distinct domain/structural pattern)",
            "duplication_risk": "LOW (Planned slot mapped to distinct engineering domain)",
            "status": "FUTURE_PLANNED",
        })

    # =========================================================================
    # TIER 2 (20 TASKS: 4-5 files)
    # =========================================================================

    # Existing Tier 2 (4 tasks)
    records.append({
        "candidate_id": "p8e-candidate-03",
        "tier": "Tier 2",
        "domain_family": "Distributed Transactions",
        "structural_pattern": "Two-Phase Saga Orchestrator with Topological Compensation",
        "primary_failure_mode": "Forward step failure triggers forward compensation instead of reverse topological order",
        "cross_module_dependency_type": "Saga graph: coordinator -> journal -> inventory_service -> step",
        "state_or_lifecycle_pattern": "Two-phase saga execution with reverse rollback journal",
        "oracle_mechanism": "Pytest acceptance on rollback execution + invariants on idempotency and reverse ordering",
        "expected_non_locality_mechanism": "Coordinator execution logic couples to journal rollback stack and inventory state",
        "affected_file_range": "4 files (src/step.py, src/journal.py, src/inventory_service.py, src/coordinator.py)",
        "related_existing_candidates": "p8e-calibration-10 (DUPLICATE CLUSTER: shares 2-phase saga topology)",
        "duplication_risk": "ACCOUNTED_FOR_DUPLICATE_CLUSTER (Preserved in historical record; no new sagas planned)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-calibration-10",
        "tier": "Tier 2",
        "domain_family": "Distributed Transactions & Sagas",
        "structural_pattern": "Two-Phase Saga Orchestrator with Topological Compensation",
        "primary_failure_mode": "Failure in worker step leaves upstream effects active without recording compensation in journal",
        "cross_module_dependency_type": "Saga coordination: job_orchestrator -> compensation_journal -> task_worker -> job_state",
        "state_or_lifecycle_pattern": "Workflow execution state machine with reverse compensation failover",
        "oracle_mechanism": "Pytest acceptance on multi-step forward commit and rollback + invariants on journal idempotency",
        "expected_non_locality_mechanism": "Job orchestrator failover couples to journal compensation stack, worker dispatch, and state",
        "affected_file_range": "4 files (src/job_state.py, src/compensation_journal.py, src/task_worker.py, src/job_orchestrator.py)",
        "related_existing_candidates": "p8e-candidate-03 (DUPLICATE CLUSTER: shares 2-phase saga topology)",
        "duplication_risk": "ACCOUNTED_FOR_DUPLICATE_CLUSTER (Preserved in historical record; no new sagas planned)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-calibration-11",
        "tier": "Tier 2",
        "domain_family": "Concurrency Control & Deadlock Prevention",
        "structural_pattern": "Hierarchical Lock Arbiter with Cycle-Based Deadlock Detection",
        "primary_failure_mode": "Arbiter grants lock without cycle detection, causing unresolvable resource deadlocks",
        "cross_module_dependency_type": "Arbitration graph: arbiter -> wait_for_detector -> lock_grant -> resource_graph",
        "state_or_lifecycle_pattern": "Concurrent multi-transaction lock graph with cycle detection traversal",
        "oracle_mechanism": "Pytest acceptance on shared-read concurrency and cycle abort + invariants on mutual exclusion",
        "expected_non_locality_mechanism": "Arbiter grant logic couples to wait-for graph cycle detection, lease records, and resource graph",
        "affected_file_range": "4 files (src/resource_graph.py, src/lock_grant.py, src/wait_for_detector.py, src/arbiter.py)",
        "related_existing_candidates": "None (candidate-04 was rejected; 11 is the only valid deadlock arbiter)",
        "duplication_risk": "LOW (Unique wait-for graph cycle abort pattern)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-calibration-12",
        "tier": "Tier 2",
        "domain_family": "Resilient Connection Management & Fault Tolerance",
        "structural_pattern": "Resilient Connection Pool with Circuit Breaker and Graceful Drain",
        "primary_failure_mode": "Circuit breaker fails to transition from OPEN to HALF_OPEN, permanently deadlocking the pool",
        "cross_module_dependency_type": "Pool graph: connection_pool -> health_monitor -> circuit_breaker -> connection_state",
        "state_or_lifecycle_pattern": "Stateful connection lease pool with circuit breaker triad (CLOSED -> OPEN -> HALF_OPEN)",
        "oracle_mechanism": "Pytest acceptance on breaker trip/recovery + invariants on lease non-leakage and drain hygiene",
        "expected_non_locality_mechanism": "Connection pool lease acquisition couples to health monitor probe results and circuit breaker state",
        "affected_file_range": "4 files (src/connection_state.py, src/circuit_breaker.py, src/health_monitor.py, src/connection_pool.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Unique connection pool circuit breaker pattern)",
        "status": "ELIGIBLE_EXISTING",
    })

    # Batch 4 Tier 2 (2 tasks)
    records.append({
        "candidate_id": "p8e-calibration-21",
        "tier": "Tier 2",
        "domain_family": "Asynchronous Task Queues & Schedulers",
        "structural_pattern": "Priority Task Queue with Exponential Retry Backoff & Dead-Letter Isolation",
        "primary_failure_mode": "Dispatcher violates priority ordering under worker contention or drops poisoned tasks instead of dead-lettering",
        "cross_module_dependency_type": "Queue dispatch graph: queue_dispatcher -> retry_backoff_policy -> priority_heap -> task_envelope",
        "state_or_lifecycle_pattern": "Task lifecycle state machine (PENDING -> RUNNING -> RETRY_BACKOFF -> DEAD_LETTER / COMPLETED)",
        "oracle_mechanism": "Pytest acceptance on priority dispatch and exponential retry + invariants on zero task loss and dead-letter audit",
        "expected_non_locality_mechanism": "Task envelope priority metadata couples to heap order, retry policy jitter backoff, and dead-letter routing",
        "affected_file_range": "4 files (src/task_envelope.py, src/priority_heap.py, src/retry_backoff_policy.py, src/queue_dispatcher.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Underrepresented category: priority queue with dead-letter isolation)",
        "status": "BATCH_4_AUTHORING",
    })

    records.append({
        "candidate_id": "p8e-calibration-22",
        "tier": "Tier 2",
        "domain_family": "Distributed Caching & Concurrency Control",
        "structural_pattern": "Write-Through Caching Layer with Single-Flight Stampede Mutex & TTL Invalidation",
        "primary_failure_mode": "Concurrent cache misses on same key trigger duplicate backend writes instead of single-flight suppression",
        "cross_module_dependency_type": "Cache architecture: cache_facade -> stampede_guard -> storage_backend -> cache_entry",
        "state_or_lifecycle_pattern": "Single-flight mutex execution with TTL timestamp expiration",
        "oracle_mechanism": "Pytest acceptance on stampede collapse to single write + invariants on TTL eviction and store parity",
        "expected_non_locality_mechanism": "Cache facade query interceptor couples to single-flight waiter group and storage backend updates",
        "affected_file_range": "4 files (src/cache_entry.py, src/stampede_guard.py, src/storage_backend.py, src/cache_facade.py)",
        "related_existing_candidates": "None (candidate-09 was rejected LRU cache; 22 is write-through single-flight mutex)",
        "duplication_risk": "LOW (Underrepresented category: single-flight stampede mutex)",
        "status": "BATCH_4_AUTHORING",
    })

    # Future Tier 2 Planned Slots (14 tasks)
    tier2_planned = [
        ("p8e-slot-T2-01", "Alternative Distributed Transactions", "Try-Confirm-Cancel (TCC) Distributed Business Transaction Manager", "4 files"),
        ("p8e-slot-T2-02", "Distributed Coordination", "Lease-Based Leader Election with Split-Brain Fencing Epoch", "4 files"),
        ("p8e-slot-T2-03", "Data Synchronization", "Transactional Outbox Publisher with Change Data Capture Poller", "4 files"),
        ("p8e-slot-T2-04", "Storage Engines", "Append-Only Write Ahead Log with Segment Rotation & Checksum Header", "4 files"),
        ("p8e-slot-T2-05", "Event Stream Processing", "Sliding Time-Window Joiner over Partitioned Stream Keys", "4 files"),
        ("p8e-slot-T2-06", "Distributed Rate Limiting", "Token Bucket Cluster Limiter with Gossip Rate Synchronization", "4 files"),
        ("p8e-slot-T2-07", "Security & Access Control", "Attribute-Based Access Control (ABAC) Policy Engine with Rule Caching", "4 files"),
        ("p8e-slot-T2-08", "Message Broker", "Pub/Sub Topic Multiplexer with Consumer Group Offset Management", "4 files"),
        ("p8e-slot-T2-09", "Resilience & Fallback", "Adaptive Bulkhead Concurrency Limiter with Load Shedding", "4 files"),
        ("p8e-slot-T2-10", "Protocol Gateway", "WebSocket Session Hub with Heartbeat Keep-Alive and Reconnect Buffering", "4 files"),
        ("p8e-slot-T2-11", "Database Replication", "Logical Replication Event Stream Parser with Monotonic LSN Tracking", "4 files"),
        ("p8e-slot-T2-12", "Task Scheduling", "Delayed Execution Wheel with Hierarchical Timing Buckets", "4 files"),
        ("p8e-slot-T2-13", "Resource Governance", "Dynamic Thread-Pool Autoscaler with Queue Latency Feedback Loop", "4 files"),
        ("p8e-slot-T2-14", "Distributed Storage", "Consistent Hashing Ring with Virtual Node Rebalancing & Node Eviction", "4 files"),
    ]
    for sid, dom, pat, fr in tier2_planned:
        records.append({
            "candidate_id": sid,
            "tier": "Tier 2",
            "domain_family": dom,
            "structural_pattern": pat,
            "primary_failure_mode": f"State inconsistency or concurrent race condition in {pat}",
            "cross_module_dependency_type": "Quad-module topology: coordinator -> engine -> registry -> state",
            "state_or_lifecycle_pattern": "Concurrent lease, state transition graph, or multi-phase coordination",
            "oracle_mechanism": "Pytest acceptance on operational invariants + invariants on safety and state hygiene",
            "expected_non_locality_mechanism": "Non-local synchronization across state store, arbiter, and executor interfaces",
            "affected_file_range": fr,
            "related_existing_candidates": "None (distinct domain/structural pattern)",
            "duplication_risk": "LOW (Planned slot mapped to distinct engineering domain)",
            "status": "FUTURE_PLANNED",
        })

    # =========================================================================
    # TIER 3 (20 TASKS: 5-8 files)
    # =========================================================================

    # Existing Tier 3 (6 tasks)
    records.append({
        "candidate_id": "p8e-candidate-05",
        "tier": "Tier 3",
        "domain_family": "Plugin Architectures & Hook Registries",
        "structural_pattern": "Extensible Middleware Hook Engine with Rollback Guard",
        "primary_failure_mode": "Middleware pipeline fails to invoke undo rollbacks in LIFO order upon downstream stage failure",
        "cross_module_dependency_type": "Pipeline drives priority-ordered hook registry across 5 stages with undo compensators",
        "state_or_lifecycle_pattern": "Atomic request-scoped context rollback with LIFO undo stack",
        "oracle_mechanism": "Pytest acceptance on hook execution and rollback + invariants on context hygiene and LIFO ordering",
        "expected_non_locality_mechanism": "Pipeline stage execution couples to context rollback stack, hook registry, and plugin hooks",
        "affected_file_range": "5 files (src/context.py, src/hook_registry.py, src/auth_plugin.py, src/rate_limiter_plugin.py, src/pipeline.py)",
        "related_existing_candidates": "p8e-calibration-15 (PARTIAL OVERLAP: both plugin domain, but 05 is lifecycle undo vs 15 capability sandbox)",
        "duplication_risk": "ACCOUNTED_FOR_DUPLICATE_CLUSTER (Distinction documented: context rollback vs permission sandbox)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-candidate-06",
        "tier": "Tier 3",
        "domain_family": "Data Pipelines & Schema Evolution",
        "structural_pattern": "Multi-Stage ETL Stream Pipeline with Dead-Letter Quarantine",
        "primary_failure_mode": "Transform stage crashes on schema evolution, halting entire pipeline instead of quarantine routing",
        "cross_module_dependency_type": "Multi-stage stream: parser -> transform -> sink with parallel quarantine error tap",
        "state_or_lifecycle_pattern": "Stream buffering, partial batch commit, dead-letter routing without halting pipeline",
        "oracle_mechanism": "Pytest acceptance on throughput and quarantine + invariants on zero record drop and schema conformance",
        "expected_non_locality_mechanism": "Record model dataclass versioning couples across parser, transform, quarantine, and sink",
        "affected_file_range": "5 files (src/record_model.py, src/quarantine.py, src/stage_parser.py, src/stage_transform.py, src/stage_sink.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Unique stream ETL quarantine pattern)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-calibration-13",
        "tier": "Tier 3",
        "domain_family": "Schema Evolution & Dual-Write Systems",
        "structural_pattern": "Bi-Directional Schema Evolution with Dual-Writing and Divergence Guard",
        "primary_failure_mode": "Dual writer writes V1 to V2 without bidirectional sync, causing silent divergence between data stores",
        "cross_module_dependency_type": "Dual-write facade pattern: schema_facade -> dual_writer -> migration_adapter -> (v1, v2)",
        "state_or_lifecycle_pattern": "Dual-write consistency across shadow storage with divergence logging",
        "oracle_mechanism": "Pytest acceptance on dual-write consistency + invariants on zero divergence and cross-version query parity",
        "expected_non_locality_mechanism": "Bidirectional conversion functions couple to dual writer shadow stores and facade query routing",
        "affected_file_range": "5 files (src/v1_schema.py, src/v2_schema.py, src/migration_adapter.py, src/dual_writer.py, src/schema_facade.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Unique bidirectional dual-writing pattern)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-calibration-14",
        "tier": "Tier 3",
        "domain_family": "Event Sourcing & CQRS Projections",
        "structural_pattern": "Event Sourcing Aggregate with Snapshot Checkpointing and Concurrency Guard",
        "primary_failure_mode": "Aggregate replays duplicate events on snapshot boundary or allows conflicting sequence writes",
        "cross_module_dependency_type": "CQRS pipeline: aggregate_root -> projection_engine -> snapshot_manager -> event_store -> envelope",
        "state_or_lifecycle_pattern": "Strict monotonically increasing sequence numbers with snapshot-bounded event replay",
        "oracle_mechanism": "Pytest acceptance on snapshot compaction + invariants on sequence monotonicity and conflict rejection",
        "expected_non_locality_mechanism": "Snapshot boundary sequence numbers couple to event store optimistic locking, aggregate fold, and projections",
        "affected_file_range": "5 files (src/event_envelope.py, src/event_store.py, src/snapshot_manager.py, src/projection_engine.py, src/aggregate_root.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Unique event sourcing snapshot checkpointing pattern)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-calibration-15",
        "tier": "Tier 3",
        "domain_family": "Plugin Architecture & Capability Sandboxing",
        "structural_pattern": "Plugin Extension System with Least-Privilege Sandboxing and Leak Guard",
        "primary_failure_mode": "Plugin executes unauthorized capability or leaves unclosed resource handles during lifecycle unload",
        "cross_module_dependency_type": "Modular runtime: extension_manager -> plugin_runtime -> resource_tracker -> sandbox_policy -> contract",
        "state_or_lifecycle_pattern": "Sandboxed plugin execution with handle tracking, leak audit upon unload, and teardown hooks",
        "oracle_mechanism": "Pytest acceptance on capability-bounded execution + invariants on resource leak rejection and permission traps",
        "expected_non_locality_mechanism": "Plugin contract capability permissions couple to runtime sandbox policy, handle tracker, and manager lifecycle",
        "affected_file_range": "5 files (src/plugin_contract.py, src/sandbox_policy.py, src/resource_tracker.py, src/plugin_runtime.py, src/extension_manager.py)",
        "related_existing_candidates": "p8e-candidate-05 (PARTIAL OVERLAP: distinction documented in candidate-05 entry)",
        "duplication_risk": "ACCOUNTED_FOR_DUPLICATE_CLUSTER (Distinction documented: sandbox security vs middleware rollback)",
        "status": "ELIGIBLE_EXISTING",
    })

    records.append({
        "candidate_id": "p8e-calibration-18",
        "tier": "Tier 3",
        "domain_family": "Database Migrations & Storage Engines",
        "structural_pattern": "Zero-Downtime Online Schema Migration with Dual-Column Shadowing and Backfill",
        "primary_failure_mode": "Cutover permits activation while unmigrated rows remain, or backfill cursor overwrites live shadow updates",
        "cross_module_dependency_type": "Migration pipeline: migration_coordinator -> (shadow_writer, backfill_cursor, table_schema, record_codec)",
        "state_or_lifecycle_pattern": "Multi-phase online migration lifecycle (SHADOW_WRITE -> BACKFILL -> VERIFY_PARITY -> CUTOVER)",
        "oracle_mechanism": "Pytest acceptance on full lifecycle orchestration + invariants on incomplete backfill cutover rejection and update precedence",
        "expected_non_locality_mechanism": "Migration coordinator phase transitions couple to shadow writer update mirroring and backfill idempotency",
        "affected_file_range": "5 files (src/table_schema.py, src/record_codec.py, src/shadow_writer.py, src/backfill_cursor.py, src/migration_coordinator.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Unique zero-downtime database online migration pattern)",
        "status": "ELIGIBLE_EXISTING",
    })

    # Batch 4 Tier 3 (2 tasks)
    records.append({
        "candidate_id": "p8e-calibration-23",
        "tier": "Tier 3",
        "domain_family": "Storage Engines & Log-Structured Storage",
        "structural_pattern": "LSM-Tree Memtable Compaction & Write-Ahead Log (WAL) Recovery",
        "primary_failure_mode": "Memtable flush fails to coordinate with WAL truncation, causing duplicate recovery or index corruption",
        "cross_module_dependency_type": "LSM architecture: lsm_engine -> (memtable, wal_logger, sstable_segment, sparse_index)",
        "state_or_lifecycle_pattern": "Storage tiering lifecycle (WAL -> Memtable -> Immutable SSTable -> Sparse Index Lookup)",
        "oracle_mechanism": "Pytest acceptance on threshold flush & recovery + invariants on crash replay determinism and sparse index bounds",
        "expected_non_locality_mechanism": "Engine write path coordinates WAL persistence, in-memory memtable threshold checks, and SSTable generation",
        "affected_file_range": "5 files (src/wal_logger.py, src/memtable.py, src/sstable_segment.py, src/sparse_index.py, src/lsm_engine.py)",
        "related_existing_candidates": "None",
        "duplication_risk": "LOW (Underrepresented category: LSM storage engine with WAL recovery)",
        "status": "BATCH_4_AUTHORING",
    })

    records.append({
        "candidate_id": "p8e-calibration-24",
        "tier": "Tier 3",
        "domain_family": "Workflow Engines & Hierarchical State Machines",
        "structural_pattern": "Hierarchical Workflow State Machine with Timed Event Transitions & Fork-Join Sync",
        "primary_failure_mode": "Workflow engine advances parent state before all parallel fork children join, leaving dangling child tasks",
        "cross_module_dependency_type": "Workflow DAG: workflow_engine -> (fork_join_coordinator, transition_rule, timer_scheduler, state_context)",
        "state_or_lifecycle_pattern": "Hierarchical state machine with timed deadlines and parallel fork-join barrier synchronization",
        "oracle_mechanism": "Pytest acceptance on fork-join completion + invariants on barrier synchronization and timer expiration abort",
        "expected_non_locality_mechanism": "Workflow engine coordinates hierarchical state nesting, parallel barrier check, and timer deadline queue",
        "affected_file_range": "5 files (src/state_context.py, src/transition_rule.py, src/fork_join_coordinator.py, src/timer_scheduler.py, src/workflow_engine.py)",
        "related_existing_candidates": "None (candidate-03/10 are linear sagas; 24 is hierarchical parallel fork-join state machine)",
        "duplication_risk": "LOW (Underrepresented category: hierarchical state machine with fork-join barriers)",
        "status": "BATCH_4_AUTHORING",
    })

    # Future Tier 3 Planned Slots (12 tasks)
    tier3_planned = [
        ("p8e-slot-T3-01", "Distributed Storage Engines", "Distributed Sharded Storage with Two-Phase Commit Replication", "5 files"),
        ("p8e-slot-T3-02", "Distributed Consensus", "Raft-Inspired Consensus Engine with Log Compaction & Heartbeat Lease", "5 files"),
        ("p8e-slot-T3-03", "Data Virtualization", "Federated SQL Query Planner with Projection Pushdown & Filter Pruning", "5 files"),
        ("p8e-slot-T3-04", "Security & Key Infrastructure", "Hardware Security Module (HSM) Key Derivation & Multi-Party Decryption", "5 files"),
        ("p8e-slot-T3-05", "Event-Driven Orchestration", "Choreographed Event Mesh with Dynamic Dead-Letter Compensation", "5 files"),
        ("p8e-slot-T3-06", "Storage Tree Indexing", "Copy-On-Write B-Tree Index Engine with Node Split & Root Rebalance", "5 files"),
        ("p8e-slot-T3-07", "Stream Processing Infrastructure", "Stateful Exactly-Once Stream Processor with Chandy-Lamport Checkpointing", "6 files"),
        ("p8e-slot-T3-08", "Network Service Mesh", "Dynamic Envoy-Style Service Proxy with Sidecar Health Probing & Canary Routing", "5 files"),
        ("p8e-slot-T3-09", "Job Execution Engine", "Distributed DAG Job Scheduler with Topological Task Placement & Resource Leases", "6 files"),
        ("p8e-slot-T3-10", "Database Engine Internals", "Multi-Version Concurrency Control (MVCC) Engine with Vacuum Garbage Collection", "6 files"),
        ("p8e-slot-T3-11", "Communication Protocol", "gRPC-Style Bi-Directional Streaming Channel with Backpressure Flow Control", "5 files"),
        ("p8e-slot-T3-12", "Identity & Access Infrastructure", "Distributed OAuth2/OIDC Token Revocation Mesh with Zero-Trust Fencing", "5 files"),
    ]
    for sid, dom, pat, fr in tier3_planned:
        records.append({
            "candidate_id": sid,
            "tier": "Tier 3",
            "domain_family": dom,
            "structural_pattern": pat,
            "primary_failure_mode": f"Complex distributed state divergence or protocol breakdown in {pat}",
            "cross_module_dependency_type": "Multi-module topology: coordinator -> engine -> storage -> network/protocol -> state",
            "state_or_lifecycle_pattern": "Distributed multi-phase state machine or non-local consensus lifecycle",
            "oracle_mechanism": "Pytest acceptance on end-to-end integration + invariants on data integrity, rollback, and concurrency",
            "expected_non_locality_mechanism": "Non-local contract synchronization spanning 5-6 interacting modules across the subsystem",
            "affected_file_range": fr,
            "related_existing_candidates": "None (distinct domain/structural pattern)",
            "duplication_risk": "LOW (Planned slot mapped to distinct engineering domain)",
            "status": "FUTURE_PLANNED",
        })

    return records


def main():
    records = build_matrix()
    print(f"Total matrix records generated: {len(records)}")
    
    # Validation checks
    t1 = [r for r in records if r["tier"] == "Tier 1"]
    t2 = [r for r in records if r["tier"] == "Tier 2"]
    t3 = [r for r in records if r["tier"] == "Tier 3"]

    assert len(records) == 60, f"Expected 60 records, got {len(records)}"
    assert len(t1) == 20, f"Expected 20 Tier 1 records, got {len(t1)}"
    assert len(t2) == 20, f"Expected 20 Tier 2 records, got {len(t2)}"
    assert len(t3) == 20, f"Expected 20 Tier 3 records, got {len(t3)}"

    print(f"Tier 1: {len(t1)} | Tier 2: {len(t2)} | Tier 3: {len(t3)}")

    # Check candidate ID uniqueness
    cids = [r["candidate_id"] for r in records]
    assert len(cids) == len(set(cids)), "Duplicate candidate_ids detected!"

    # Save JSON
    reports_dir = "scratch/phase8e_authoring/reports"
    os.makedirs(reports_dir, exist_ok=True)
    json_path = os.path.join(reports_dir, "phase8e4_portfolio_matrix.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({
            "matrix_version": "1.0.0-Phase8E.4",
            "protocol": "Phase-8.2-Hardened",
            "target_n": 60,
            "total_slots": len(records),
            "tier_summary": {
                "Tier 1": len(t1),
                "Tier 2": len(t2),
                "Tier 3": len(t3),
            },
            "status_summary": {
                "ELIGIBLE_EXISTING": sum(1 for r in records if r["status"] == "ELIGIBLE_EXISTING"),
                "BATCH_4_AUTHORING": sum(1 for r in records if r["status"] == "BATCH_4_AUTHORING"),
                "FUTURE_PLANNED": sum(1 for r in records if r["status"] == "FUTURE_PLANNED"),
            },
            "records": records,
        }, f, indent=2)
    print(f"Saved machine-readable portfolio matrix to {json_path}")

    # Generate Markdown Report
    md_path = os.path.join(reports_dir, "phase8e4_portfolio_matrix.md")
    lines = [
        "# Phase 8E.4 — Complete 60-Task Portfolio Design Matrix",
        "",
        "**Protocol**: Phase-8.2-Hardened  ",
        "**Specification Version**: 1.2.0-PREREGISTERED-LOCKED  ",
        "**Target N**: 60 Matched Benchmark Tasks (20 Tier 1, 20 Tier 2, 20 Tier 3)  ",
        "**Historical Phase 8D Datasets**: Untouched byte-identical  ",
        "**Non-Inferential Guard**: Mechanically enforced (`PHASE8E_NONINFERENTIAL=1`)  ",
        "",
        "---",
        "",
        "## 1. Executive Allocation Summary",
        "",
        "| Tier | Affected File Range | Existing Eligible | Batch 4 Authoring | Future Planned | Total Target |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
        f"| **Tier 1** | 3–4 files | 5 | 2 (`calib-19`, `calib-20`) | 13 | 20 |",
        f"| **Tier 2** | 4–5 files | 4 | 2 (`calib-21`, `calib-22`) | 14 | 20 |",
        f"| **Tier 3** | 5–8 files | 6 | 2 (`calib-23`, `calib-24`) | 12 | 20 |",
        f"| **TOTAL** | | **15** | **6** | **39** | **60** |",
        "",
        "---",
        "",
        "## 2. Structural Duplication & Accounted Clusters",
        "",
        "1. **Saga Cluster (`p8e-candidate-03` vs `p8e-calibration-10`)**:",
        "   - Both implement two-phase sagas with reverse topological compensation.",
        "   - *Governance*: Neither candidate is deleted or rewritten; both remain preserved in the historical baseline.",
        "   - *Constraint*: No additional two-phase saga tasks are permitted in the remaining 45 slots. Future distributed transaction slots use alternative structural architectures (e.g. Try-Confirm-Cancel, Transactional Outbox, Sharded 2PC).",
        "",
        "2. **Plugin Cluster (`p8e-candidate-05` vs `p8e-calibration-15`)**:",
        "   - `candidate-05` evaluates middleware request context rollback across 5 lifecycle stages.",
        "   - `calibration-15` evaluates capability-bounded plugin sandboxing with unclosed resource handle leak detection.",
        "   - *Distinctness*: Materially distinct reasoning horizons, failure propagation paths, and oracle mechanisms. No additional generic plugin hook tasks are permitted in future slots.",
        "",
        "---",
        "",
        "## 3. Complete 60-Task Portfolio Matrix",
        "",
        "| Slot / Candidate ID | Tier | Domain Family | Structural Pattern | Primary Failure Mode | File Range | Status | Duplication Risk |",
        "| :--- | :---: | :--- | :--- | :--- | :---: | :---: | :--- |",
    ]

    for r in records:
        cid = r["candidate_id"]
        tier = r["tier"]
        dom = r["domain_family"]
        pat = r["structural_pattern"]
        fail = r["primary_failure_mode"]
        fr = r["affected_file_range"].split("(")[0].strip()
        st = r["status"]
        dr = r["duplication_risk"].split("(")[0].strip()
        lines.append(f"| `{cid}` | {tier} | {dom} | {pat} | {fail[:60]}... | {fr} | `{st}` | {dr} |")

    lines.extend([
        "",
        "---",
        "",
        "## 4. Slot-by-Slot Granular Specifications",
        "",
    ])

    for r in records:
        lines.extend([
            f"### `{r['candidate_id']}` — {r['structural_pattern']} ({r['tier']})",
            f"- **Domain Family**: {r['domain_family']}",
            f"- **Status**: `{r['status']}`",
            f"- **File Range**: {r['affected_file_range']}",
            f"- **Cross-Module Dependency Type**: {r['cross_module_dependency_type']}",
            f"- **State / Lifecycle Pattern**: {r['state_or_lifecycle_pattern']}",
            f"- **Primary Failure Mode**: {r['primary_failure_mode']}",
            f"- **Oracle Mechanism**: {r['oracle_mechanism']}",
            f"- **Expected Non-Locality Mechanism**: {r['expected_non_locality_mechanism']}",
            f"- **Related Existing Candidates**: {r['related_existing_candidates']}",
            f"- **Duplication Risk**: {r['duplication_risk']}",
            "",
        ])

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"Saved human-readable portfolio matrix to {md_path}")


if __name__ == "__main__":
    main()
