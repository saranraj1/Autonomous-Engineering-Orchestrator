"""Generates Phase 8E.5 Structural Archetype Inventory across all 24 existing candidates.

Audits:
- Stage 1: p8e-candidate-01 to 06
- Batch 2: p8e-calibration-07 to 15
- Batch 3: p8e-calibration-16 to 18
- Batch 4: p8e-calibration-19 to 24

For every existing candidate, extracts and documents:
- candidate_id
- tier
- domain_family
- dependency_topology
- failure_propagation_topology
- state_transition_pattern
- synchronization_mechanism
- recovery_mechanism
- compatibility_mechanism
- oracle_separation_pattern
- primary_non_locality_mechanism
- eligibility_status
"""

import os
import sys
import json
from typing import Any

# Ensure repo root on sys.path
sys.path.insert(0, os.path.abspath("."))

from experiments.scratch.phase8e_authoring.qualification.models import utc_now_iso


ARCHETYPE_DEFINITIONS = {
    "p8e-candidate-01": {
        "dependency_topology": "Linear 3-stage transformation pipeline (ingest -> transform -> export)",
        "failure_propagation_topology": "Forward error cascade intercepted at stage 2 with fallback adapter",
        "state_transition_pattern": "Stateless transform with immutable record envelopes",
        "synchronization_mechanism": "Synchronous method invocation across module boundaries",
        "recovery_mechanism": "Graceful format fallback to legacy schema",
        "compatibility_mechanism": "Schema version negotiation and field alias mapping",
        "oracle_separation_pattern": "Acceptance: transformation accuracy; Invariant: backward compatibility preservation",
        "primary_non_locality_mechanism": "Schema field rename requires synchronized parser and emitter adjustments",
    },
    "p8e-candidate-02": {
        "dependency_topology": "Fan-out 1-to-N event distribution (dispatcher -> filter registry -> subscriber handlers)",
        "failure_propagation_topology": "Subscriber filter exceptions isolated without blocking peer delivery",
        "state_transition_pattern": "Dynamic subscription table registration/unregistration",
        "synchronization_mechanism": "Priority-ordered synchronous sequential dispatch",
        "recovery_mechanism": "Error-catching wrapper preventing subscriber crash cascades",
        "compatibility_mechanism": "Event envelope metadata polymorphism",
        "oracle_separation_pattern": "Acceptance: priority delivery order; Invariant: isolated handler exceptions",
        "primary_non_locality_mechanism": "Priority queue comparator and filter predicate changes coupled across modules",
    },
    "p8e-candidate-03": {
        "dependency_topology": "Two-phase coordinator star topology (coordinator -> participant shards)",
        "failure_propagation_topology": "Participant reject in Phase 1 triggers Phase 2 broadcast abort",
        "state_transition_pattern": "Strict 2PC state machine (INIT -> PREPARED -> COMMITTED / ABORTED)",
        "synchronization_mechanism": "Phase barrier requiring all-participant votes",
        "recovery_mechanism": "Coordinated rollback invoking participant abort handlers",
        "compatibility_mechanism": "Participant interface duck typing",
        "oracle_separation_pattern": "Acceptance: successful commit flow; Invariant: timeout abortion and resource release",
        "primary_non_locality_mechanism": "Coordinator state transition coupled with participant lease release",
    },
    "p8e-candidate-04": {
        "dependency_topology": "Linear pipeline with caching layer",
        "failure_propagation_topology": "Cache miss fallback",
        "state_transition_pattern": "Local dictionary state",
        "synchronization_mechanism": "None",
        "recovery_mechanism": "None",
        "compatibility_mechanism": "None",
        "oracle_separation_pattern": "Flawed: single file bypass",
        "primary_non_locality_mechanism": "REJECTED (Gate 7 single-file bypass vulnerability)",
    },
    "p8e-candidate-05": {
        "dependency_topology": "Hierarchical host-plugin sandbox (manager -> sandbox runtime -> plugin contract)",
        "failure_propagation_topology": "Plugin runtime error caught by sandbox and converted to managed failure",
        "state_transition_pattern": "Transactional checkpointing with rollback to pre-execution snapshot",
        "synchronization_mechanism": "Synchronous isolated execution frame",
        "recovery_mechanism": "State snapshot restoration and capability revocation",
        "compatibility_mechanism": "Plugin ABI version contract validation",
        "oracle_separation_pattern": "Acceptance: valid plugin execution; Invariant: rollback on malicious/crashing plugin",
        "primary_non_locality_mechanism": "Sandbox permission policy coupled with host state rollback journal",
    },
    "p8e-candidate-06": {
        "dependency_topology": "Bi-directional bridge topology (facade -> dual_writer -> v1_store & v2_store)",
        "failure_propagation_topology": "Secondary store write error recorded in divergence log without aborting primary",
        "state_transition_pattern": "Dual-store shadow synchronization state",
        "synchronization_mechanism": "Sequential dual-write with divergence logging",
        "recovery_mechanism": "Reconciliation replay from primary to secondary",
        "compatibility_mechanism": "Bi-directional V1 <-> V2 schema lossless transcoding",
        "oracle_separation_pattern": "Acceptance: dual-write read/write parity; Invariant: zero schema field truncation",
        "primary_non_locality_mechanism": "Schema migration adapter changes propagate to dual writer and facade",
    },
    "p8e-calibration-07": {
        "dependency_topology": "Linear 3-module pipeline (event_schema -> filter_engine -> subscription_router)",
        "failure_propagation_topology": "AttributeError in filter engine drops unparseable events in router",
        "state_transition_pattern": "Subscriber registry priority list ordering",
        "synchronization_mechanism": "Synchronous priority dispatch",
        "recovery_mechanism": "Subscriber unregistration cleanup on disconnect",
        "compatibility_mechanism": "Legacy event field deprecation handling",
        "oracle_separation_pattern": "Acceptance: priority delivery; Invariant: legacy backward compatibility",
        "primary_non_locality_mechanism": "Event attribute extraction coupled with router filter evaluation",
    },
    "p8e-calibration-08": {
        "dependency_topology": "Hierarchical streaming aggregator (collector -> window_bucket -> metric_types)",
        "failure_propagation_topology": "Invalid sample types raise validation error at collection boundary",
        "state_transition_pattern": "Monotonic time window rolling buckets",
        "synchronization_mechanism": "Timestamp-driven window advance and bucket eviction",
        "recovery_mechanism": "Grace period buffer for late-arriving metrics",
        "compatibility_mechanism": "Multidimensional tag map normalization",
        "oracle_separation_pattern": "Acceptance: quantile calculation (p95, p99); Invariant: late-arrival drop boundary",
        "primary_non_locality_mechanism": "Bucket sampling logic coupled with quantile emission contract",
    },
    "p8e-calibration-09": {
        "dependency_topology": "Multi-index cache store (coordinator -> lru_index & cache_entry)",
        "failure_propagation_topology": "Capacity overflow triggers eviction",
        "state_transition_pattern": "Doubly-linked recency order",
        "synchronization_mechanism": "None",
        "recovery_mechanism": "None",
        "compatibility_mechanism": "None",
        "oracle_separation_pattern": "Flawed: oracle failure",
        "primary_non_locality_mechanism": "REJECTED (Gate 1 oracle solvability failure)",
    },
    "p8e-calibration-10": {
        "dependency_topology": "DAG-based saga coordinator (orchestrator -> compensation_journal & task_worker)",
        "failure_propagation_topology": "Task failure in worker propagates to orchestrator to trigger reverse saga rollback",
        "state_transition_pattern": "Explicit lifecycle state machine (PENDING -> RUNNING -> COMPENSATING -> COMPENSATED)",
        "synchronization_mechanism": "Step-by-step dependency DAG execution",
        "recovery_mechanism": "Reverse-topological compensation action dispatch",
        "compatibility_mechanism": "Idempotent compensation step interfaces",
        "oracle_separation_pattern": "Acceptance: forward saga completion; Invariant: reverse undo on step failure",
        "primary_non_locality_mechanism": "Journal logging coupled with worker rollback step execution",
    },
    "p8e-calibration-11": {
        "dependency_topology": "Directed wait-for graph arbiter (arbiter -> resource_graph & lock_grant & detector)",
        "failure_propagation_topology": "Lock contention adds edge; cycle detection raises DeadlockDetectedError",
        "state_transition_pattern": "Active lock grant table and dependency edges",
        "synchronization_mechanism": "Exclusive vs shared lock mode arbitration",
        "recovery_mechanism": "Victim transaction abort and resource release",
        "compatibility_mechanism": "Lock re-entrancy and mode upgrade contracts",
        "oracle_separation_pattern": "Acceptance: mutual exclusion; Invariant: cycle detection victim abort",
        "primary_non_locality_mechanism": "Arbiter lock grant table coupled with cycle detection DFS traversal",
    },
    "p8e-calibration-12": {
        "dependency_topology": "Fault-tolerant connection pool (pool -> circuit_breaker & health_monitor & conn_state)",
        "failure_propagation_topology": "Connection error updates health monitor -> trips circuit breaker to OPEN",
        "state_transition_pattern": "Circuit breaker 3-state machine (CLOSED -> OPEN -> HALF_OPEN) + conn lifecycle",
        "synchronization_mechanism": "Lease acquisition with pool capacity limits",
        "recovery_mechanism": "Reset timeout transitioning OPEN to HALF_OPEN trial canary",
        "compatibility_mechanism": "Generic connection transport interface",
        "oracle_separation_pattern": "Acceptance: pool leasing and reuse; Invariant: circuit breaker tripping and drain",
        "primary_non_locality_mechanism": "Pool acquire logic coupled with circuit breaker trip threshold and health checks",
    },
    "p8e-calibration-13": {
        "dependency_topology": "Schema migration facade (facade -> dual_writer -> migration_adapter -> v1 & v2)",
        "failure_propagation_topology": "Adapter conversion error logged to divergence table",
        "state_transition_pattern": "Dual-store shadow synchronization state",
        "synchronization_mechanism": "Synchronous dual-write with schema conversion",
        "recovery_mechanism": "Fallback read path if new schema lookup misses",
        "compatibility_mechanism": "Full bidirectional V1 <-> V2 schema transcoding",
        "oracle_separation_pattern": "Acceptance: bidirectional CRUD; Invariant: zero data loss on legacy record conversion",
        "primary_non_locality_mechanism": "Adapter mapping changes require synchronized updates in dual writer and facade",
    },
    "p8e-calibration-14": {
        "dependency_topology": "CQRS Event sourcing aggregate (projection_engine -> event_store & snapshot_manager & aggregate)",
        "failure_propagation_topology": "Sequence collision raises OptimisticConcurrencyError; aggregate validates domain invariants",
        "state_transition_pattern": "Monotonic sequence append-only log with periodic snapshot compaction",
        "synchronization_mechanism": "Optimistic concurrency check on event append",
        "recovery_mechanism": "Snapshot baseline restore + incremental forward event replay",
        "compatibility_mechanism": "Event envelope versioning",
        "oracle_separation_pattern": "Acceptance: projection query state; Invariant: optimistic concurrency rejection",
        "primary_non_locality_mechanism": "Event store sequence verification coupled with aggregate replay logic",
    },
    "p8e-calibration-15": {
        "dependency_topology": "Least-privilege sandbox architecture (extension_manager -> runtime -> sandbox_policy & tracker)",
        "failure_propagation_topology": "Permission violation raises SecurityViolationError; unclosed handles detected on unload",
        "state_transition_pattern": "Plugin lifecycle (DISCOVERED -> VALIDATED -> LOADED -> UNLOADED)",
        "synchronization_mechanism": "Capability-checked synchronous execution dispatch",
        "recovery_mechanism": "Forced resource cleanup and handle revocation on plugin unload",
        "compatibility_mechanism": "Capability bitmask permission set contract",
        "oracle_separation_pattern": "Acceptance: valid plugin invocation; Invariant: leak detection and quota enforcement",
        "primary_non_locality_mechanism": "Policy capability check coupled with runtime resource handle tracking",
    },
    "p8e-calibration-16": {
        "dependency_topology": "Token bucket rate limiter (limiter -> bucket_storage & time_window)",
        "failure_propagation_topology": "Token exhaustion returns RateLimitExceeded with calculated retry-after",
        "state_transition_pattern": "Continuous token replenishment with burst reservoir limits",
        "synchronization_mechanism": "Timestamp-sliding token math",
        "recovery_mechanism": "Automatic capacity replenishment upon elapsed time",
        "compatibility_mechanism": "Standard HTTP rate limit decision envelope",
        "oracle_separation_pattern": "Acceptance: steady-state traffic allowance; Invariant: burst throttling and retry-after",
        "primary_non_locality_mechanism": "Token replenishment math coupled with decision facade response headers",
    },
    "p8e-calibration-17": {
        "dependency_topology": "Heartbeat clustering subsystem",
        "failure_propagation_topology": "Missed heartbeat triggers failover",
        "state_transition_pattern": "Node health state machine",
        "synchronization_mechanism": "None",
        "recovery_mechanism": "None",
        "compatibility_mechanism": "None",
        "oracle_separation_pattern": "Flawed: declared vs modified target file mismatch",
        "primary_non_locality_mechanism": "REJECTED (Gate 1 target file mismatch)",
    },
    "p8e-calibration-18": {
        "dependency_topology": "Distributed leased lock manager (lock_manager -> fencing_token_generator & lease_registry)",
        "failure_propagation_topology": "Expired lease access rejected with StaleEpochError",
        "state_transition_pattern": "Monotonic fencing token counter with lease expiration timestamps",
        "synchronization_mechanism": "Epoch fencing token barrier",
        "recovery_mechanism": "Automatic lease reclamation upon TTL expiration",
        "compatibility_mechanism": "Fencing token client validation contract",
        "oracle_separation_pattern": "Acceptance: mutual exclusion; Invariant: stale epoch rejection by downstream storage",
        "primary_non_locality_mechanism": "Fencing token generation coupled with lease registry timeout renewal",
    },
    "p8e-calibration-19": {
        "dependency_topology": "Binary wire protocol decoder",
        "failure_propagation_topology": "Corrupted CRC-32 raises FrameCorruptionError",
        "state_transition_pattern": "Buffer accumulation state",
        "synchronization_mechanism": "None",
        "recovery_mechanism": "None",
        "compatibility_mechanism": "None",
        "oracle_separation_pattern": "Flawed: integer overflow in invariant test",
        "primary_non_locality_mechanism": "REJECTED (Gate 1 wire-format integer overflow in oracle test)",
    },
    "p8e-calibration-20": {
        "dependency_topology": "Sliding window rate limiter with burst",
        "failure_propagation_topology": "Throttle on burst exhaustion",
        "state_transition_pattern": "Timestamp list pruning",
        "synchronization_mechanism": "None",
        "recovery_mechanism": "None",
        "compatibility_mechanism": "None",
        "oracle_separation_pattern": "Flawed: initial code passed acceptance criteria",
        "primary_non_locality_mechanism": "REJECTED (Gate 2 permissive initial stub passing acceptance test)",
    },
    "p8e-calibration-21": {
        "dependency_topology": "Priority queue scheduler (queue_dispatcher -> priority_heap & retry_backoff & task_envelope)",
        "failure_propagation_topology": "Task execution failure triggers exponential retry backoff; exhausted tasks routed to dead-letter",
        "state_transition_pattern": "Task lifecycle state machine (PENDING -> RUNNING -> DEAD_LETTER)",
        "synchronization_mechanism": "Priority heap ordering with scheduled execution timestamp barrier",
        "recovery_mechanism": "Exponential backoff rescheduling and dead-letter quarantine",
        "compatibility_mechanism": "Task envelope metadata contract",
        "oracle_separation_pattern": "Acceptance: priority ordering and backoff delay; Invariant: dead-letter isolation",
        "primary_non_locality_mechanism": "Task failure count coupled with backoff delay equation and priority heap comparator",
    },
    "p8e-calibration-22": {
        "dependency_topology": "Write-through cache coordinator (cache_facade -> stampede_guard & storage_backend & cache_entry)",
        "failure_propagation_topology": "Backend read failure propagates to caller; concurrent identical keys collapsed",
        "state_transition_pattern": "In-memory cache entry TTL lifecycle",
        "synchronization_mechanism": "Single-flight callable mutex deduplicating concurrent backend fetches",
        "recovery_mechanism": "Write-through persistence guaranteeing zero cache-store divergence",
        "compatibility_mechanism": "Standard key-value storage backend interface",
        "oracle_separation_pattern": "Acceptance: read hit avoiding backend fetch and write-through persistence; Invariant: TTL expiration",
        "primary_non_locality_mechanism": "Single-flight suppressor coupled with TTL expiration predicate and backend sync",
    },
    "p8e-calibration-23": {
        "dependency_topology": "LSM-Tree storage engine (lsm_engine -> memtable & wal_logger & sstable_segment & sparse_index)",
        "failure_propagation_topology": "Corrupted WAL record detected via CRC checksum; missing keys cascade from memtable to SSTables",
        "state_transition_pattern": "Size-tiered threshold state machine (active memtable -> immutable SSTable segment)",
        "synchronization_mechanism": "Append-only WAL write-ahead barrier before memory mutation",
        "recovery_mechanism": "Deterministic crash recovery replaying uncommitted mutations from WAL",
        "compatibility_mechanism": "Sorted string table binary block format with sparse index",
        "oracle_separation_pattern": "Acceptance: threshold flush and point queries; Invariant: crash recovery parity and monotonic key ordering",
        "primary_non_locality_mechanism": "Memtable size threshold trigger coupled with immutable SSTable indexing and WAL truncation",
    },
    "p8e-calibration-24": {
        "dependency_topology": "Hierarchical workflow DAG (workflow_engine -> fork_join & transition_rule & timer_scheduler & context)",
        "failure_propagation_topology": "Premature join barrier attempt raises WorkflowTransitionError; guard failure halts transition",
        "state_transition_pattern": "Hierarchical state path (ROOT/PARENT/CHILD) with timeout transition rules",
        "synchronization_mechanism": "Fork-join all-branch barrier completion synchronization",
        "recovery_mechanism": "Deadline timer expiration fallback to timeout state",
        "compatibility_mechanism": "Context predicate evaluation contract",
        "oracle_separation_pattern": "Acceptance: sequential and parallel barrier flow; Invariant: premature join rejection and guard blocking",
        "primary_non_locality_mechanism": "Branch completion tracking coupled with engine join barrier transition and timer deadlines",
    },
}


