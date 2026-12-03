# Phase 8D Corrected Pilot Forensic Audit

**Audit Date**: `2026-08-22`  
**Experiment Identifier**: `phase8d-corrected-pilot-01`  
**Protocol Version**: `Phase-8.1-Hardened`  
**Authoritative Raw Evidence**: `scratch/phase8d_corrected_raw.json` (45 execution records)  
**Recomputed Evidence**: `scratch/phase8d_corrected_recomputed_metrics.json`  
**Audit Classification**: **`INVALID — PROVIDER OUTAGE & RUNNER FAIL-FAST DEFECT`**  

---

## 1. Executive Forensic Summary

A line-by-line inspection of the 45 execution records ($15 \text{ tasks} \times 3 \text{ conditions} = 135 \text{ total model invocations}$) reveals that the corrected pilot encountered an **upstream provider weekly quota exhaustion (HTTP 429)** that disabled model reasoning across 82.2% of invocations.

| Dimension | Forensic Audit Finding | Evaluation |
| :--- | :--- | :---: |
| **Harness & Safety Execution** | All AST syntax gates, path confinement, and budget guards operated with 100% integrity. Zero workspace corruption. | **PASS (TRUSTWORTHY)** |
| **Provider Availability** | Live endpoint failed with `HTTP 429: weekly usage limit reached` (111 / 135 invocations received 0 output tokens). | **FAIL (UNAVAILABLE)** |
| **Experimental Validity** | No scientifically usable evidence regarding multi-agent vs single-agent architectural performance was generated. | **INVALID** |
| **Statistical Analysis** | Recomputation corrected cell notation ($d=15$ Both Fail); contingency numbers confirmed. | **AUDITED & RECOMPUTED** |

---

## 2. Invocation-Level Breakdown

Of the 135 total role invocations recorded across the 45 executions:
- **Total Invocations**: 135 (45 Implementer, 45 Diagnostic Repair, 15 Planner, 30 Reviewer)
- **Successful Invocations with Model Output**: **24 / 135 (17.8%)** (limited to initial turns of tasks 1–3)
- **Zero-Output / Rate-Limited Invocations (HTTP 429)**: **111 / 135 (82.2%)** (tasks 4–15 across all three conditions)

```
[Invocations 1-24 (Tasks 1-3)] ──► Model generated output (prompted artifact writes / incomplete code)
                                         │
[Invocations 25-135 (Tasks 4-15)] ──► HTTP 429: "weekly usage limit reached" -> 0 Output Tokens Returned
```

---

## 3. Distinction of System Validity Layers

1. **Engineering & Harness Layer (`src/benchmarking/multi_agent/`)**: **VALID & TRUSTWORTHY**.
   - When the model returned empty strings or rate-limit errors, the hardened `roles.py` parser caught the condition, rejected empty source writes, and failed closed safely.
   - AST pre-flight gates prevented invalid code from entering the workspace.
2. **Provider Availability Layer (`google.antigravity` / upstream Ollama)**: **INVALID**.
   - Weekly usage quota exhaustion caused HTTP 429 rejection on 111 invocations.
3. **Experimental Validity Layer**: **INVALID**.
   - Because inference was absent for 12 of the 15 task specifications across all conditions, the 0/15 completion outcome is an artifact of provider outage, not architectural inability.
4. **Statistical Validity Layer**: **NON-INFORMATIVE**.
   - With 0 discordant pairs ($b=0, c=0$), $p=1.0000$ and $\Delta=0.0\%$, the statistical tests reflect uniform provider absence.

---

## 4. Runner Defect: Missing Infrastructure Fail-Fast Policy

The forensic audit identifies a critical design limitation in `scratch/execute_phase8d_corrected_pilot.py`:
- When an upstream provider returns persistent infrastructure errors (such as HTTP 429 Quota Exhaustion), the runner allowed all subsequent tasks and conditions to continue execution.
- Furthermore, failed runs were categorized by default as `CLASS_A_REPAIRABLE` rather than `CLASS_D_INFRASTRUCTURE_FAILURE`.

---

## 5. Mandatory Corrective Requirements Before Next Authorization

Before any future live benchmark is authorized:
1. **Pre-Flight Quota & Health Gate**: A live 1-token non-experimental ping must verify provider quota availability before starting.
2. **Fail-Fast on HTTP 429**: If an HTTP 429 or persistent connection error occurs, the runner must immediately halt the suite with `INFRASTRUCTURE_PROVIDER_UNAVAILABLE`.
3. **Failure Classification Accuracy**: Distinguish infrastructure failures (`CLASS_D`) from task implementation failures (`CLASS_A`).
4. **Preserve Corpus & Historical Data**: Retain the 15-task corpus and frozen historical archives.
