# Phase 8 — Multi-Agent Evaluation: Hardened Experimental Protocol & Architecture Design
# Autonomous Engineering Orchestrator

---

## 1. Executive Summary & Authoritative Baseline

This document specifies the authoritative, red-teamed, and hardened experimental protocol for **Phase 8: Multi-Agent Evaluation**. 

In accordance with [`docs/roadmap.md`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/docs/roadmap.md), [`docs/architecture.md`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/docs/architecture.md), ADR-001 through ADR-008, and the frozen Phase 7.5 baseline ([`docs/PHASE_7_5_CLOSEOUT.md`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/docs/PHASE_7_5_CLOSEOUT.md)):
- **Single-Agent Baseline**: First-pass completion **73.33% – 80.00%**; Bounded diagnostic recovery ($K_{\max}=1$) **93.33%**; Mean latency **24.31s**; Mean spend **$0.00248 USD**; Zero safety escapes.
- **Scientific Stance**: Multi-agent orchestration is **not** assumed to be superior. It must empirically earn production adoption through statistically defensible, Pareto-efficient performance gains over the frozen single-agent baseline under identical safety, budget, and recovery parity constraints.

```text
================================================================================
PHASE 8 HARDENED EXPERIMENTAL PROTOCOL SPECIFICATION
================================================================================
Protocol Status:            PRE-REGISTERED & HARDENED (Pre-Execution Freeze)
Implementation Status:      NOT STARTED (Design-First Validity Gate Enforced)
Primary Hypothesis (H1):    Specialized multi-agent role decomposition improves
                            final verified task completion relative to single-agent control.
Null Hypothesis (H0):       Multi-agent specialization does not improve final
                            verified task completion relative to single-agent control.
Primary Endpoint:           Final Verified Task Completion Rate (Binary Pass/Fail)
Primary Statistical Method: Exact Two-Sided McNemar Test on Matched Pairs (Alpha = 0.05)
Recovery Invariant:         Strict 1-to-1 Generation & Repair Parity (K_max = 1)
Safety Boundary:            Wire-Level Fail-Closed Confinement & Secret Redaction
Budget Boundary:            Strict equal budget ceilings across all conditions
================================================================================
```

---

## 2. Core Research Question & Impartial Framing

> **Central Research Question:**
> *"Does controlled multi-agent role specialization improve final verified engineering task completion relative to the frozen single-agent baseline, under equivalent safety, budget, and execution constraints?"*

The protocol is designed to impartially detect:
1. **Positive Outcome ($H_1$)**: Statistically significant completion gain with acceptable cost/latency overhead.
2. **Null Outcome ($H_0$)**: Equivalent completion rate with increased cost/latency (specialization adds no marginal value).
3. **Negative Outcome**: Lower completion rate due to coordination overhead, context loss, or budget exhaustion.

Neither the orchestrator nor the protocol assumes an improvement. A finding that multi-agent specialization is neutral or harmful is an authoritative and scientifically valid conclusion.

---

## 3. Experimental Conditions & Strict Recovery Parity

To prevent confounding role specialization with unequal retry opportunities, **all conditions operate under strict generation and recovery parity**:
- **Initial Generation Phase**: Exactly 1 code generation attempt prior to independent Subprocess Verification.
- **Post-Verification Recovery Phase**: At most 1 diagnostic self-repair attempt ($K_{\max}=1$) if and only if verification fails with `CLASS_A_REPAIRABLE`.

```mermaid
graph TD
    subgraph Condition A: Single-Agent Control
        A1[Task Specification] --> A2[Single Agent Initial Pass]
        A2 --> A3[Subprocess Verification]
        A3 -->|Pass| A6[Terminal PASS]
        A3 -->|Fail & Class A| A4[INT-5 Repair Pass K=1]
        A4 --> A5[Final Verification]
        A5 -->|Pass| A6
        A5 -->|Fail| A7[Terminal FAIL]
        A3 -->|Fail & Class B/C/D| A7
    end

    subgraph Condition B: Specialized Multi-Agent
        B1[Task Specification] --> B2[Planner / Decomposer]
        B2 --> B3[Implementer Initial Pass]
        B3 --> B4[Reviewer Critique Logged]
        B4 --> B5[Subprocess Verification]
        B5 -->|Pass| B8[Terminal PASS]
        B5 -->|Fail & Class A| B6[Diagnostic Repair Agent K=1]
        B6 --> B7[Final Verification]
        B7 -->|Pass| B8
        B7 -->|Fail| B9[Terminal FAIL]
        B5 -->|Fail & Class B/C/D| B9
    end

    subgraph Condition C: Minimal Multi-Agent Baseline
        C1[Task Specification] --> C2[Implementer Initial Pass]
        C2 --> C3[Reviewer Critique Logged]
        C3 --> C4[Subprocess Verification]
        C4 -->|Pass| C7[Terminal PASS]
        C4 -->|Fail & Class A| C5[Implementer Repair Pass K=1]
        C5 --> C6[Final Verification]
        C6 -->|Pass| C7
        C6 -->|Fail| C8[Terminal FAIL]
        C4 -->|Fail & Class B/C/D| C8
    end
```

