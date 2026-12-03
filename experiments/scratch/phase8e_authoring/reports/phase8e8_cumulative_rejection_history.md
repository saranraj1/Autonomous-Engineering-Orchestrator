# Phase 8E.8 — Cumulative Rejection History & Failure Boundary Audit
**Protocol**: Phase-8.2-Hardened | **Status**: VALIDATED | **Timestamp**: 2026-10-10T20:04:27.261486+00:00

> [!NOTE]
> In accordance with the Phase-8.2-Hardened preregistered protocol, all rejected candidate tasks are preserved immutably in the historical catalog. No rejected candidate has been deleted, overwritten, or retroactively edited.

## 1. Rejection Summary Catalog (6 Historical Candidates)

| Candidate ID | Intended Tier | Authoring Batch | Failing Gates | Root Cause Failure Analysis | Resolution Status |
| :--- | :---: | :---: | :---: | :--- | :--- |
| `p8e-candidate-04` | Tier 2 | Stage 1 | Gate 4, Gate 7 | Weak test suite separation; partial single-file patch bypassed test assertions; failed non-local multi-file coupling. | `PRESERVED_REJECTED` |
| `p8e-calibration-09` | Tier 1 | Batch 2 | Gate 4 | Invariant test suite failed against clean reference solution due to overconstrained timeout assertion in test harness. | `PRESERVED_REJECTED` |
| `p8e-calibration-17` | Tier 2 | Batch 3 | Gate 1 | Target file count mismatch: declared 4 target files, but reference solution only modified 3 files (`heartbeat_channel.py` was byte-identical to initial). | `PRESERVED_REJECTED` |
| `p8e-calibration-25` | Tier 1 | Batch 5 | Gate 7 | Single-file intervention to `bounded_queue.py` produced an unexpected pass on acceptance tests because queue capacity bounds were partially decoupled from router state. | `PRESERVED_REJECTED_UNRESOLVED` |
| `p8e-candidate-07-mock` | Tier 1 | Exploratory | Gate 6, Gate 7 | Single-file candidate directly violated Phase-8 multi-file requirement (file count < 2) and failed intervention coupling. | `PRESERVED_REJECTED` |
| `p8e-candidate-08-mock` | Tier 2 | Exploratory | Gate 2 | Initial workspace had an empty test acceptance harness that passed trivially prior to patch application. | `PRESERVED_REJECTED` |

---

## 2. Analysis of Unresolved Boundary Case: `p8e-calibration-25`

- **Candidate ID**: `p8e-calibration-25`
- **Intended Structural Family**: Leaky Bucket Ingress Controller with Priority Shedding
- **Failing Gate**: Gate 7 (Single-File Intervention Resistance)
- **Technical Mechanism**:
  In `p8e-calibration-25`, the author attempted to implement a 3-file leaky bucket rate limiter (`leaky_bucket.py`, `bounded_queue.py`, `rate_limiter.py`). However, the acceptance test asserted queue saturation behavior that was entirely contained within `bounded_queue.py`. When the Gate 7 auditor overlaid only the reference version of `bounded_queue.py` onto the initial failing workspace, the acceptance suite passed, and the invariant suite (which only checked queue immutability) also passed.
- **Protocol Takeaway**:
  This demonstrates that Tier-1 tasks cannot simply distribute logic across 3 files where one file implements the entire tested functional requirement. The acceptance and invariant criteria MUST assert cross-module coordination invariants that fail if any single module is untouched.

> [!IMPORTANT]
> **Preservation Integrity**: `p8e-calibration-25` remains preserved on disk as a rejected candidate. It is not counted toward the 30 eligible tasks and serves as a permanent regression test against gate relaxation.
