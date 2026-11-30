# Phase 8E.3 — Oracle and Reference Solution Hardening Audit

**Protocol**: Phase-8.2-Hardened  
**Specification Version**: 1.2.0-PREREGISTERED-LOCKED  
**Verification Mode**: Mechanically Enforced Non-Inferential (`PHASE8E_NONINFERENTIAL=1`)  
**Live Inference Calls**: 0  
**Provider Quota Consumed**: $0.00  

---

## 1. Context and Motivation

In Phase 8E Stage 2 and Batch 3, empirical evaluation of candidate tasks revealed three concrete, distinct failure modes in the authoring and validation pipeline:

1. **Candidate 09 (Eviction Invariant Violation)**: The author-provided reference solution for a write-behind cache evicted valid cache entries upon encountering oversized inputs. Invariant test `test_item_larger_than_capacity_is_rejected_without_evicting_all` detected this defect, causing Gate 1 to fail with exit code 1.
2. **Candidate 04 (Acceptance Criteria Trivially Met Initially)**: In the untouched starting workspace, `test_acceptance.py` passed with exit code 0; only `test_invariants.py` failed. Because Gate 2 previously checked only the combined verification command (`pytest tests/test_acceptance.py tests/test_invariants.py`), Gate 2 reported `PASS` even though the primary functional acceptance requirement was never genuinely broken or unmet.
3. **Candidate 17 (Target File Declaration Mismatch)**: The candidate task package declared 4 `expected_files` (`src/election_coordinator.py`, `src/fencing_token.py`, `src/heartbeat_channel.py`, `src/node_state.py`), but the author's reference solution modified only 3 files (`src/heartbeat_channel.py` was byte-identical between initial and reference). Previously, this discrepancy was not caught at Gate 1, allowing mismatched target file declarations into Gate 7.

---

## 2. Uncovered Failure Modes and Implemented Hardening

To eliminate these blind spots without weakening any existing qualification gates or changing preregistered thresholds, two deterministic checks were implemented directly in `QualificationEngine` and `SingleFileInterventionAuditor`:

### Check A: Target File Declaration Consistency Enforcement (Gate 1)
- **Uncovered Failure Mode**: An author declares target files that the reference solution never modifies, or the reference solution modifies files outside the declared target set. This distorts the non-locality intervention audit (Gate 7) because untouched files are either needlessly intervened upon or modified files are omitted from isolated intervention testing.
- **Implementation**:
  ```python
  modified_in_ref = {
      k for k, v in package.reference_solution.items()
      if package.initial_files.get(k) != v
  }
  declared_expected = set(package.expected_files)
  if declared_expected != modified_in_ref:
      return GateResult(
          gate_id="GATE_1",
          gate_name="Oracle Solvability",
          status=GateStatus.FAIL,
          error_message=f"Target file mismatch: declared expected_files {sorted(list(declared_expected))} does not match actual modified files in reference {sorted(list(modified_in_ref))}",
      )
  ```
- **Empirical Validation**:
  - Successfully rejected `p8e-calibration-17` due to undeclared static file `src/heartbeat_channel.py`.
  - Verified by dedicated unit test `test_gate1_rejects_target_file_mismatch` in `tests/test_phase8e3_oracle_hardening.py` (PASS).

### Check B: Mandatory Initial Acceptance Defect Enforcement (Gate 2)
- **Uncovered Failure Mode**: An author creates a task where the requested feature is already implemented in the initial code, and only invariant tests fail. In an engineering benchmark, an agent could satisfy the task without performing the intended multi-file functional coordination.
- **Implementation**:
  In addition to the combined verification command failing, Gate 2 now executes `test_acceptance.py` specifically:
  ```python
  v_spec_acc = VerificationSpec(
      name="gate2_acceptance_defect",
      commands=("python -m pytest tests/test_acceptance.py",),
      working_directory=".",
      timeout_seconds=timeout_seconds,
  )
  v_res_acc = await self.verif_engine.execute_verification(
      task_id=f"{package.task_id}_initial_acc",
      spec=v_spec_acc,
      workspace_boundary=tmp_ws,
  )
  if v_res_acc.passed or acc_exit == 0:
      return GateResult(
          gate_id="GATE_2",
          gate_name="Documented Initial Defect",
          status=GateStatus.FAIL,
          error_message="Untouched starting state passed 100% of acceptance tests (intended functional requirement must fail initially)",
      )
  ```
- **Empirical Validation**:
  - Catches tasks exhibiting candidate 04's symptom (`Acc=0`, `Inv=1`) directly at Gate 2.
  - Verified by dedicated unit test `test_gate2_rejects_task_whose_acceptance_tests_already_pass` in `tests/test_phase8e3_oracle_hardening.py` (PASS).

### Check C: Cross-Suite Process Isolation Verification
- **Uncovered Failure Mode**: Cross-suite state leakage (e.g., global module singletons, registered callbacks) allowing reference solutions to pass when test files run together, but fail if executed independently.
- **Audit Findings**:
  - All 15 eligible candidates were evaluated under independent pytest process executions for `test_acceptance.py` and `test_invariants.py`.
  - 100% of eligible candidates achieved `Acc=0` and `Inv=0` under strict isolation.
  - Zero cross-suite test leakage was detected across the portfolio.

---

## 3. Dedicated Test Evidence

Regression suite results for oracle and non-locality hardening:
- `tests/test_phase8e3_oracle_hardening.py`: 2/2 passed in 12.32s
- Full qualification regression suite: 19/19 passed in 39.86s
- Live model inference calls: 0
- Provider quota consumed: $0.00
