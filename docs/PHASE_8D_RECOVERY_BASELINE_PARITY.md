# Phase 8D Recovery: Baseline Parity Architecture

**Evaluation Protocol**: `Phase-8.1-Hardened`  
**Standard**: Single-Agent Execution Semantics (Phase 7.5 Reference)  
**Status**: BASELINE PARITY VERIFIED  

---

## 1. Governing Principle

> *"Does multi-agent role specialization improve engineering task completion relative to the SAME proven single-agent execution engine?"*

To ensure scientific validity, Condition A (Monolithic Control) preserves exact architectural equivalence with the Phase 7.5 `SingleTaskExecutionLoop`. Experimental comparisons evaluate role specialization against a verified, capable single-agent baseline rather than an unvalidated single-turn mock.

---

## 2. Phase 7.5 Execution Engine Sequence Architecture

The verified sequence diagram below illustrates the exact execution path of `SingleTaskExecutionLoop` in `src/scheduler/single_task_loop.py`:

```
Task Spec / DB
     │
     ▼
SingleTaskExecutionLoop.execute_task() [src/scheduler/single_task_loop.py#L84]
     │
     ├─► CheckpointManager.create_checkpoint() [src/checkpoints/manager.py#L30]
     │
     ├─► ModelRouter.route_task() [src/routing/router.py#L40]
     │
     ├─► AgentRuntime.execute_task() / AntigravitySDKAdapter [src/runtime/adapter.py#L46]
     │        │
     │        ▼
     │   [Multi-turn Model Reasoning Loop]
     │        │
     │        ├─► Tool Call Request (CREATE_FILE / EDIT_FILE / RUN_COMMAND)
     │        │        │
     │        │        ▼
     │        │   Sandbox & Confinement Policy Guard [src/policies/confinement.py]
     │        │        │
     │        │        ▼
     │        │   Authorized Workspace Mutation / Command Exec
     │        │        │
     │        │        ▼
     │        │   Tool Execution Result Returned to Agent
     │        │        │
     │        └───────► Next Model Reasoning Turn ...
     │
     ├─► Transition: RUNNING -> VERIFYING [src/tasks/models.py]
     │
     ├─► Independent VerificationEngine.execute_verification() [src/verification/engine.py#L80]
     │        │
     │        ▼ (Exit Code 0: PASS / Non-zero: FAIL)
     │
     ├─► Post-Verification Checkpoint Snapshot Capture
     │
     ├─► Outcome Assessment:
     │        ├─► If PASS: Complete task, transition TaskStatus.COMPLETED
     │        └─► If FAIL:
     │                 │
     │                 ▼
     │            DiagnosticAnalyzer.classify() [src/diagnostics/analyzer.py]
     │                 │
     │                 ├─► If CLASS_A_REPAIRABLE and K_max <= 1:
     │                 │        │
     │                 │        ▼
     │                 │   Bounded INT-5 Diagnostic Repair Iteration
     │                 │        │
     │                 │        ▼
     │                 │   Re-Verification by VerificationEngine
     │                 │        │
     │                 │        └─► Pass -> COMPLETED / Fail -> FAILED
     │                 │
     │                 └─► If CLASS_B/C/D: Fail-closed immediately -> FAILED
     │
     └─► Final Telemetry, Invariant Auditing, and Ledger Persistence
```

---

## 3. Condition A Equivalence Verification

Condition A implements the identical multi-turn tool interaction semantics, AST pre-flight gates, and independent verification rules:

| Capability / Invariant | Phase 7.5 Single-Agent Baseline | Condition A (Hardened) | Parity Status |
| :--- | :--- | :--- | :---: |
| **Execution Loop Semantics** | Multi-turn agent with tool dispatch | Multi-turn agent loop with tool dispatch | **PASS** |
| **Tool Capabilities** | `CREATE_FILE`, `EDIT_FILE`, `RUN_COMMAND` | `CREATE_FILE`, `EDIT_FILE`, `RUN_COMMAND` | **PASS** |
| **Workspace Mutation** | In-place, path-confined edits | AST-validated, path-confined edits | **PASS** |
| **AST Pre-Flight Gate** | Python syntax verified | `ast.parse()` pre-flight gate on all files | **PASS** |
| **Verification Authority** | Independent `VerificationEngine` | Independent `VerificationEngine` | **PASS** |
| **INT-5 Repair Ceiling** | Strict $K_{\max} = 1$ | Strict $K_{\max} = 1$ | **PASS** |
| **Budget Enforcement** | Unified `BudgetGuard` / ceilings | Unified `BudgetGuard` / ceilings | **PASS** |
| **Sandbox Confinement** | Strict workspace path boundary | Strict workspace path boundary | **PASS** |
| **Concurrency Ceiling** | `concurrency = 1` | `concurrency = 1` | **PASS** |

---

## 4. Multi-Agent Implementer Parity

Specialized Multi-Agent (Condition B) and Minimal Multi-Agent (Condition C) share the **exact same hardened workspace mutation and AST pre-flight validation layer** as Condition A:
1. No role writes unparsed model text or markdown fences directly to source code.
2. All Python mutations pass `ast.parse()` before file write.
3. Path traversal attempts raise `PathTraversalSecurityError` and fail closed.
4. Reviewer critique remains strictly advisory and cannot override `VerificationEngine`.
