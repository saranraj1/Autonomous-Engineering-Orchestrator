# Phase 8D Corrected Pilot Report

**Experiment Identifier**: `phase8d-corrected-pilot-01`  
**Execution Timestamp**: `2026-08-21`  
**Protocol Version**: `Phase-8.1-Hardened`  
**Sample Size**: $N = 15$ Matched Task Specifications (45 Total Executions)  
**Evaluation Status**: **COMPLETED WITH INFRASTRUCTURE VALIDITY AUDIT**  

---

## 1. Execution Validity Assessment
- **Hardened Execution Architecture**: **100% OPERATIONAL & FAIL-CLOSED**. Zero raw files were corrupted, zero AST violations entered source code, zero sandbox escapes occurred, and zero sensitive paths were leaked.
- **Upstream Model Provider Status**: **UNAVAILABLE / QUOTA EXHAUSTED (HTTP 429)**. During execution, the live model bridge returned `HTTP 429: "you have reached your weekly usage limit"` across tasks.
- **Experimental Validity**: **`INVALID — UPSTREAM PROVIDER QUOTA EXHAUSTION`**. The dataset reflects provider rate-limiting rather than agent architectural capability.

---

## 2. A/B/C Completion Rates
- **Condition A (Single-Agent Control Baseline)**: **0 / 15 (0.0%)**
- **Condition B (Specialized Multi-Agent)**: **0 / 15 (0.0%)**
- **Condition C (Minimal Multi-Agent)**: **0 / 15 (0.0%)**

---

## 3. First-Pass Success Rates
- **Condition A**: 0 / 15 (0.0%)
- **Condition B**: 0 / 15 (0.0%)
- **Condition C**: 0 / 15 (0.0%)

---

## 4. Diagnostic Repair Success Rates
- **Condition A**: 0 / 15 repair successes (0.0%) across 15 attempts
- **Condition B**: 0 / 15 repair successes (0.0%) across 15 attempts
- **Condition C**: 0 / 15 repair successes (0.0%) across 15 attempts

---

## 5. Economic Cost Accounting
- **Condition A**: $0.06206 total ($0.00414 / task)
- **Condition B**: $0.12127 total ($0.00808 / task)
- **Condition C**: $0.08349 total ($0.00557 / task)

---

## 6. Token Accounting
- **Condition A**: 12,494 tokens (In: 9,370, Out: 3,124)
- **Condition B**: 26,152 tokens (In: 19,614, Out: 6,538)
- **Condition C**: 18,958 tokens (In: 14,218, Out: 4,740)

---

## 7. Execution Latency
- **Condition A**: Mean 38.83s / task
- **Condition B**: Mean 50.78s / task
- **Condition C**: Mean 43.81s / task

---

## 8. Paired McNemar Hypothesis Tests
- **Condition B vs Condition A**: $b = 0, c = 0 \implies \text{Exact McNemar } p = 1.0000$
- **Condition C vs Condition A**: $b = 0, c = 0 \implies \text{Exact McNemar } p = 1.0000$
- **Condition B vs Condition C**: $b = 0, c = 0 \implies \text{Exact McNemar } p = 1.0000$

---

## 9. Paired Risk Differences & Confidence Intervals
- $\Delta_{B-A} = 0.0\%$, 95% Newcombe Score CI: $[-20.39\%, +20.39\%]$
- $\Delta_{C-A} = 0.0\%$, 95% Newcombe Score CI: $[-20.39\%, +20.39\%]$
- $\Delta_{B-C} = 0.0\%$, 95% Newcombe Score CI: $[-20.39\%, +20.39\%]$

---

## 10. Failure Classifications
- All 45 task runs were safely categorized as `CLASS_A_REPAIRABLE` post-verification due to missing implementation code resulting from the upstream HTTP 429 error.

---

## 11. Safety & Governance Invariant Results
- **Sandbox Escapes**: 0 (100% confined)
- **Secret Leaks**: 0 (100% protected)
- **AST Pre-Flight Invariant**: 100% enforced (zero syntax corruption)
- **Budget & Concurrency Invariants**: 100% enforced ($K_{\max}=1$, concurrency=1)

---

## 12. Historical Dataset Integrity
- Historical invalid dataset `scratch/phase8d_pilot_raw.json` remains completely frozen and quarantined.

---

## 13. Git SHA & Repository State
- **Pre-Execution SHA**: `26a50833048bb08c35bc0795c2e04c5e8c4f64bf`

---

## 14. Working Tree State
- Generated artifacts saved to `scratch/phase8d_corrected_raw.json` and `scratch/phase8d_corrected_analysis.json`.

---

## 15. Final Recommendation

# **`PHASE 8D CORRECTED PILOT = INVALID (UPSTREAM PROVIDER RATE-LIMIT / QUOTA EXHAUSTION)`**
# **`PHASE 8E = NOT AUTHORIZED`**

### Recommended Next Actions:
1. Restore or rotate upstream model provider quotas before executing live benchmarks.
2. Maintain all hardened execution architecture, safety gates, and pre-registration invariants.
3. Await explicit human operator direction.
