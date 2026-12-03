# Phase 8E.6 — Prioritized Tier-1 Authoring Map for Phase 8E.7

## Governance Status

- **Tier-1 Capacity Status**: **`TIER1_CAPACITY_NOT_YET_SUPPORTED`**
- **Target Slots to Fill**: `12` eligible tasks
- **Total Mapped Families**: `15` distinct structural families (providing +3 rejection slack)
- **Rule**: Exactly 1 candidate per structural family (`SINGLE_INSTANCE`). No duplicates.

---

## Prioritized Authoring Queue

| Priority | Family ID | Proposed Task Family | Nearest Existing Candidate | Duplication Risk | Qualification Risk |
| :---: | :--- | :--- | :--- | :---: | :---: |
| 1 | `FAM-02` | **Varint / TLV Binary Serialization Codec with Checksum Guard** | `p8e-calibration-25 (rejected wire framing)` | Low | Low (strictly multi-file coupled) |
| 2 | `FAM-04` | **Dependency Injection Container with Scope Lifecycle Guards** | `p8e-calibration-28 (resource pool)` | Low | Low (strictly multi-file coupled) |
| 3 | `FAM-05` | **Hierarchical Log Redaction Filter & Severity Threshold Cascade** | `p8e-calibration-27 (config resolver)` | Low | Low (strictly multi-file coupled) |
| 4 | `FAM-08` | **HTTP Content Negotiation Matrix with Quality Factor Resolution** | `p8e-calibration-27 (config precedence)` | Low | Low (strictly multi-file coupled) |
| 5 | `FAM-12` | **Reservoir Sampling Stream with Dynamic Replacement Probabilities** | `p8e-calibration-08 (metric aggregator)` | Low | Low (strictly multi-file coupled) |
| 6 | `FAM-13` | **Semantic Version Range Constraint Solver & Conflict Evaluator** | `p8e-candidate-01 (schema evolution)` | Low | Low (strictly multi-file coupled) |
| 7 | `FAM-14` | **Bounded Memory Arena with Chunk Allocation Bitmasks** | `p8e-calibration-28 (leased resource pool)` | Low | Low (strictly multi-file coupled) |
| 8 | `FAM-15` | **Bit-Packed Binary Message Framing with Protocol Flag Envelopes** | `p8e-calibration-25 (rejected wire decoder)` | Low | Low (strictly multi-file coupled) |
| 9 | `FAM-17` | **Cryptographic Hash Chain Authenticator with Merkle Path Verification** | `p8e-calibration-28 (resource pool tokens)` | Low | Low (strictly multi-file coupled) |
| 10 | `FAM-18` | **Bi-Directional Key-Value Map with Injective Inversion Guard** | `p8e-candidate-01 (schema adapter)` | Low | Low (strictly multi-file coupled) |
| 11 | `FAM-09` | **Bounded Work-Stealing Deque with Thief Arbitration** | `p8e-calibration-26 (ring buffer)` | Medium | Low (strictly multi-file coupled) |
| 12 | `FAM-11` | **State Machine Transition Guard with Audit Ledger** | `p8e-calibration-24 (Tier 3 workflow DAG)` | Medium | Low (strictly multi-file coupled) |
| 13 | `FAM-16` | **URL Route Trie Parser with Parameter Extraction & Normalization** | `p8e-calibration-30 (Tier 2 topic tree, 4 files)` | Medium | Low (strictly multi-file coupled) |
| 14 | `FAM-06` | **Task Batch Accumulator with Count/Deadline Dual-Trigger Flush** | `p8e-calibration-26 (ring buffer)` | Medium | Low (strictly multi-file coupled) |
| 15 | `FAM-07` | **In-Memory LRU Cache with Reference Pinning & Eviction Safety Guard** | `p8e-calibration-22 (Tier 2 write-through cache) / p8e-calibration-28 (lease pool)` | Medium | Low (strictly multi-file coupled) |

---

## Detailed Family Specifications for Controlled Authoring

