# Phase 7.5 INT-5 Controlled Production Integration
# Autonomous Engineering Orchestrator

---

## 1. Executive Verdict & Architectural Overview

Bounded Closed-Loop Diagnostic Recovery (**INT-5**) is integrated into the production control plane as a strictly bounded, fail-closed, opt-in recovery mechanism.

```text
================================================================================
INT-5 PRODUCTION INTEGRATION SUMMARY
================================================================================
Feature / Invariant:     Bounded Closed-Loop Diagnostic Recovery (INT5_K_MAX = 1)
Activation Boundary:     INT5_RECOVERY_ENABLED (AEO_INT5_RECOVERY_ENABLED / opt-in)
Eligible Failure Class:  CLASS_A_REPAIRABLE exclusively
Ineligible Classes:      CLASS_B_CORRUPTED, CLASS_C_SECURITY, CLASS_D_INFRASTRUCTURE, UNKNOWN
Hard Retry Limit:        K_MAX = 1 (Maximum 1 repair invocation per task; non-bypassable)
Budget Boundary:         Enforced via BudgetGuard prior to repair dispatch
Verification Authority:  Independent subprocess VerificationEngine
Human Intervention:      Zero (0.0%) during autonomous recovery
Statistical Provenance:  Promising (McNemar Exact p = 0.2500 two-sided, p = 0.1250 one-sided)
Observed Cohort Delta:   +20.00 percentage points (93.33% Treatment vs 73.33% Control on N=15 pairs)
Phase 8 Status:          PHASE 8 CONDITIONALLY READY
================================================================================
```

---

## 2. Recovery State Machine & Architectural Flow

The recovery workflow activates strictly after independent verification detects failure on the initial execution attempt:

```mermaid
flowchart TD
    Init[Task Execution] --> V1[Independent Verification 1]
    V1 -->|PASS| C1[Task Status: COMPLETED]
    V1 -->|FAIL| Classify[Failure Classifier]
    
    Classify -->|Security / Infra / Unknown / B| Abort1[Fail-Closed: ABORT / ESCALATED]
    Classify -->|CLASS_A_REPAIRABLE| CheckLimit{Repair Count < K_MAX & Budget OK?}
    
    CheckLimit -->|No| Abort2[Fail-Closed: Task FAILED]
    CheckLimit -->|Yes| Extract[Extract Redacted Traceback & Assertion Diff]
    
    Extract --> Prompt[Synthesize Minimal Repair Prompt]
    Prompt --> Exec[Execute 1 Model Repair Invocation]
    Exec --> V2[Independent Verification 2]
    
    V2 -->|PASS| C2[Task Status: COMPLETED (is_recovered=True)]
    V2 -->|FAIL| Abort3[Task Status: FAILED (UNRESOLVED)]
```

---

## 3. Core Architectural Invariants

### 3.1 Non-Bypassable $K_{\max} = 1$ Limit
- Hardcoded constant `INT5_K_MAX = 1` in `src/diagnostics/models.py`.
- No model response, prompt text, or malformed diagnostic can request or trigger more than 1 repair attempt.
- Process restart cannot reset retry count because prior repair attempts are queried directly from persisted failure and task records in SQLite.

### 3.2 Strict Failure Classification Precedence
Recovery is permitted **exclusively** when deterministic classification produces `CLASS_A_REPAIRABLE`.
- `CLASS_C_SECURITY`: Sandbox breaches, directory escapes, and credential access fail closed immediately and escalate to `RemediationStatus.ESCALATED`.
- `CLASS_D_INFRASTRUCTURE`: Transient rate limits or network issues do not trigger code repair.
- `UNKNOWN`: Unparseable or non-zero exit codes without test assertions fail closed to `RemediationStatus.UNRESOLVED`.

### 3.3 Minimal Diagnostic Extraction & Secret Redaction
- No prompt bloat: Only failing test names, exact pytest assertion diffs, suspect files, and redacted stack traces are passed.
- All extracted strings pass through `SecretRedactor.redact()` to ensure API keys or tokens in tracebacks are never fed back to models.

### 3.4 BudgetGuard Confinement
- Prior to dispatching a repair model invocation, the task's project budget is evaluated.
- If attempts or cost limits are exhausted, the repair is aborted immediately with `RemediationStatus.UNRESOLVED`.

### 3.5 Independent Verification Authority
- Repair success is judged exclusively by subprocess execution (`VerificationEngine`), never by model self-assessment.

---

## 4. Telemetry & Provenance Accounting

The intelligence and persistence subsystems record granular provenance:
- `first_pass_success: bool`
- `is_recovered: bool`
- `repair_attempt_count: int` (strictly $\le 1$)
- `final_success: bool`
- Invocations track `metric_origin = MetricOrigin.ESTIMATED` for token usage and `DERIVED_FROM_ESTIMATED_USAGE` for cost calculations.

---

## 5. Economic & Latency Tradeoffs

- **Cost Impact**:
  - Tasks completing on first pass incur **zero overhead** ($0.001809 USD mean).
  - Failing tasks triggering repair incur an additional generation cost ($0.003598 USD incremental, total $0.005398 USD).
  - Cohort average overhead: **+$0.000767 USD per task (+38.38%)**.
- **Latency Impact**:
  - First-pass tasks: **12.83 s** mean.
  - Recovered tasks: **79.79 s** mean (Max: **189.68 s**).
  - Recovery quadruples execution time for failing tasks due to the secondary model inference and verification run, but remains strictly bounded by $K_{\max} = 1$.

---

## 6. Statistical Evidence & Limitations

> [!IMPORTANT]
> INT-5 is promising but not statistically conclusive under the paired two-sided McNemar analysis ($p = 0.2500$, one-sided $p = 0.1250$).
> Observed final-completion improvement was **+20.00 percentage points** in the $N=15$ paired validation cohort ($93.33\%$ Treatment vs $73.33\%$ Control).
> While 3 of 4 repairable failures recovered in Experiment 3 (and 5 of 7 across Experiments 2 and 3), INT-5 is not universally proven for all complex failure topologies.

---

## 7. Production Mode Configuration

INT-5 recovery is governed by `AEO_INT5_RECOVERY_ENABLED`:
- Default: `False` (safe opt-in).
- To enable in autonomous environments: Set `AEO_INT5_RECOVERY_ENABLED=true` or pass `enable_int5_recovery=True` to `build_orchestrator_service()`.

---

## 8. Phase 8 Status

**`PHASE 8: NOT YET ELIGIBLE`**

Phase 8 remains strictly inactive and locked.
