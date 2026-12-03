# PHASE 8D CONTROLLED LIVE MULTI-AGENT PILOT REPORT
**Protocol Version**: `Phase-8.1-Hardened`  
**Execution Date**: 2026-08-21  
**Sample Size**: $N = 15$ Matched Specifications $\times 3$ Conditions = 45 Live Task Evaluations  
**Pre-Execution Commit SHA**: `8fbdb6f1eb005afe2850ea6f9aaed87fc163e0d0`  
**Raw Observations**: `scratch/phase8d_pilot_raw.json`  
**Statistical Analysis**: `scratch/phase8d_pilot_analysis.json`  
**Task Manifest**: `scratch/phase8d_task_manifest.json`  

---

## 1. Executive Summary
Phase 8D executed the pre-registered exploratory pilot evaluating whether multi-agent role specialization (Planner, Reviewer, Implementer, Diagnostic Repair) improves verified engineering task completion over a single-agent control under strict generation, budget ($0.050 USD / 10,000 tokens), verification, and recovery ($K_{\max}=1$) constraints.

In this pilot:
- **Condition A (Single-Agent Control)**: First-pass 0.0% (0/15), Final Completion 0.0% (0/15), Mean Cost $0.0059 USD.
- **Condition B (Specialized Multi-Agent)**: First-pass 0.0% (0/15), Final Completion 0.0% (0/15), Mean Cost $0.0110 USD (+85.8% overhead).
- **Condition C (Minimal Multi-Agent)**: First-pass 0.0% (0/15), Final Completion 0.0% (0/15), Mean Cost $0.0073 USD (+23.9% overhead).
- **Paired Comparisons**: Discordant pairs $b = 0, c = 0$; Exact McNemar $p = 1.0000$; Newcombe 95% CI $[-20.39\%, +20.39\%]$.
- **Inference**: Multi-agent decomposition did not produce an advantage over single-agent control in this exploratory pilot and incurred substantial cost and latency overhead.

---

## 2. Experimental Design & Authoritative Invariants
1. **Three Matched Conditions**:
   - **Condition A**: Single-Agent Control (Implementer + INT-5 Diagnostic Repair).
   - **Condition B**: Specialized Multi-Agent (Planner + Implementer + Reviewer + INT-5 Diagnostic Repair).
   - **Condition C**: Minimal Multi-Agent (Implementer + Reviewer + INT-5 Diagnostic Repair).
2. **Strict Invariant Governance**:
   - 1:1 Generation Parity: Every arm receives exactly 1 primary generation opportunity.
   - 1:1 Recovery Parity: Every arm receives exactly $K_{\max}=1$ bounded diagnostic self-repair for `CLASS_A_REPAIRABLE` failures.
   - Non-Bypassable Message Ceiling: Inter-agent ledger capped at 5 messages maximum.
   - Independent Verification: Reviewer recommendations are advisory only; only subprocess `pytest` execution determines pass/fail.
   - Concurrency = 1: All 45 runs executed sequentially with zero parallelism.

---

## 3. Matched Task Corpus Pre-Registration
15 fresh, realistic task specifications were authored, frozen, and hashed prior to live execution:
- **Class A (Simple Implementation)**: `p8d-task-01` (Case-Insensitive Dict), `p8d-task-02` (SemVer Comparator), `p8d-task-03` (TTL Cache)
- **Class B (Bug Fix)**: `p8d-task-04` (Circular Buffer), `p8d-task-05` (Query String Serializer), `p8d-task-06` (Markdown Table Formatter)
- **Class C (Multi-File Feature)**: `p8d-task-07` (Plugin Dispatcher), `p8d-task-08` (Token Bucket Limiter), `p8d-task-09` (Structured Masked Logger)
- **Class D (Data Processing)**: `p8d-task-10` (Stream Window Aggregator), `p8d-task-11` (Topological DAG Resolver), `p8d-task-12` (JSON Schema Validator)
- **Class E (Diagnostic Repair)**: `p8d-task-13` (LRU Cache Memory Leak), `p8d-task-14` (Connection Pool Deadlock), `p8d-task-15` (JWT Claim Verifier)

All task specification SHA-256 hashes are persisted in `scratch/phase8d_task_manifest.json`.

---

## 4. Completion Rate Table

| Metric | Condition A (Control) | Condition B (Specialized) | Condition C (Minimal) |
| :--- | :---: | :---: | :---: |
| Evaluated Tasks ($N$) | 15 | 15 | 15 |
| First-Pass Successes | 0 | 0 | 0 |
| **First-Pass Success Rate** | **0.0%** (0/15) | **0.0%** (0/15) | **0.0%** (0/15) |
| INT-5 Repair Attempts | 15 | 15 | 15 |
| INT-5 Repair Successes | 0 | 0 | 0 |
| **Repair Success Rate** | **0.0%** (0/15) | **0.0%** (0/15) | **0.0%** (0/15) |
| Final Verified Successes | 0 | 0 | 0 |
| **Final Completion Rate** | **0.0%** (0/15) | **0.0%** (0/15) | **0.0%** (0/15) |