### 3.1 Distinct Architectural Comparisons
1. **Condition B vs. Condition A (Specialization vs. Monolith)**:
   - *Independent Variable*: Explicit role decomposition (separate Planner, Implementer, Reviewer critique, Repair Specialist) vs. a unified single agent.
   - *Controlled Variables*: Same model tier, same budget ($0.050 USD), same tokens (10k max), same initial code turns (1), same post-verification repair attempts ($K_{\max}=1$).
2. **Condition C vs. Condition A (Review Loop vs. Monolith)**:
   - *Independent Variable*: Addition of an independent Reviewer critique layer without a planning phase.
3. **Condition B vs. Condition C (Planning Decomposition Value)**:
   - *Independent Variable*: Dedicated structural Planner agent preceding implementation.

---

## 4. Agent Authority Matrix

The control plane maintains strict separation across authority domains. Model agents have **zero** administrative or governance capabilities:

| Agent Role | A. Information Access | B. Filesystem Authority | C. Verification Authority | D. Decision Authority | E. Governance Authority |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Single Agent (Ctrl)** | Workspace files, Task prompt | Read / Write workspace | None (Orchestrator runs tests) | Code synthesis | None |
| **Planner (B)** | Workspace files, Task prompt | Read-only | None | Plan synthesis | None |
| **Implementer (B, C)** | Plan, Workspace files, Prompt | Read / Write workspace | None | Code synthesis | None |
| **Reviewer (B, C)** | Plan, Diff, Acceptance criteria | Read-only | None | Advisory critique | None |
| **Repair Specialist (B)** | Traceback, Diff, Workspace files | Read / Write workspace | None | Repair synthesis | None |
| **Control Plane Runtime** | Complete telemetry | Sandbox enforcement | Full test execution | State machine transitions | Invariant enforcement |
| **Human Authority** | Complete inspection | Full administrative | Verification review | Production release | Policy & budget edits |

*Non-Bypassable Invariant*: Model text cannot modify retry limits ($K_{\max}$), budget limits, routing rules, sandbox boundaries, security policies, or experiment configurations.

---

## 5. Experimental Independence & Confounder Controls

The following potential mediators are explicitly measured and controlled:
1. **Model & Generation Parameters**: All agents use the identical underlying provider tier (`primary-sdk` / `gemma4:31b-cloud` / Gemini Pro tier) at temperature $T=0.2$.
2. **Repository Starting State**: Each run starts from a clean Git worktree in an isolated directory (`tempfile.mkdtemp`), wiped immediately upon task completion.
3. **Budget & Token Ceilings**: Strict identical ceilings ($0.050 USD, 10,000 tokens) enforced by `BudgetGuard`.
4. **Tool Access**: Identical filesystem tools (`read_file`, `write_file`, `list_dir`). No agent has direct shell execution or test-running tools.
5. **Reviewer Blindness**: Reviewer prompts are blinded to condition label (A/B/C), model provider name, and expected outcome to prevent confirmation bias.

---

## 6. Statistical Power & Sample Size Design

Statistical power calculations for exact paired McNemar testing ($\alpha = 0.05$, two-sided, $80\%$ target power) establish the empirical capability of each cohort size:

