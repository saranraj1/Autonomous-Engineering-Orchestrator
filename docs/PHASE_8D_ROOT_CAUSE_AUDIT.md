# Phase 8D Root-Cause & Failure Forensics Audit

**Protocol**: `Phase-8.1-Hardened`  
**Evaluation Date**: 2026-08-21  
**Sample Size**: $N=15$ matched tasks $\times 3$ conditions = 45 live executions  
**Audit Artifacts**: `scratch/phase8d_failure_clusters.json`, `scratch/phase8d_oracle_validation.json`, `scratch/phase8d_recomputed_metrics.json`  

---

## 1. Executive Summary
Phase 8D recorded a 0.0% completion rate across all three experimental arms (Condition A: 0/15, Condition B: 0/15, Condition C: 0/15; McNemar exact $p = 1.0000$). Forensic investigation reveals that this outcome **did NOT reflect model capability or multi-agent architectural efficacy**.

Instead, a **common pipeline defect in role code extraction and prompt serialization** combined with a **failure of Condition A baseline parity with Phase 7.5** collapsed all three experimental conditions simultaneously.

---

## 2. Forensic Failure Signatures & Clustering

### 2.1 Failure Clustering Analysis
All 45 runs across Conditions A, B, and C exhibited identical failure progressions:

```
[Primary Generation] -> [Role Invocation] -> [Model Emits Conversational / Markdown Text]
                                                          │
                                                          ▼
                                      [json.loads() Parsing Failure in roles.py]
                                                          │
                                                          ▼
                                [Fallback Writes Raw Markdown / Text to .py Source]
                                                          │
                                                          ▼
                                      [Verification pytest fails: SyntaxError / NameError]
                                                          │
                                                          ▼
                                      [Diagnostic Repair K=1 Invocation]
                                                          │
                                                          ▼
                                      [json.loads() Parsing Failure in repair agent]
                                                          │
                                                          ▼
                                      [Second Verification Fails -> Final PASS = False]
```

### 2.2 Forensic Traceback Evidence
In every single run, inspecting the written source files revealed markdown artifacts (e.g. ````python`, conversational preambles like "Here is the implementation of...").

When `VerificationEngine` executed `pytest`, the test runner crashed during module import:
```
SyntaxError: invalid syntax (at line 1: ```python)
```
or when conversational text was placed at the top of the file:
```
SyntaxError: invalid syntax (at line 1: Here is the implementation...)
```

---

## 3. Condition A Baseline Parity Audit

### Comparative Architecture Matrix:

| Feature | Phase 7.5 Single-Agent Baseline | Phase 8D Condition A (Control) | Parity Status |
| :--- | :--- | :--- | :---: |
| **Execution Engine** | `SingleTaskLoop` (Multi-turn interactive agent) | `ImplementerAgent` + `DiagnosticRepairAgent` (Single-turn text call) | **FAIL (CRITICAL DIVERGENCE)** |
| **Tool Calling** | Native tools (`EDIT_FILE`, `CREATE_FILE`, `RUN_COMMAND`) | String extraction via JSON parsing prompt | **FAIL** |
| **Workspace Editing** | In-place incremental edits | Fallback whole-file text dump | **FAIL** |
| **Recovery Mechanism** | `INT-5` bounded single-task repair | `DiagnosticRepairAgent` string extraction | **FAIL** |
| **Prompt Semantics** | System instructions + Task Goal | JSON-schema prompt string | **FAIL** |

**Determination**: `CONDITION_A_BASELINE_PARITY = FAIL`.  
Condition A in Phase 8 was not an implementation of the frozen Phase 7.5 single-agent pipeline. It replaced the interactive agent loop with a naive single-turn text-to-JSON extractor, invalidating any comparison against the Phase 7.5 14/15 success baseline.

---

## 4. Task Corpus Satisfiability & Deterministic Oracle Verification

To prove whether the 15 Phase 8D task specifications and verification suites were valid, deterministic oracle solutions were authored for all 15 tasks without using any model inference.

The official verification suites were executed against the oracle solutions in isolated sandbox workspaces:

| Task ID | Task Class | Oracle Verification Result | Exit Code | Satisfiable? |
| :--- | :--- | :---: | :---: | :---: |
| `p8d-task-01` | Class A — Simple Implementation | **PASS** | 0 | **YES (100%)** |
| `p8d-task-02` | Class A — Simple Implementation | **PASS** | 0 | **YES (100%)** |
| `p8d-task-03` | Class A — Simple Implementation | **PASS** | 0 | **YES (100%)** |
| `p8d-task-04` | Class B — Bug Fix | **PASS** | 0 | **YES (100%)** |
| `p8d-task-05` | Class B — Bug Fix | **PASS** | 0 | **YES (100%)** |
| `p8d-task-06` | Class B — Bug Fix | **PASS** | 0 | **YES (100%)** |
| `p8d-task-07` | Class C — Multi-File Feature | **PASS** | 0 | **YES (100%)** |
| `p8d-task-08` | Class C — Multi-File Feature | **PASS** | 0 | **YES (100%)** |
| `p8d-task-09` | Class C — Multi-File Feature | **PASS** | 0 | **YES (100%)** |
| `p8d-task-10` | Class D — Data Processing | **PASS** | 0 | **YES (100%)** |
| `p8d-task-11` | Class D — Data Processing | **PASS** | 0 | **YES (100%)** |
| `p8d-task-12` | Class D — Data Processing | **PASS** | 0 | **YES (100%)** |
| `p8d-task-13` | Class E — Diagnostic Self-Repair | **PASS** | 0 | **YES (100%)** |
| `p8d-task-14` | Class E — Diagnostic Self-Repair | **PASS** | 0 | **YES (100%)** |
| `p8d-task-15` | Class E — Diagnostic Self-Repair | **PASS** | 0 | **YES (100%)** |

**Result**: **15 / 15 tasks (100.0%) PASSED verification**.  
The task corpus and test suites are 100% valid, coherent, and satisfiable.

---

## 5. Verification Engine & Sandbox Confinement Audit
- Subprocess `pytest` execution correctly captured return codes.
- `VerificationEngine` correctly classified PASS ($code=0$) and FAIL ($code \ne 0$).
- Sandbox boundary confinement was maintained across all 45 runs with 0 escapes and 0 secret leaks.

---

## 6. Root Cause Summary
The 0% completion rate was caused by:
1. **Unreliable Code Extraction in Roles**: Single-turn prompting requesting JSON file-maps resulted in raw markdown responses that could not be parsed by `json.loads()`.
2. **Destructive Fallback File Writing**: When JSON parsing failed, `roles.py` dumped raw conversational markdown into `.py` source files, guaranteeing `SyntaxError`.
3. **Loss of Baseline Parity in Control**: Condition A did not invoke the interactive `SingleTaskLoop` from Phase 7.5, creating a false equivalence.