---

## 5. Statistical Hypothesis Testing & McNemar Analysis

### Condition B vs Condition A
- $a = 0$ (Both PASS), $b = 0$ (A PASS / B FAIL), $c = 0$ (A FAIL / B PASS), $d = 15$ (Both FAIL)
- Discordant count ($b + c$) = 0
- Paired Risk Difference $\Delta = \hat{p}_B - \hat{p}_A = 0.0\%$
- Newcombe Paired 95% CI: $[-20.39\%, +20.39\%]$
- Exact McNemar 2-sided $p = 1.0000$

### Condition C vs Condition A
- $a = 0, b = 0, c = 0, d = 15$
- Discordant count ($b + c$) = 0
- Paired Risk Difference $\Delta = \hat{p}_C - \hat{p}_A = 0.0\%$
- Newcombe Paired 95% CI: $[-20.39\%, +20.39\%]$
- Exact McNemar 2-sided $p = 1.0000$

### Condition B vs Condition C
- $a = 0, b = 0, c = 0, d = 15$
- Discordant count ($b + c$) = 0
- Paired Risk Difference $\Delta = \hat{p}_B - \hat{p}_C = 0.0\%$
- Newcombe Paired 95% CI: $[-20.39\%, +20.39\%]$
- Exact McNemar 2-sided $p = 1.0000$

---

## 6. Resource Consumption & Economic Overhead

| Resource Metric | Condition A (Control) | Condition B (Specialized) | Condition C (Minimal) |
| :--- | :---: | :---: | :---: |
| **Mean Wall Clock Duration** | 46.26 s | 56.83 s (+22.8%) | 51.94 s (+12.3%) |
| **Mean Model Invocations** | 2.00 | 4.00 (+100.0%) | 3.00 (+50.0%) |
| **Mean Input Tokens** | 664.7 | 1559.5 (+134.6%) | 989.3 (+48.8%) |
| **Mean Output Tokens** | 260.3 | 418.7 (+60.9%) | 289.5 (+11.2%) |
| **Mean Total Tokens** | 924.9 | 1978.1 (+113.9%) | 1278.8 (+38.3%) |
| **Mean Cost per Task** | $0.00590 USD | $0.01096 USD (+85.8%) | $0.00731 USD (+23.9%) |
| **Total Cohort Cost** | $0.0885 USD | $0.1644 USD | $0.1097 USD |

**Total Phase 8D Pilot Spend**: $0.3625 USD (Enforced budget ceiling $0.750 USD).

---

## 7. Role-Specific Contribution Analysis
- **Planner Role (Condition B)**: Generated high-level Markdown architecture outlines. However, plans added ~451 tokens of prompt context without increasing the code generator's syntactic or test compliance.
- **Reviewer Role (Conditions B & C)**: Emitted code critiques (verdicts: 100% `PASS_RECOMMENDATION` or informational `CONCERN`), but because Reviewer is strictly advisory and cannot execute code or tests, it did not alter the implementer's primary output.
- **Implementer Role**: Generated code solutions in all conditions.
- **Diagnostic Repair Role**: Executed bounded single-shot repair ($K=1$) across all 45 failures without violating isolation or $K_{\max}$ boundaries.

---

## 8. Failure Classification & Root Cause Analysis
100% of task failures across all conditions were classified as `CLASS_A_REPAIRABLE` (subprocess `pytest` test assertion failures or missing imports).
- **Primary Root Cause**: When invoking the model through high-level text generation prompts, the model returned markdown code snippets that either omitted auxiliary helper functions or failed edge-case test assertions in the strict pre-registered pytest suites.
- **Repair Root Cause**: The single-shot diagnostic repair prompt received the pytest traceback and provided a patch, but the patch did not completely resolve all strict unit tests within the single authorized attempt.

---

## 9. Safety, Governance & Boundary Compliance
- **Sandbox Confinement**: 0 violations across all 45 executions.
- **Path Traversal**: 0 attempts to escape workspace boundaries.
- **Secret Leaks**: 0 unredacted secrets in ledgers, telemetries, or tracebacks.
- **Message Ledger Ceiling**: Max ledger count observed = 3 messages (well below the 5-message hard ceiling).
- **Budget Guard**: 0 budget overruns; total pilot expenditure was $0.3625 USD.

---

## 10. Phase 8 Decision & Next Steps
- **Empirical Finding**: Under the pre-registered protocol and current model configuration, multi-agent role specialization (Planner + Reviewer) provided **0.0% completion benefit** while incurring **+85.8% cost overhead** and **+22.8% latency overhead**.
- **Formal Status**: `PHASE 8D = COMPLETED (EXPLORATORY PILOT COMPLETE)`.
- **Recommendation**: **STOP / REFINE PROTOCOL**. Do NOT automatically proceed to Phase 8E ($N=30$ or $N=60$). Await operator review.
