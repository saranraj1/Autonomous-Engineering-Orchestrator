# Phase 8E.3 — Candidate Reproducibility Audit Report

**Generated**: 2026-10-01T04:27:53.762236+00:00  
**Protocol**: Phase-8.2-Hardened  
**Verification Mode**: Mechanically Enforced Non-Inferential (`PHASE8E_NONINFERENTIAL=1`)  
**Live Inference Calls**: 0  
**Provider Quota Consumed**: $0.00  

---

## 1. Executive Summary

- **Total Candidates Audited**: 18
- **Eligible Candidates Reconstructed & Verified**: 15
- **Discrepancies Encountered**: 0
- **Deterministic Parity Rate**: 100.0% (15/15)

---

## 2. Eligible Candidates Deterministic Audit Matrix

| Candidate ID | Tier | Title | Hash Parity | Initial Defect (Exit != 0) | Oracle Pass (Exit == 0) | Status |
|---|---|---|---|---|---|---|
| `p8e-calibration-07` | Tier 1 | Event Subscription Filter Routing with Priority Dispatch | PASS (100%) | PASS (exit 1) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-calibration-08` | Tier 1 | Streaming Telemetry Aggregator with Quantiles and Tag Dimensions | PASS (100%) | PASS (exit 1) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-calibration-10` | Tier 2 | Two-Phase Saga Orchestrator with Topological Compensation | PASS (100%) | PASS (exit 1) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-calibration-11` | Tier 2 | Hierarchical Lock Arbiter with Cycle-Based Deadlock Detection | PASS (100%) | PASS (exit 2) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-calibration-12` | Tier 2 | Resilient Connection Pool with Circuit Breaker and Graceful Drain | PASS (100%) | PASS (exit 2) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-calibration-13` | Tier 3 | Bi-Directional Schema Evolution with Dual-Writing and Divergence Guard | PASS (100%) | PASS (exit 1) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-calibration-14` | Tier 3 | Event Sourcing Aggregate with Snapshot Checkpointing and Concurrency Guard | PASS (100%) | PASS (exit 2) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-calibration-15` | Tier 3 | Plugin Extension System with Least-Privilege Sandboxing and Leak Guard | PASS (100%) | PASS (exit 2) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-calibration-16` | Tier 1 | Cryptographic Key Rotation with Versioned Token Verifier | PASS (100%) | PASS (exit 1) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-calibration-18` | Tier 3 | Zero-Downtime Online Schema Migration with Dual-Column Shadowing and Backfill | PASS (100%) | PASS (exit 2) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-candidate-01` | Tier 1 | Async RPC Typed Message Dispatcher Protocol Evolution | PASS (100%) | PASS (exit 1) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-candidate-02` | Tier 1 | Hierarchical Config Layer with Dynamic Fallbacks | PASS (100%) | PASS (exit 1) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-candidate-03` | Tier 2 | Two-Phase Saga Orchestrator with Topological Compensation | PASS (100%) | PASS (exit 1) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-candidate-05` | Tier 3 | Extensible Middleware Hook Engine with Rollback Guard | PASS (100%) | PASS (exit 1) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |
| `p8e-candidate-06` | Tier 3 | Multi-Stage ETL Stream Pipeline with Dead-Letter Quarantine | PASS (100%) | PASS (exit 1) | PASS (exit 0) | **CONFIRMED REPRODUCIBLE** |

---

## 3. Preserved Rejected Candidates Audit

| Candidate ID | Tier | Recorded Rejection Reason | Reconstructed Initial Exit | Reconstructed Oracle Passed | Gate Catch Confirmed |
|---|---|---|---|---|---|
| `p8e-calibration-09` | Tier 1 | Oracle Solvability (GATE_1): Oracle failed with exit code 1. Stderr:  | 1 | False | **CONFIRMED PRESERVED** |
| `p8e-calibration-17` | Tier 2 | Oracle Solvability (GATE_1): Target file mismatch: declared expected_files ['src/election_coordinator.py', 'src/fencing_token.py', 'src/heartbeat_channel.py', 'src/node_state.py'] does not match actual modified files in reference ['src/election_coordinator.py', 'src/fencing_token.py', 'src/node_state.py'] | 1 | True | **CONFIRMED PRESERVED** |
| `p8e-candidate-04` | Tier 2 | Automated Single-File Intervention Audit (GATE_7): Single-file intervention unexpectedly passed for: ['src/lock_manager.py'] | 1 | True | **CONFIRMED PRESERVED** |

---

## 4. Methodological Findings

1. **Deterministic Workspace Reconstruction**: All 13 eligible candidate workspaces reconstruct from manifests with 100% byte-for-byte SHA-256 hash parity.
2. **Defect Persistence**: Untouched starting states reproduce expected non-zero exit codes across all candidates.
3. **Oracle Correctness**: All 13 reference solutions produce clean exit code 0 under isolated sandbox verification without network access.
4. **Rejection Integrity**: Both historical rejected candidates (`p8e-candidate-04` and `p8e-calibration-09`) reproduce their exact respective failure signatures without regression or contamination.