### Queue Position 1: `FAM-02` — Varint / TLV Binary Serialization Codec with Checksum Guard
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-25 (rejected wire framing)`
- **Distinction Mechanism**: Operating on Varint continuation bits (MSB) + TLV tag decoding is distinct from byte-length fixed headers. Must limit to 1 instance to avoid codec redundancy.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Low`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 2: `FAM-04` — Dependency Injection Container with Scope Lifecycle Guards
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-28 (resource pool)`
- **Distinction Mechanism**: DI manages transient vs singleton resolution context and cyclic dependency detection, structurally distinct from temporal leases.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Low`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 3: `FAM-05` — Hierarchical Log Redaction Filter & Severity Threshold Cascade
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-27 (config resolver)`
- **Distinction Mechanism**: Operates on streamed structured log events with pattern masking and log-level threshold propagation, distinct from static config inheritance.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Low`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 4: `FAM-08` — HTTP Content Negotiation Matrix with Quality Factor Resolution
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-27 (config precedence)`
- **Distinction Mechanism**: Quality factor floating-point sorting, wildcard type matching (text/*, */*), and 406 Not Acceptable status decision matrix is distinct from configuration cascading.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Low`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 5: `FAM-12` — Reservoir Sampling Stream with Dynamic Replacement Probabilities
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-08 (metric aggregator)`
- **Distinction Mechanism**: Algorithm R / Algorithm A-Chao maintains fixed sample K over unbounded stream using sequential index probability math, completely distinct from time-bucket quantiles.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Low`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 6: `FAM-13` — Semantic Version Range Constraint Solver & Conflict Evaluator
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-candidate-01 (schema evolution)`
- **Distinction Mechanism**: SemVer 2.0 comparator, caret/tilde range bounds (^1.2.0, ~2.0.0), and dependency compatibility matrix resolution is distinct from data record transcoding.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Low`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 7: `FAM-14` — Bounded Memory Arena with Chunk Allocation Bitmasks
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-28 (leased resource pool)`
- **Distinction Mechanism**: Candidate 28 manages high-level string resource IDs with temporal lease tokens. Memory arena manages byte offsets and chunk allocation bitmasks with no temporal leasing.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Low`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 8: `FAM-15` — Bit-Packed Binary Message Framing with Protocol Flag Envelopes
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-25 (rejected wire decoder)`
- **Distinction Mechanism**: Because candidate 25 was rejected, the portfolio has 0 eligible tasks in binary wire framing. Fixed header bit-packed flags (compression, encryption, priority) offer clean, legal bounds.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Low`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 9: `FAM-17` — Cryptographic Hash Chain Authenticator with Merkle Path Verification
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-28 (resource pool tokens)`
- **Distinction Mechanism**: Binary Merkle tree hashing, audit path sibling verification, and root state commitment is structurally distinct from token lease registries.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Low`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 10: `FAM-18` — Bi-Directional Key-Value Map with Injective Inversion Guard
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-candidate-01 (schema adapter)`
- **Distinction Mechanism**: Bi-directional 1-to-1 map maintaining forward and inverse hash indexes with collision rejection on non-injective puts across 3 files.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Low`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 11: `FAM-09` — Bounded Work-Stealing Deque with Thief Arbitration
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-26 (ring buffer)`
- **Distinction Mechanism**: Ring buffer is single producer/consumer FIFO. Work stealing is asymmetric double-ended (LIFO local worker, FIFO thief) with contention arbitration.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Medium`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 12: `FAM-11` — State Machine Transition Guard with Audit Ledger
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-24 (Tier 3 workflow DAG)`
- **Distinction Mechanism**: Tier 3 candidate 24 has 5 files, hierarchical composite paths, fork-join barriers, and timer events. This Tier 1 task has 3 files, flat FSM edge lookup, synchronous guard evaluation, and audit logging.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Medium`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 13: `FAM-16` — URL Route Trie Parser with Parameter Extraction & Normalization
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-30 (Tier 2 topic tree, 4 files)`
- **Distinction Mechanism**: Tier 2 candidate 30 has 4 files, MQTT-style wildcards (+/#), and dead-letter queue spillover. This Tier 1 task has 3 files, HTTP path parameter extraction (/users/:id/posts/:post_id), and path trailing slash normalization.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Medium`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 14: `FAM-06` — Task Batch Accumulator with Count/Deadline Dual-Trigger Flush
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-26 (ring buffer)`
- **Distinction Mechanism**: Must avoid ring buffer mechanics; must focus on dual-trigger (batch size count OR elapsed temporal deadline) atomic batch dispatch.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Medium`
- **Rejection Risk Category**: `LOW_TO_MODERATE`

### Queue Position 15: `FAM-07` — In-Memory LRU Cache with Reference Pinning & Eviction Safety Guard
- **Tier**: Tier 1 (3 affected files, 3 relevant modules)
- **Nearest Existing Candidate**: `p8e-calibration-22 (Tier 2 write-through cache) / p8e-calibration-28 (lease pool)`
- **Distinction Mechanism**: Tier 2 candidate 22 focuses on single-flight stampede mutex and write-through store; candidate 28 on temporal leases. This task strictly targets in-memory caller reference count pinning during LRU eviction.
- **Target Files Count**: `3` files
- **Oracle Structure**: `test_acceptance.py (functional protocol/lifecycle) + test_invariants.py (boundary/rejection isolation)`
- **Duplication Risk**: `Medium`
- **Rejection Risk Category**: `LOW_TO_MODERATE`