def build_inventory():
    reports_dir = "scratch/phase8e_authoring/reports"
    candidates_dir = "scratch/phase8e_authoring/candidates"
    os.makedirs(reports_dir, exist_ok=True)

    # Load candidate specs
    inventory_items = []
    eligible_count = 0
    rejected_count = 0

    for cid, arch in sorted(ARCHETYPE_DEFINITIONS.items()):
        c_path = os.path.join(candidates_dir, cid)
        spec_path = os.path.join(c_path, "task_spec.json")
        diff_path = os.path.join(c_path, "difficulty_record.json")

        if os.path.exists(spec_path):
            with open(spec_path, "r", encoding="utf-8") as f:
                spec = json.load(f)
        else:
            spec = {"title": "Unknown", "tier": "Unknown", "domain_family": "Unknown"}

        if os.path.exists(diff_path):
            with open(diff_path, "r", encoding="utf-8") as f:
                diff = json.load(f)
        else:
            diff = {}

        is_rejected = "REJECTED" in arch["primary_non_locality_mechanism"]
        if is_rejected:
            rejected_count += 1
            status = "REJECTED"
        else:
            eligible_count += 1
            status = "ELIGIBLE"

        item = {
            "candidate_id": cid,
            "title": spec.get("title"),
            "tier": diff.get("tier", spec.get("tier")),
            "domain_family": diff.get("domain_family", spec.get("domain_family")),
            "status": status,
            "dependency_topology": arch["dependency_topology"],
            "failure_propagation_topology": arch["failure_propagation_topology"],
            "state_transition_pattern": arch["state_transition_pattern"],
            "synchronization_mechanism": arch["synchronization_mechanism"],
            "recovery_mechanism": arch["recovery_mechanism"],
            "compatibility_mechanism": arch["compatibility_mechanism"],
            "oracle_separation_pattern": arch["oracle_separation_pattern"],
            "primary_non_locality_mechanism": arch["primary_non_locality_mechanism"],
        }
        inventory_items.append(item)

    payload = {
        "inventory_version": "1.0.0-Phase8E.5",
        "timestamp": utc_now_iso(),
        "total_audited": len(inventory_items),
        "total_eligible": eligible_count,
        "total_rejected": rejected_count,
        "eligible_by_tier": {
            "Tier 1": sum(1 for x in inventory_items if x["status"] == "ELIGIBLE" and x["tier"] == "Tier 1"),
            "Tier 2": sum(1 for x in inventory_items if x["status"] == "ELIGIBLE" and x["tier"] == "Tier 2"),
            "Tier 3": sum(1 for x in inventory_items if x["status"] == "ELIGIBLE" and x["tier"] == "Tier 3"),
        },
        "archetypes": inventory_items,
    }

    out_json = os.path.join(reports_dir, "phase8e5_archetype_inventory.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    print(f"Saved archetype inventory JSON to {out_json}")

    # Generate Markdown
    md_lines = [
        "# Phase 8E.5 — Structural Archetype Inventory (24 Existing Candidates)",
        "",
        "## Executive Summary",
        "",
        f"- **Inventory Timestamp**: `{payload['timestamp']}`",
        f"- **Total Candidates Audited**: `{payload['total_audited']}`",
        f"- **Eligible Candidates**: `{payload['total_eligible']}` (Tier 1: {payload['eligible_by_tier']['Tier 1']}, Tier 2: {payload['eligible_by_tier']['Tier 2']}, Tier 3: {payload['eligible_by_tier']['Tier 3']})",
        f"- **Rejected Candidates**: `{payload['total_rejected']}` (Preserved with failure signatures)",
        "",
        "---",
        "",
        "## Archetype Dimension Matrix",
        "",
        "| Candidate ID | Tier | Status | Dependency Topology | State Transition Pattern | Synchronization | Recovery Mechanism |",
        "| :--- | :---: | :---: | :--- | :--- | :--- | :--- |",
    ]

    for item in inventory_items:
        status_str = f"**{item['status']}**" if item['status'] == "ELIGIBLE" else f"*{item['status']}*"
        md_lines.append(
            f"| `{item['candidate_id']}` | {item['tier']} | {status_str} | "
            f"{item['dependency_topology'][:35]}... | {item['state_transition_pattern'][:30]}... | "
            f"{item['synchronization_mechanism'][:25]}... | {item['recovery_mechanism'][:25]}... |"
        )

    md_lines.extend([
        "",
        "---",
        "",
        "## Detailed Structural Archetype Profiles",
        "",
    ])

    for item in inventory_items:
        md_lines.extend([
            f"### `{item['candidate_id']}` — {item['title']}",
            f"- **Tier**: {item['tier']} | **Status**: {item['status']} | **Domain Family**: {item['domain_family']}",
            f"- **Dependency Topology**: {item['dependency_topology']}",
            f"- **Failure Propagation**: {item['failure_propagation_topology']}",
            f"- **State Transition Pattern**: {item['state_transition_pattern']}",
            f"- **Synchronization Mechanism**: {item['synchronization_mechanism']}",
            f"- **Recovery Mechanism**: {item['recovery_mechanism']}",
            f"- **Compatibility Mechanism**: {item['compatibility_mechanism']}",
            f"- **Oracle Separation**: {item['oracle_separation_pattern']}",
            f"- **Non-Locality Mechanism**: {item['primary_non_locality_mechanism']}",
            "",
        ])

    out_md = os.path.join(reports_dir, "phase8e5_archetype_inventory.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines))
    print(f"Saved archetype inventory Markdown to {out_md}")


if __name__ == "__main__":
    build_inventory()
