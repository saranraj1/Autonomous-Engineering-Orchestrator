# Phase 8D Experiment Validity Audit

**Audit Status**: COMPLETE  
**Experimental Validity Classification**: **`INVALID — COMMON PIPELINE FAILURE`** (and **`INVALID — CONDITION IMPLEMENTATION FAILURE`**)  
**Phase 8E Authorization Status**: **`NOT AUTHORIZED`**  

---

## 1. Primary Research Question Resolution
> *"Did Phase 8D actually measure differences between Conditions A, B, and C, or did a common failure mechanism collapse all three arms to 0% completion?"*

**Authoritative Finding**:  
**Phase 8D did NOT measure true differences between multi-agent and single-agent architectures.** A common pipeline failure in role response extraction and code writing collapsed all three conditions to 0% completion. Furthermore, Condition A failed baseline parity with the frozen Phase 7.5 single-agent pipeline.

---

## 2. Forensic Audit Findings & Evidence

### 2.1 Raw Data Forensics
- **45 / 45 runs (100%)** experienced `SyntaxError` during verification import due to markdown and preamble text written directly into target files.
- The model generated valid code inside markdown blocks (e.g. ````python ... ````), but the regex and `json.loads` extraction in `roles.py` failed to strip the conversational text before writing to disk.

### 2.2 Task Corpus & Verification Audit
- Deterministic oracle testing confirmed that **15/15 tasks (100%)** are completely satisfiable and pass their pytest verification suites cleanly.
- Task corpus validity: **VALID & SATISFIABLE**.

### 2.3 Condition A Baseline Parity
- **Phase 7.5 Single-Agent Baseline**: Multi-turn autonomous agent with interactive tool calling (`EDIT_FILE`, `CREATE_FILE`, `RUN_COMMAND`) executed via `SingleTaskLoop`.
- **Phase 8D Condition A**: Single-turn JSON text extraction via `ImplementerAgent` + `DiagnosticRepairAgent`.
- **Parity Finding**: `CONDITION_A_BASELINE_PARITY = FAIL`. Condition A was an unvalidated single-turn mock rather than the Phase 7.5 baseline.

### 2.4 INT-5 Repair Audit
- The repair prompt received the pytest traceback, but because the repair agent also used the defective JSON text extraction fallback, it wrote markdown text over the file again, failing the single repair attempt ($K_{\max}=1$).

---

## 3. Recomputed Resource Accounting & Parity Checks

| Metric | Condition A (Control) | Condition B (Specialized) | Condition C (Minimal) | Parity Status |
| :--- | :---: | :---: | :---: | :---: |
| **Total Invocations** | 30 (2.0/task) | 60 (4.0/task) | 45 (3.0/task) | VERIFIED |
| **Mean Tokens** | 924.9 | 1,978.1 | 1,278.8 | VERIFIED |
| **Total Spend (USD)** | $0.0885 | $0.1644 | $0.1097 | VERIFIED (Cost Sum == Reported) |
| **Token Sum Parity** | 100% | 100% | 100% | VERIFIED (Tokens Sum == Reported) |

---

## 4. Experiment Validity Classification

The Phase 8D pilot is classified as:

### **`INVALID — COMMON PIPELINE FAILURE`**
*(with secondary classification: `INVALID — CONDITION IMPLEMENTATION FAILURE` for Condition A)*

### Rationale:
1. The 0% completion rate was the artifact of a shared code-extraction/file-writing defect rather than model inadequacy or multi-agent structural limitations.
2. The control condition (Condition A) failed architectural parity with the Phase 7.5 reference baseline.
3. The McNemar exact $p = 1.0000$ and $b=0, c=0$ outcomes contain zero discriminatory information regarding multi-agent versus single-agent architecture.

---

## 5. Corrective Action Plan for Next Pilot
Before any future experimental runs are authorized:
1. **Unify Execution Engine**: Implementer agent in all conditions must use the proven multi-turn agent tool-calling loop (or robust AST-based markdown code extractors with strict fence stripping) rather than fragile single-turn JSON prompts.
2. **Restore Condition A Parity**: Ensure Condition A executes identical single-agent logic as Phase 7.5 (`SingleTaskLoop` with $K_{\max}=1$ INT-5 repair).
3. **Pre-Flight Extraction Smoke Tests**: Verify that code extractors strip 100% of markdown fences, backticks, and conversational preambles prior to writing to disk.

---

## 6. Directive Compliance & Next Steps
- **PHASE 8D VALIDITY = INVALID — COMMON PIPELINE FAILURE**
- **PHASE 8E = NOT AUTHORIZED**
- No further live inference or $N=30/60$ executions will occur without explicit operator approval.