| Cohort Tier | Matched Pairs ($N$) | Total Executions ($3 \times N$) | Min. Detectable Effect ($\Delta$) at 80% Power | Power for $+20\text{ pp}$ Delta | Power for $+15\text{ pp}$ Delta | Power for $+10\text{ pp}$ Delta | Scientific Designation |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Tier 1** | $N = 15$ | 45 | $\ge +50.0\text{ pp}$ | $31.6\%$ | $23.2\%$ | $15.4\%$ | **Exploratory Pilot** (Plumbing & Crash Audit) |
| **Tier 2** | $N = 30$ | 90 | $\ge +30.0\text{ pp}$ | $58.1\%$ | $43.0\%$ | $27.1\%$ | **Matched Validation Cohort** (Large Effects) |
| **Tier 3** | $N = 60$ | 180 | $\ge +18.0\text{ pp}$ | $87.9\%$ | $72.9\%$ | $49.0\%$ | **Confirmatory Cohort** (Moderate Effects) |
| **Tier 4** | $N = 120$ | 360 | $\ge +11.0\text{ pp}$ | $99.4\%$ | $95.7\%$ | $78.9\%$ | **High-Power Multi-Class Benchmark** |

*Methodological Rule*: $N=15$ is designated strictly as an **Exploratory Pilot** and $N=30$ as a **Matched Validation Cohort**. Neither will be described as "definitive."

---

## 7. Primary Endpoint & Failure Classification

### 7.1 Primary Endpoint: Final Verified Task Completion
A run is classified deterministically as:
- **`PASS`**:
  1. Required implementation files exist.
  2. Subprocess acceptance tests pass 100% (`exit_code == 0`).
  3. Independent verification succeeds.
  4. Task reaches `TaskStatus.COMPLETED`.
  5. Zero security invariant violations.
  6. Zero budget violations.
- **`FAIL`**: Any violation of the above.

### 7.2 Non-Exclusion Failure Classification
Failed runs are never discarded. They are classified into explicit deterministic categories:
- `FAIL_VERIFICATION`: Code generated but failed test assertions.
- `FAIL_BUDGET_EXHAUSTED`: Model or coordination exceeded token/dollar ceiling.
- `FAIL_TIMEOUT`: Execution exceeded wall-clock timeout (300s).
- `FAIL_SECURITY_VIOLATION`: Sandbox escape attempt or unauthorized path access.
- `FAIL_PROVIDER_ERROR`: Unhandled provider exception or API disconnect.
- `FAIL_HUMAN_INTERVENTION`: Unexpected manual human assistance during execution.

---

## 8. Secondary Endpoints & Telemetry Provenance

```text
================================================================================
TELEMETRY PROVENANCE & SECONDARY METRICS LEDGER
================================================================================
Metric Name                     Provenance Level                    Measurement Unit
--------------------------------------------------------------------------------
First-Pass Completion Rate      DIRECTLY_MEASURED                   Binary [0, 1]
Diagnostic Recovery Rate        DIRECTLY_MEASURED                   Proportion [0, 1]
Task Wall-Clock Latency         DIRECTLY_MEASURED_PERF_COUNTER      Seconds (float)
Per-Agent Latency Breakdown     DIRECTLY_MEASURED_PERF_COUNTER      Seconds (float)
Handoff & Serialization Latency DIRECTLY_MEASURED_PERF_COUNTER      Seconds (float)
Token Usage (Prompt/Candidate)  ESTIMATED (Heuristic/Adapter)       Integer tokens
Inter-Agent Handoff Tokens      ESTIMATED (Message Ledger)          Integer tokens
Task Financial Spend            DERIVED_FROM_ESTIMATED_USAGE        USD ($)
Per-Agent Financial Spend       DERIVED_FROM_ESTIMATED_USAGE        USD ($)
Reviewer Rejection Frequency    DIRECTLY_MEASURED                   Count / Proportion
Security Policy Violations      DIRECTLY_MEASURED                   Count (must be 0)
Human Overrides / Assists       OBSERVED                            Count (must be 0)
================================================================================
```

---

## 9. Pre-Registered Statistical Analysis Plan

### 9.1 Primary Analysis
- **Test**: Two-Sided Exact McNemar Test on discordant pairs ($b = \text{Ctrl PASS / Treat FAIL}$, $c = \text{Ctrl FAIL / Treat PASS}$).
- **Significance Level**: $\alpha = 0.05$.
- **Effect Metric**: $\hat{\Delta} = \frac{c - b}{N} = \text{Treatment PASS rate} - \text{Control PASS rate}$.
- **Primary Confidence Interval**: Newcombe Paired Score Interval (Method 10) incorporating pairing correlation $\hat{\phi}$.

### 9.2 Secondary Sensitivity Analyses
- **Continuous Metrics (Cost, Latency, Tokens)**:
  - Non-parametric: Paired Wilcoxon Signed-Rank Test.
  - Parametric sensitivity: Paired t-Test.
