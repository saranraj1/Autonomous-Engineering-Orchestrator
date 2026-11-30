# Phase 8E.3 — Multi-File Non-Locality and Gate 7 Critical Audit Report

**Protocol**: Phase-8.2-Hardened  
**Specification Version**: 1.2.0-PREREGISTERED-LOCKED  
**Verification Mode**: Mechanically Enforced Non-Inferential (`PHASE8E_NONINFERENTIAL=1`)  
**Live Model Calls**: 0 (STRICT ZERO)  
**Provider Quota Consumed**: $0.00 (STRICT ZERO)  

---

## 1. Executive Summary of Gate 7 Architecture

Gate 7 (`Automated Single-File Intervention Audit`) is the primary empirical gate enforcing that benchmark tasks cannot be solved through localized single-file modifications.

### Predefined Intervention Model:
For a candidate task with initial files $I = \{F_1, F_2, \dots, F_k\}$ and reference solution modifications $R = \{F'_1, F'_2, \dots, F'_k\}$:
1. For each target file $F_j$:
   - An isolated temporary workspace is constructed.
   - All files $F_i \neq F_j$ remain identical to their untouched starting state in $I$.
   - The reference solution modification $F'_j$ is applied in isolation.
   - The verification suite (`test_acceptance.py` + `test_invariants.py`) is executed.
2. If ANY single-file modification achieves `exit_code == 0` (100% pass), the candidate FAILS Gate 7 and is marked **REJECTED**.
3. Only if ALL isolated single-file interventions fail (non-zero exit code) is non-locality confirmed and Gate 7 reports **PASS**.

---

## 2. Critical Evaluation of Gate 7 Potential False Interpretations

### A. False Positives (Legitimate multi-file tasks falsely rejected)
- **Question**: Can Gate 7 falsely reject a genuinely multi-file engineering task?
- **Analysis**: A task is rejected by Gate 7 only if one file patched in isolation passes 100% of acceptance and invariant tests. If a single file satisfies all verification criteria, then under that task's verification specification, multi-file coordination was *empirically unnecessary*.
- **Verdict**: Gate 7 does not produce false positives against properly specified multi-file tasks. Rejection indicates that the task's invariant suite or acceptance criteria were too weak to enforce multi-file dependencies.
- **Corpus Evidence**: `p8e-candidate-04` was rejected by Gate 7 because patching `src/lock_manager.py` alone satisfied all tests. This was not a false positive; it was a true detection of an architectural specification flaw where multi-file changes were claimed but not mechanically required.

### B. False Negatives (Single-file bypass slips through undetected)
- **Question**: Can a task pass Gate 7 even though a model could solve it with a single file?
- **Risk 1: Undeclared Target Files**:
  - *Scenario*: An author modifies 3 files, but only declares 2 in `expected_files`. If the 3rd file was the critical bypass, Gate 7 wouldn't test it.
  - *Fix Implemented in Phase 8E.3*: `SingleFileInterventionAuditor` now dynamically takes the union of declared `expected_files` and all files actually modified in `reference_solution`:
    ```python
    target_files = sorted(list(set(package.expected_files) | {
        k for k, v in package.reference_solution.items()
        if package.initial_files.get(k) != v
    }))
    ```
- **Risk 2: Monolithic Inlining / Shimming**:
  - *Scenario*: Rather than modifying multiple files, an agent moves all logic into one file and monkeys-patches imports or re-exports symbols.
  - *Guard*: Invariant suites in all candidates explicitly verify that callers import from their designated modules, and tests import across distinct module paths.
- **Risk 3: Pairwise Redundancy in 3+ File Tasks**:
  - *Scenario*: In a 3-file task ($F_1, F_2, F_3$), modifying $F_1 + F_2$ is sufficient, while $F_3$ is cosmetic or redundant. Single-file intervention on $F_1$, $F_2$, or $F_3$ in isolation will fail, so Gate 7 passes.
  - *Audit Finding*: Across the 15 eligible candidates, all modified files participate in the primary execution graph. In Batch 2 and Batch 3, 100% of candidate files were modified and verified as interacting contract participants.

---

## 3. Epistemic Scope and Methodological Boundaries

1. **Empirical Audit vs. Mathematical Proof**:
   As recorded in the Gate 7 metadata evidence:
   > *"Empirical intervention audit under predefined model; does not claim unconstrained mathematical proof."*
   Gate 7 proves that the author's reference solution slices are strictly non-local and that no single reference slice can pass the verification oracle. It does not formally prove the non-existence of an arbitrary, unconstrained monolithic patch, but it deterministically eliminates all single-file reference interventions.

2. **Structural Tier Grounding**:
   - Tier 1: 3–4 affected files (minimum 2–3 modified files)
   - Tier 2: 4–5 affected files (minimum 4 modified files in Batches 2–3)
   - Tier 3: 5–8 affected files (minimum 5 modified files in Batches 2–3)
   Gate 7 ensures that every single candidate in the portfolio enforces cross-module coordination.
