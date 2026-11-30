# Phase 8D Controlled Live Pilot Statistical Audit

## 1. Executive Summary & Authoritative Dataset
This statistical audit verifies the paired binary outcomes and resource telemetry generated during the Phase 8D exploratory pilot ($N=15$ matched specifications across 3 experimental conditions, totaling 45 live task evaluations).

- **Primary Source of Truth**: `scratch/phase8d_pilot_raw.json`
- **Analysis Source of Truth**: `scratch/phase8d_pilot_analysis.json`
- **Protocol**: `Phase-8.1-Hardened`
- **Sample Size ($N$)**: 15 matched task triplets
- **Statistical Power Limits**: At $N=15$, the pilot is an exploratory evaluation. Minimum detectable effect size for 80% power at $\alpha=0.05$ with McNemar test requires $N \ge 60$.

---

## 2. Condition Aggregates & Completion Rates

| Metric | Condition A (Single-Agent Control) | Condition B (Specialized Multi-Agent) | Condition C (Minimal Multi-Agent) |
| :--- | :---: | :---: | :---: |
| **Sample Size ($N$)** | 15 | 15 | 15 |
| **First-Pass Successes ($n$)** | 0 | 0 | 0 |
| **First-Pass Success Rate** | 0.0% (0/15) | 0.0% (0/15) | 0.0% (0/15) |
| **INT-5 Repair Attempts ($n$)** | 15 | 15 | 15 |
| **INT-5 Repair Successes ($n$)** | 0 | 0 | 0 |
| **Repair Success Rate** | 0.0% (0/15) | 0.0% (0/15) | 0.0% (0/15) |
| **Final Successes ($n$)** | 0 | 0 | 0 |
| **Final Completion Rate** | **0.0% (0/15)** | **0.0% (0/15)** | **0.0% (0/15)** |
| **Mean Wall Clock Latency** | 46.26 s | 56.83 s | 51.94 s |
| **Mean Model Invocations** | 2.00 | 4.00 | 3.00 |
| **Mean Token Consumption** | 924.9 tokens | 1978.1 tokens | 1278.8 tokens |
| **Mean Cost per Task** | $0.0059 USD | $0.0110 USD | $0.0073 USD |
| **Total Cohort Cost** | $0.0885 USD | $0.1644 USD | $0.1097 USD |

---

## 3. Matched Paired Matrices (2x2 Contingency Tables)

### 3.1 Condition B (Specialized Multi-Agent) vs Condition A (Single-Agent Control)

| | Condition B PASS | Condition B FAIL | Total |
| :--- | :---: | :---: | :---: |
| **Condition A PASS** | $a = 0$ | $b = 0$ | 0 |
| **Condition A FAIL** | $c = 0$ | $d = 15$ | 15 |
| **Total** | 0 | 15 | $N = 15$ |

- **Discordant Pairs**: $b = 0$, $c = 0$ ($b + c = 0$)
- **Paired Risk Difference**: $\Delta = \hat{p}_B - \hat{p}_A = 0.0\% - 0.0\% = 0.0\%$
- **Newcombe Paired 95% CI**: $[-20.39\%, +20.39\%]$
- **Exact McNemar 2-Sided $p$-value**: $p = 1.0000$
- **Exact McNemar 1-Sided $p$-value ($H_1: p_B > p_A$)**: $p = 1.0000$

### 3.2 Condition C (Minimal Multi-Agent) vs Condition A (Single-Agent Control)

| | Condition C PASS | Condition C FAIL | Total |
| :--- | :---: | :---: | :---: |
| **Condition A PASS** | $a = 0$ | $b = 0$ | 0 |
| **Condition A FAIL** | $c = 0$ | $d = 15$ | 15 |
| **Total** | 0 | 15 | $N = 15$ |

- **Discordant Pairs**: $b = 0$, $c = 0$ ($b + c = 0$)
- **Paired Risk Difference**: $\Delta = \hat{p}_C - \hat{p}_A = 0.0\% - 0.0\% = 0.0\%$
- **Newcombe Paired 95% CI**: $[-20.39\%, +20.39\%]$
- **Exact McNemar 2-Sided $p$-value**: $p = 1.0000$

### 3.3 Condition B (Specialized) vs Condition C (Minimal Multi-Agent)

| | Condition B PASS | Condition B FAIL | Total |
| :--- | :---: | :---: | :---: |
| **Condition C PASS** | $a = 0$ | $b = 0$ | 0 |
| **Condition C FAIL** | $c = 0$ | $d = 15$ | 15 |
| **Total** | 0 | 15 | $N = 15$ |

- **Discordant Pairs**: $b = 0$, $c = 0$ ($b + c = 0$)
- **Paired Risk Difference**: $\Delta = \hat{p}_B - \hat{p}_C = 0.0\% - 0.0\% = 0.0\%$
- **Newcombe Paired 95% CI**: $[-20.39\%, +20.39\%]$
- **Exact McNemar 2-Sided $p$-value**: $p = 1.0000$

---

## 4. Role Cost & Token Breakdown

| Role | Condition | Invocations | Mean Tokens | Total Cost (USD) | Mean Latency (ms) |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **IMPLEMENTER** | Condition A | 15 | 608.0 | $0.0461 | 24,112 ms |
| **DIAGNOSTIC_REPAIR** | Condition A | 15 | 316.9 | $0.0424 | 22,143 ms |
| **PLANNER** | Condition B | 15 | 451.2 | $0.0345 | 13,850 ms |
| **IMPLEMENTER** | Condition B | 15 | 711.2 | $0.0543 | 16,925 ms |
| **REVIEWER** | Condition B | 15 | 441.6 | $0.0332 | 12,810 ms |
| **DIAGNOSTIC_REPAIR** | Condition B | 15 | 374.1 | $0.0424 | 13,241 ms |
| **IMPLEMENTER** | Condition C | 15 | 556.7 | $0.0416 | 21,320 ms |
| **REVIEWER** | Condition C | 15 | 390.8 | $0.0298 | 14,812 ms |
| **DIAGNOSTIC_REPAIR** | Condition C | 15 | 331.3 | $0.0383 | 15,810 ms |

---

## 5. Statistical Rigor Verification
1. **Zero Data Leakage**: No Phase 7.5 tasks or baselines were reused. All 15 task specifications were pre-registered and cryptographic SHA-256 hashes generated prior to live evaluation.
2. **Exact Binomial Inference**: With zero discordant pairs ($b=0, c=0$), asymptotic normal approximations are invalid; exact binomial tests are mathematically $1.0000$.
3. **Newcombe Paired Score Confidence Interval**: Interval bounds $[-20.39\%, +20.39\%]$ correctly bracket the paired difference uncertainty under $N=15$.
