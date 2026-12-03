# Phase 8E.6 — Forensic Review: Candidate p8e-calibration-25

## Case Identification

- **Candidate ID**: `p8e-calibration-25`
- **Title**: Length-Prefixed Binary Frame Decoder with CRC-16 and Stream Chunk Reassembly
- **Tier**: Tier 1 | **Stage**: Phase 8E.5 Calibration Batch 5
- **Gate of Rejection**: `GATE_10 (Hermetic Reproducibility)`
- **Reported Rejection Reason**: `Hermetic Reproducibility (GATE_10): Reconstructed workspace did not deterministically match expected verification outcomes`

---

## Forensic Findings

- Gate 1 (Oracle Solvability on direct package) PASSED: exit code 0, 4/4 tests passed in 0.15s (duration 5.37s).
- Gate 2 (Initial Defect) PASSED: exit code 2 (collection error: test_invariants.py failed to import FrameCorruptionError from initial frame_decoder.py, while test_acceptance.py failed with exit code 1).
- Gate 7 (Intervention Audit) PASSED: all 3 single-file interventions failed (non-locality confirmed).
- Gate 10 during Batch 5 run: reconstructed_oracle_passed evaluated to False, causing Gate 10 FAIL.
- Subsequent standalone check and double-cycle reproducibility audit: reconstructed_oracle_passed evaluated to True (exit code 0) across both Cycle 1 and Cycle 2.
- Root Cause Analysis of the Gate 10 runner failure: The Gate 10 implementation in engine.py only recorded booleans into evidence without capturing stdout, stderr, or exit code. In a 1134-second multi-process batch execution on Windows, transient file-system locks or subprocess timing in temporary directory creation could have caused the verification command to fail.
- Classification: Although procedural evidence points toward QUALIFICATION_INFRASTRUCTURE_FAILURE (transient subprocess verification issue during long batch), the available Gate-10 evidence is insufficient to distinguish the competing explanations.

---

## Forensic Classification

**Classification**: **`UNRESOLVED (Evidence Insufficient — Subprocess Trace Uncaptured in Gate 10 Evidence Schema)`**

### Detailed Evaluation of Possible Hypotheses:
1. *TASK_CONSTRUCTION_FAILURE*: **Refuted**. Reference solution passes 100% of acceptance and invariant tests with legal byte representations.
2. *ORACLE_FAILURE*: **Refuted**. Oracle tests correctly evaluate frame unpacking, CRC-16 checks, and stream reassembly without syntax or runtime bugs.
3. *REFERENCE_SOLUTION_FAILURE*: **Refuted**. Reference solution passes in 0.15s with exit code 0.
4. *REPRODUCIBILITY_INFRASTRUCTURE_FAILURE*: **Partially Supported**. Standalone double-cycle verification confirms deterministic reproduction.
5. *QUALIFICATION_INFRASTRUCTURE_FAILURE*: **Strongly Indicated**. In `engine.py`, Gate 10 only stored booleans (`reconstructed_oracle_passed: false`) without logging subprocess `stderr` or `exit_code`. Transient Windows file-system locking during the 1134-second batch runner is the most probable explanation.
6. *UNRESOLVED*: **Adopted per Strict Protocol Standards**. Because the uncaptured subprocess trace prevents 100% mathematical proof, the finding is formally categorized as `UNRESOLVED` with strong indication of infrastructure failure.

---

## Governance Action

**Decision**: Preserve p8e-calibration-25 as REJECTED. Do NOT repair, modify, or resurrect. Maintain full audit transparency.