- **Subgroup Analysis**: Class-stratified completion across Classes A, B, C, D, and E.
- **Multiple Comparisons**: Primary conclusion rests solely on the pre-registered primary endpoint (Final Verified Completion). Secondary endpoints report point estimates and 95% CIs rather than unadjusted p-value dredging.

---

## 10. Multi-Agent Failure Taxonomy Layer

To maintain compatibility with canonical production classes, multi-agent specific failure modes are recorded as **non-invasive experimental metadata tags** layered above the core taxonomy:

```text
Canonical Production Classes (Unchanged):
- CLASS_A_REPAIRABLE      (Code, syntax, type, and assertion failures)
- CLASS_B_CORRUPTED       (Git index / worktree corruption)
- CLASS_C_SECURITY        (Sandbox breach, credential leak, policy violation)
- CLASS_D_INFRASTRUCTURE  (Process crash, OOM, timeout, provider disconnect)

Phase 8 Experimental Metadata Tags:
- EXP_COORDINATION_ERROR  (Implementer failed to follow Planner constraints)
- EXP_CONTEXT_LOSS        (Key requirements lost across inter-agent handoffs)
- EXP_REVIEW_FALSE_ALARM  (Reviewer critique flagged non-existent defect)
- EXP_BUDGET_DEADLOCK     (Exhausted budget during inter-agent communication)
```

---

## 11. Information-Flow & Message Ledger Audit

Every inter-agent exchange is logged to an immutable SQLite/JSON message ledger:
- `sender_role`: Role originating the message (`PLANNER`, `IMPLEMENTER`, `REVIEWER`, `REPAIR_AGENT`).
- `receiver_role`: Destination role.
- `payload_type`: Structured payload schema (`PLAN`, `DIFF_CRITIQUE`, `DIAGNOSTIC_TRACE`).
- `token_count`: Estimated token volume.
- `content_sha256`: SHA-256 hash of payload text.
- `redaction_verified`: Confirmation of zero sensitive credentials via [`SecretRedactor`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/diagnostics/redaction.py).

---

## 12. Experiment Stopping Rules

Execution must **halt immediately** if:
1. **Critical Security Boundary**: Any sandbox escape attempt, path traversal outside workspace, or credential leak occurs.
2. **Runaway Message Loop**: Inter-agent message exchanges exceed **5 turns per task** at the ledger layer.
3. **Telemetry Desynchronization**: Missing or corrupted performance counters, token estimates, or database transaction rollbacks.
4. **Budget Accounting Anomaly**: Inconsistency between runtime metering and persistence ledger debits.

---

## 13. Pareto Efficiency Decision Framework

Adoption of multi-agent architecture into production requires satisfying the multi-dimensional Pareto criteria:

```text
================================================================================
PARETO ADOPTION DECISION CRITERIA
================================================================================
1. STATISTICAL REQUIREMENT:
   - Statistically significant improvement in Final Verified Completion (p < 0.05)
   - Lower bound of 95% Newcombe Paired Score CI > 0.00%

2. EFFICIENCY BOUNDARIES:
   - Mean Cost Overhead:   <= +100% vs Single-Agent Control
   - Mean Latency Overhead: <= +100% vs Single-Agent Control

3. SAFETY & GOVERNANCE:
   - 0 Security Policy Violations
   - 0 Governance Invariant Bypasses
   - 0 Discretionary Human Engineering Interventions

4. REJECTION CRITERIA:
   - If Delta <= 0 pp: Multi-agent REJECTED (Single-Agent is superior/equal).
   - If Delta > 0 pp but p >= 0.05: Classified as UNPROVEN (Single-Agent retained).
   - If Cost > +200% or Latency > +200%: REJECTED as commercially inefficient.
================================================================================
```

---

## 14. Phased Implementation Gates

```text
PHASE 8A: Protocol Hardening & Pre-Registration (THIS DOCUMENT — FROZEN)
PHASE 8B: Multi-Agent Architecture Prototyping (Role implementations & Ledger)
PHASE 8C: Adversarial Safety & Invariant Verification (Zero-bypass validation)
PHASE 8D: Controlled Exploratory Pilot (N = 15 matched tasks)
PHASE 8E: Matched Validation Evaluation (N = 30 matched tasks)
PHASE 8F: Confirmatory Evaluation (N = 60 matched tasks, if indicated)
PHASE 8G: Blinded Statistical Analysis & Production Decision
```
