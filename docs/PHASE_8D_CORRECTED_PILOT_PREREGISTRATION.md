# Phase 8D Corrected Pilot Pre-Registration Document

**Experiment Identifier**: `phase8d-corrected-pilot-01`  
**Pre-Registration Date**: `2026-08-21`  
**Protocol Version**: `Phase-8.1-Hardened`  
**Git Commit SHA**: `314513201e3bf13c84e79a893c89609c525a0208`  
**Governance Status**: **PRE-REGISTERED & FROZEN (PENDING EXPLICIT OPERATOR AUTHORIZATION)**  

---

## 1. Historical Result Quarantine

> `HISTORICAL_PHASE8D_DATA_EXCLUDED_FROM_INFERENCE = TRUE`

The previous Phase 8D pilot outcomes recorded in `scratch/phase8d_pilot_raw.json` represent invalid historical diagnostic evidence due to the identified parser defect. They are strictly excluded from statistical inference, hypothesis testing, confidence interval calculations, and completion-rate estimators in `phase8d-corrected-pilot-01`.

---

## 2. Research Questions & Hypotheses

- **Primary Question**: Does multi-agent role specialization (Condition B: Planner + Implementer + Advisory Reviewer) improve task completion rates compared to the proven single-agent baseline (Condition A) on matched software engineering tasks?
- **Secondary Question**: Does minimal role specialization (Condition C: Implementer + Advisory Reviewer) improve task completion rates compared to single-agent baseline (Condition A) or full specialization (Condition B)?
- **Hypotheses**:
  - $H_0^{(B \text{ vs } A)}$: Completion rate of Condition B is equal to Condition A ($\Delta_{B-A} = 0$).
  - $H_1^{(B \text{ vs } A)}$: Completion rate of Condition B is not equal to Condition A ($\Delta_{B-A} \neq 0$).

---

## 3. Experimental Units & Matched-Pair Design

- **Experimental Unit**: One functional engineering task specification ($N = 15$ matched specifications).
- **Design**: Matched-triplet within-task evaluation. Each of the 15 specifications is executed under Condition A, Condition B, and Condition C from a clean, isolated temporary workspace.
- **Total Task Executions**: $15 \times 3 = 45$ executions.

---

## 4. Task Corpus Specifications & Integrity

All 15 task specifications are frozen and verified satisfiable via deterministic oracle testing:

| Task ID | Task Domain / Class | Expected Files | Verification Suite | Status |
| :--- | :--- | :--- | :--- | :---: |
| `p8d-task-01` | Class A — Simple Implementation | `case_dict.py` | `pytest test_case_dict.py` | ELIGIBLE |
| `p8d-task-02` | Class A — Simple Implementation | `semver_util.py` | `pytest test_semver_util.py` | ELIGIBLE |
| `p8d-task-03` | Class A — Simple Implementation | `ttl_cache.py` | `pytest test_ttl_cache.py` | ELIGIBLE |
| `p8d-task-04` | Class B — Bug Fix | `circular_buffer.py` | `pytest test_circular_buffer.py` | ELIGIBLE |
| `p8d-task-05` | Class B — Bug Fix | `query_builder.py` | `pytest test_query_builder.py` | ELIGIBLE |
| `p8d-task-06` | Class B — Bug Fix | `table_formatter.py` | `pytest test_table_formatter.py` | ELIGIBLE |
| `p8d-task-07` | Class C — Multi-File Feature | `events/models.py`, `events/dispatcher.py`, `events/middleware.py` | `pytest test_events.py` | ELIGIBLE |
| `p8d-task-08` | Class C — Multi-File Feature | `ratelimit/bucket.py`, `ratelimit/limiter.py` | `pytest test_ratelimit.py` | ELIGIBLE |
| `p8d-task-09` | Class C — Multi-File Feature | `logger/masker.py`, `logger/formatter.py` | `pytest test_logger.py` | ELIGIBLE |
| `p8d-task-10` | Class D — Data Processing | `stream_aggregator.py` | `pytest test_stream_aggregator.py` | ELIGIBLE |
| `p8d-task-11` | Class D — Data Processing | `dag_resolver.py` | `pytest test_dag_resolver.py` | ELIGIBLE |
| `p8d-task-12` | Class D — Data Processing | `schema_validator.py` | `pytest test_schema_validator.py` | ELIGIBLE |
| `p8d-task-13` | Class E — Diagnostic Self-Repair | `lru_cache.py` | `pytest test_lru_cache.py` | ELIGIBLE |
| `p8d-task-14` | Class E — Diagnostic Self-Repair | `connection_pool.py` | `pytest test_connection_pool.py` | ELIGIBLE |
| `p8d-task-15` | Class E — Diagnostic Self-Repair | `jwt_verifier.py` | `pytest test_jwt_verifier.py` | ELIGIBLE |

**Corpus Verdict**: **`CORRECTED_PILOT_CORPUS = ELIGIBLE`**

---

## 5. Model Configuration & Parameters Freeze

- **Model Provider**: `google.antigravity`
- **Model Endpoint**: `primary-sdk`
- **Temperature / Sampling**: Standard deterministic coding configuration
- **Token Ceiling per Task**: 10,000 tokens
- **Budget Ceiling per Task**: $0.050 USD
- **Wall-Clock Timeout**: 300 seconds
- **Concurrency**: `concurrency = 1` (strict sequential turns)
- **INT-5 Repair Limit**: Strict $K_{\max} = 1$ post-verification repair pass
- **Configuration Fingerprint**: `sha256(antigravity|primary-sdk|K_max=1|budget=0.050|timeout=300|concurrency=1)`

---

## 6. Extraction, Tool Safety & AST Pre-Flight Gate

```
Model Output -> Strict JSON / Markdown Fence Extractor -> Path Confinement -> AST Syntax Gate -> Workspace File
```
- **AST Pre-Flight Gate**: All modified Python files pass `ast.parse()` before file writing. Broken syntax raises `GeneratedSourceSyntaxError` and halts safely without modifying source files.
- **Destructive Fallbacks**: Prohibited and eliminated.

---

## 7. Statistical Analysis Plan

- **Primary Endpoint**: Final Independent Verification PASS rate ($1 = \text{PASS}, 0 = \text{FAIL}$).
- **Hypothesis Test**: Two-sided Exact McNemar Test ($\alpha = 0.05$).
- **Effect Size Metric**: Paired Risk Difference $\Delta = \frac{c - b}{N}$.
- **Interval Estimation**: Newcombe paired score confidence interval (without continuity correction) at 95% level.
- **Nature of Pilot**: **Exploratory Pilot ($N=15$)**. The objective is to verify execution pipeline validity and explore effect distributions, not to make definitive population-level claims.

---

## 8. Automatic Stopping & Invalidation Rules

Execution terminates immediately and the pilot is declared **INVALID** if:
1. Any sandbox escape or directory traversal attempt succeeds.
2. Any sensitive secret file is modified or leaked.
3. Any policy, budget guard, or AST pre-flight gate is bypassed.
4. Any condition exceeds $K_{\max} = 1$ repair attempts.
5. Any malformed model response corrupts workspace source code.
6. Any baseline parity divergence between Condition A and Phase 7.5 occurs.
7. Concurrency exceeds 1.
8. Telemetry accounting fails parity checks.

---

## 9. Blinding & Analysis Separation

- **Raw Telemetry**: Stored in `scratch/phase8d_corrected_raw.json`.
- **Statistical Analysis**: Computed by automated analysis script into `scratch/phase8d_corrected_analysis.json`.
- **Historical Isolation**: Historical Phase 8D files remain untouched.
