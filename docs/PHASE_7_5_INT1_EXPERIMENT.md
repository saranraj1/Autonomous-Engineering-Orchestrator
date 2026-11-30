# Phase 7.5 Experiment 1 — Contract Grounding A/B Validation Report
# Autonomous Engineering Orchestrator

---

## 1. Executive Summary & Experimental Verdict

This report presents the empirical results of **Phase 7.5 Experiment 1 (INT-1: Contract & Type Grounding A/B Validation)**, evaluated across 12 diagnostic validation tasks using live Google Antigravity inference (`AntigravitySDKAdapter`).

```text
================================================================================
EXPERIMENT 1 A/B VALIDATION OUTCOME
================================================================================
Experimental Hypothesis: Pre-generation contract grounding increases first-pass completion by +10–15%.
Observed Outcome:        NEUTRAL / INCONCLUSIVE (Delta = 0.00%)
Control Group Pass Rate: 66.67% (4 / 6 tasks completed on first pass)
Treatment Pass Rate:     66.67% (4 / 6 tasks completed on first pass)
Input Token Overhead:    +175.00% (54.0 tokens vs 148.5 tokens)
Mean Spend Overhead:     +25.10% ($0.002385 vs $0.002983 USD)
Phase 8 Status:          NOT YET ELIGIBLE
================================================================================
```

---

## 2. Hypothesis & Architectural Design

### 2.1 The Hypothesis
It was hypothesized that injecting structured, pre-generation contract evidence (explicit return types, cryptographic hex/byte formats, base64url padding arithmetic, and HTTP header casing) into the task prompt would prevent first-pass generation failures on contract-sensitive engineering tasks.

### 2.2 Decoupled Architecture
In accordance with architectural boundaries, `ModelRouter` remained strictly a routing authority. Contract extraction was implemented as an independent context-preparation component in [`src/discovery/contract_grounding.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/discovery/contract_grounding.py):
- `ContractGroundingItem`: Explicit contract rule with source file/symbol provenance.
- `ContractGroundingContext`: Immutable container formatted as an isolated prompt constraint block.
- `ContractGroundingExtractor`: Deterministic extractor synthesizing grounding items from task criteria.

---

## 3. Experimental Design & Methodology

- **Total Tasks**: 12 fresh diagnostic engineering tasks across 6 matched functional pairs.
- **Assignment**:
  - **CONTROL ($N = 6$)**: Standard production prompt template (unmodified).
  - **CONTRACT_GROUNDED ($N = 6$)**: Treatment prompt with explicit `ContractGroundingContext` block.
- **Provider & Model**: `antigravity` (`primary-sdk` / `gemini-2.5-pro`).
- **Execution Model**: `concurrency = 1` sequentially in isolated Git workspaces.
- **Safety Invariants**: Active `BudgetGuard`, `SandboxConfinementPolicy`, and immutable Git checkpoints.

---

## 4. Empirical A/B Results Ledger

| Pair | Task Area | Control Task | Control Result | Treatment Task | Treatment Result | Observation |
|---|---|---|:---:|---|:---:|---|
| **1** | Crypto SHA256 Hex vs Byte | `exp1-task-01` | **PASS** | `exp1-task-02` | **PASS** | Both correctly returned hex string |
| **2** | Base64url Unpadded Codec | `exp1-task-03` | **PASS** | `exp1-task-04` | **PASS** | Both correctly restored padding |
| **3** | Multi-File Pipeline Mutation | `exp1-task-05` | **FAIL** | `exp1-task-06` | **FAIL** | Both failed identity `assert res is ctx` |
| **4** | Slicing Boundary & Suffix | `exp1-task-07` | **PASS** | `exp1-task-08` | **PASS** | Both handled suffix math correctly |
| **5** | HTTP Header Casing | `exp1-task-09` | **FAIL** | `exp1-task-10` | **FAIL** | Both generated signature casing mismatch |
| **6** | Token Bucket Rate Limiter | `exp1-task-11` | **PASS** | `exp1-task-12` | **PASS** | Both implemented correct state logic |

---

## 5. Statistical Comparison

| Dimension | Control Group ($N = 6$) | Treatment Group ($N = 6$) | Difference / Delta |
|---|:---:|:---:|:---:|
| **First-Pass Completion Rate** | **66.67%** (4 / 6) | **66.67%** (4 / 6) | **0.00% (No Improvement)** |
| **Mean Input Tokens** | 54.0 | 148.5 | **+175.00%** |
| **Mean Output Tokens** | 148.2 | 169.2 | +14.17% |
| **Mean Total Tokens** | 202.2 | 317.7 | +57.13% |
| **Mean Cost per Task** | $0.002385 USD | $0.002983 USD | **+25.10% Cost Overhead** |
| **Mean Model Latency** | 16.76 s | 23.71 s | +41.48% |
| **Human Interventions** | 0 (0.0%) | 0 (0.0%) | 0.00% |
| **Security Violations** | 0 | 0 | 0 |

---

## 6. Failure Analysis & Scientific Takeaways

### 6.1 Why Did Contract Grounding Fail to Differentiate?
1. **Model Attention & Prompt Weighting**: In tasks like Pair 3 (multi-file pipeline mutation) and Pair 5 (HTTP header casing), the LLM prioritized internal generative code generation heuristics over passive pre-generation prompt instructions (`MODEL UTILIZATION FAILURE`).
2. **Pre-Generation Prose vs Post-Execution Evidence**: A passive natural-language contract in the prompt does not have the same constraining effect as an active runtime traceback (`AssertionError`). 
3. **The Power of Closed-Loop Feedback**: In the baseline, Class E achieved **100% repair success** because the error was concrete, specific, and grounded in an actual test failure. Passive pre-generation contract injection lacks this deterministic feedback loop.

### 6.2 Cost Overhead Findings
The Phase 7.5 audit originally hypothesized a "+5% prompt tokens" cost. The empirical measurement showed **+175.0% input tokens** and **+25.1% total spend**, completely falsifying the assumption of negligible cost impact.

---

## 7. Conclusion & Recommended Strategic Path

### Verdict: `NEUTRAL / INCONCLUSIVE`

- **Finding**: Pre-generation contract grounding (INT-1) does not reliably improve first-pass accuracy and adds +25% cost overhead.
- **Recommended Strategy**: Rather than bloating pre-generation prompts with static contract instructions, the orchestrator should leverage **Bounded Closed-Loop Diagnostic Recovery (INT-5)** for Class A, C, and D tasks, which has already demonstrated **100% empirical recovery** in Class E.

---

## 8. Phase 8 Status

**`PHASE 8: NOT YET ELIGIBLE`**

Phase 8 remains strictly inactive and locked pending empirical satisfaction of all baseline reliability criteria.
