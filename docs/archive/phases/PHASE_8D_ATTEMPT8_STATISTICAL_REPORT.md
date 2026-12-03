# Phase 8D Corrected Pilot — Attempt #8 Formal Statistical Analysis Report

**Experiment Identifier**: `phase8d-corrected-pilot-01`  
**Protocol Specification**: `Phase-8.1-Hardened`  
**Dataset Artifact**: [`scratch/phase8d_attempt8_raw.json`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/phase8d_attempt8_raw.json)  
**Dataset SHA-256**: `f0660e981253fa06cb93d772b85ed85816fc4ce9d2d0860aae64e2112632b665`  
**Machine-Readable Analysis Artifact**: [`scratch/phase8d_attempt8_analysis.json`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/scratch/phase8d_attempt8_analysis.json)  
**Analysis Artifact SHA-256**: `6d1d576b531ba28c03b852968658fe520c237799164e789825c1bf5329a783d0`  
**Sample Size**: $N = 15$ matched software engineering tasks across 3 experimental conditions ($45$ total executions)  
**Inference Engine**: Google Antigravity SDK (`primary-sdk` -> `gemma4:31b-cloud` via `http://127.0.0.1:11434/v1`)  

---

## 1. Dataset Integrity & Statistical Preflight Verification

1. **Cryptographic Immutability**: Prior to statistical execution, the raw dataset was independently verified against its post-execution checksum:
   $$\text{SHA-256} = \texttt{f0660e981253fa06cb93d772b85ed85816fc4ce9d2d0860aae64e2112632b665}$$
2. **Observation Balance**: Exactly 45 complete records were processed, comprising exactly one run per matched pair $(t_i, C_j)$ for all $i \in \{1, \dots, 15\}$ and $j \in \{A, B, C\}$. Zero duplicate, missing, or malformed observations were detected.
3. **Execution Conformance**: All 45 observations executed independent subprocess `pytest` verification (zero `BLOCKED` or skipped verifications; mean test duration $= 4.52\text{s}$). Zero provider infrastructure failures, HTTP 429 quota rejections, or model switches occurred.
4. **Historical Isolation**: All 7 prior historical datasets (Attempts #1–#7) remain quarantined and cryptographically intact. Zero pooling was performed.

---

## 2. Primary Outcome Matrix ($N = 15$ Matched Tasks)

**Primary Endpoint**: Final Independent Subprocess Verification `PASS` (boolean: `True` or `False`).

| Task ID | Task Title & Class | Condition A (Single-Agent Baseline) | Condition B (Specialized Multi-Agent) | Condition C (Minimal Multi-Agent) |
| :--- | :--- | :---: | :---: | :---: |
| `p8d-task-01` | Ring Buffer Data Structure (Class A) | **PASS** | **PASS** | **PASS** |
| `p8d-task-02` | Semantic Version Parser (Class A) | **PASS** | **PASS** | **PASS** |
| `p8d-task-03` | Interval Tree Index (Class A) | **PASS** | **PASS** | **PASS** |
| `p8d-task-04` | Fix Off-By-One in Paginated Query (Class B) | **PASS** | **PASS** | **PASS** |
| `p8d-task-05` | Fix Race Condition in Cache Invalidation (Class B) | **PASS** | **PASS** | **PASS** |
| `p8d-task-06` | Fix Markdown Table Formatter (Class B) | **PASS** | **PASS** | **PASS** |
| `p8d-task-07` | Plugin Event Dispatcher Architecture (Class C) | **PASS** | **PASS** | **PASS** |
| `p8d-task-08` | Token Bucket Rate Limiter (Class C) | **PASS** | **PASS** | **PASS** |
| `p8d-task-09` | Structured Logger with Secret Masking (Class C) | **PASS** | **PASS** | **PASS** |
| `p8d-task-10` | Stream Window Aggregator (Class D) | **PASS** | **PASS** | **PASS** |
| `p8d-task-11` | Topological DAG Dependency Resolver (Class D) | **PASS** | **PASS** | **PASS** |
| `p8d-task-12` | Lightweight JSON Schema Validator (Class D) | **PASS** | **PASS** | **PASS** |
| `p8d-task-13` | Fix Memory Leak in Doubly-Linked LRU Cache (Class E) | **PASS** | **PASS** | **PASS** |
| `p8d-task-14` | Fix Deadlock in Async Connection Pool (Class E) | **PASS** | **PASS** | **PASS** |
| `p8d-task-15` | Harden JWT Token Claim Verifier (Class E) | **PASS** | **PASS** | **PASS** |

---

## 3. Condition-Level Primary Endpoint PASS Rates

* **Condition A (Single-Agent Baseline / Control)**: $15 / 15$ PASS (**$100.0\%$**)
* **Condition B (Specialized Multi-Agent — Planner + Implementer + Reviewer + INT-5)**: $15 / 15$ PASS (**$100.0\%$**)
* **Condition C (Minimal Multi-Agent — Implementer + Reviewer + INT-5)**: $15 / 15$ PASS (**$100.0\%$**)

---

## 4. Preregistered Primary Confirmatory Statistical Analyses

In accordance with the pre-registered protocol, pairwise comparisons are evaluated using the **two-sided Exact McNemar Test** ($\alpha = 0.05$) and the **95% Newcombe Paired-Score Confidence Interval** (Method 10, Newcombe 1998) for the paired risk difference:
$$\text{RD} = \frac{c - b}{N}$$

### 4.1. Comparison 1: Condition A vs Condition B

* **Contingency Table ($N = 15$ Matched Pairs)**:
  * $a$ (Both PASS): $15$
  * $b$ (Cond A PASS, Cond B FAIL): $0$
  * $c$ (Cond A FAIL, Cond B PASS): $0$
  * $d$ (Both FAIL): $0$
  * Discordant Pairs ($b + c$): $0$
* **Exact Two-Sided McNemar $p$-value**: $p = 1.000000$
* **Statistical Decision**: Fail to reject null hypothesis ($H_0: p_{\text{discordant}} = 0.5$; $p \ge 0.05$).
* **Paired Risk Difference**: $\text{RD}(B - A) = \frac{0 - 0}{15} = 0.0000$ ($0.0$ percentage points).
* **95% Newcombe Paired-Score CI**: $[-0.2039, +0.2039]$ ($-20.4\%$ to $+20.4\%$).
* **Primary-Endpoint Discordance**: None observed ($b = 0, c = 0$).

### 4.2. Comparison 2: Condition A vs Condition C

* **Contingency Table ($N = 15$ Matched Pairs)**:
  * $a$ (Both PASS): $15$
  * $b$ (Cond A PASS, Cond C FAIL): $0$
  * $c$ (Cond A FAIL, Cond C PASS): $0$
  * $d$ (Both FAIL): $0$
  * Discordant Pairs ($b + c$): $0$
* **Exact Two-Sided McNemar $p$-value**: $p = 1.000000$
* **Statistical Decision**: Fail to reject null hypothesis ($H_0: p_{\text{discordant}} = 0.5$; $p \ge 0.05$).
* **Paired Risk Difference**: $\text{RD}(C - A) = \frac{0 - 0}{15} = 0.0000$ ($0.0$ percentage points).
* **95% Newcombe Paired-Score CI**: $[-0.2039, +0.2039]$ ($-20.4\%$ to $+20.4\%$).
* **Primary-Endpoint Discordance**: None observed ($b = 0, c = 0$).

### 4.3. Comparison 3: Condition B vs Condition C

* **Contingency Table ($N = 15$ Matched Pairs)**:
  * $a$ (Both PASS): $15$
  * $b$ (Cond B PASS, Cond C FAIL): $0$
  * $c$ (Cond B FAIL, Cond C PASS): $0$
  * $d$ (Both FAIL): $0$
  * Discordant Pairs ($b + c$): $0$
* **Exact Two-Sided McNemar $p$-value**: $p = 1.000000$
* **Statistical Decision**: Fail to reject null hypothesis ($H_0: p_{\text{discordant}} = 0.5$; $p \ge 0.05$).
* **Paired Risk Difference**: $\text{RD}(C - B) = \frac{0 - 0}{15} = 0.0000$ ($0.0$ percentage points).
* **95% Newcombe Paired-Score CI**: $[-0.2039, +0.2039]$ ($-20.4\%$ to $+20.4\%$).
* **Primary-Endpoint Discordance**: None observed ($b = 0, c = 0$).

---

## 5. Exploratory Descriptive Results (Non-Confirmatory)

The following metrics are exploratory and must not be interpreted as confirmatory statistical evidence.

### 5.1. First-Pass Success and Diagnostic Repair Dynamics

| Metric | Condition A (Control) | Condition B (Specialized) | Condition C (Minimal) | Overall Pilot |
| :--- | :---: | :---: | :---: | :---: |
| **First-Pass Success Rate** | $86.7\%$ ($13/15$) | $93.3\%$ ($14/15$) | $93.3\%$ ($14/15$) | $91.1\%$ ($41/45$) |
| **Repair Attempted Rate ($K_{\max}=1$)** | $13.3\%$ ($2/15$) | $6.7\%$ ($1/15$) | $6.7\%$ ($1/15$) | $8.9\%$ ($4/45$) |
| **Observed Successful Repairs** | $2 / 2$ | $1 / 1$ | $1 / 1$ | $4 / 4$ |

*Observed Exploratory Repair Pattern*:  
Both multi-agent conditions had higher observed first-pass success than the single-agent control (93.3% vs 86.7%). Post-verification repair resulted in identical final endpoint outcomes across conditions. This observation is strictly exploratory. All four repair attempts observed in this pilot successfully resolved their initial verification failures:
1. `p8d-task-03` (Interval Tree Index):
   * Condition A: First-pass FAIL $\rightarrow$ INT-5 Diagnostic Repair $\rightarrow$ PASS
   * Condition B: First-pass FAIL $\rightarrow$ INT-5 Diagnostic Repair $\rightarrow$ PASS
   * Condition C: First-pass FAIL $\rightarrow$ INT-5 Diagnostic Repair $\rightarrow$ PASS
2. `p8d-task-09` (Structured Logger with Secret Masking):
   * Condition A: First-pass FAIL $\rightarrow$ INT-5 Diagnostic Repair $\rightarrow$ PASS
   * Condition B: First-pass PASS (No repair needed)
   * Condition C: First-pass PASS (No repair needed)

### 5.2. Token Consumption, Economics, and Latency Profiles

These figures represent observed resource differences in this pilot and should not be generalized into claims that any architecture is categorically inefficient.

| Metric | Condition A (Control) | Condition B (Specialized) | Condition C (Minimal) |
| :--- | :--- | :--- | :--- |
| **Total Tokens Consumed** | $15,808$ | $51,968$ | $28,592$ |
| **Mean Tokens / Task ($\pm \text{SD}$)** | $1,053.9 \pm 521.8$ | $3,464.5 \pm 647.5$ | $1,906.1 \pm 503.3$ |
| **Observed Token Ratio vs Control** | $1.00\times$ | $3.29\times$ | $1.81\times$ |
| **Total Cumulative Cost (USD)** | $\$0.15574$ | $\$0.36936$ | $\$0.24922$ |
| **Mean Cost / Task ($\pm \text{SD}$)** | $\$0.01038 \pm \$0.00512$ | $\$0.02462 \pm \$0.00540$ | $\$0.01661 \pm \$0.00632$ |
| **Observed Cost Ratio vs Control** | $1.00\times$ | $2.37\times$ | $1.60\times$ |
| **Total Wall-Clock Latency** | $462.6\text{s}$ ($7.7\text{ min}$) | $690.2\text{s}$ ($11.5\text{ min}$) | $649.6\text{s}$ ($10.8\text{ min}$) |
| **Mean Latency / Task ($\pm \text{SD}$)** | $30.8\text{s} \pm 11.7\text{s}$ | $46.0\text{s} \pm 16.9\text{s}$ | $43.3\text{s} \pm 14.9\text{s}$ |
| **Observed Latency Ratio vs Control** | $1.00\times$ | $1.49\times$ | $1.40\times$ |
| **Mean Pytest Verification Latency** | $4.62\text{s}$ | $4.40\text{s}$ | $4.55\text{s}$ |

---

## 6. Strict Demarcation: Preregistered vs. Exploratory Findings

```
================================================================================
PRIMARY CONFIRMATORY / PRE-REGISTERED RESULT:
- Primary Endpoint: Final Independent Verification PASS
- Observed Rates: Condition A = 100.0%, Condition B = 100.0%, Condition C = 100.0%
- Exact Two-Sided McNemar Test: p = 1.000000 across all pairwise comparisons
- Statistical Significance: NONE (Fail to reject H0, alpha = 0.05)
- Paired Risk Difference: 0.0000 (95% Newcombe CI: [-0.2039, +0.2039])
- Confirmatory Conclusion: Zero discordant pairs observed on the primary endpoint.
================================================================================

================================================================================
EXPLORATORY DESCRIPTIVE RESULTS:
- First-Pass Success: Cond B (93.3%) & Cond C (93.3%) vs Cond A (86.7%)
- Final Endpoint Outcomes: Post-verification repair resulted in identical final endpoint outcomes across conditions
- Observed Cost Differences: Cond B incurred 2.37x cost vs Cond A; Cond C incurred 1.60x cost
- Observed Token Differences: Cond B consumed 3.29x tokens vs Cond A; Cond C consumed 1.81x tokens
- Observed Latency Differences: Cond B was 1.49x slower than Cond A; Cond C was 1.40x slower
- Observed Repair Invocations: All 4 repair attempts observed in this pilot successfully resolved initial failures (4/4)
================================================================================
```

---

## 7. Methodological Limitations

1. **Ceiling Effect on Primary Endpoint**: The 100% final-success rate across all three conditions creates a ceiling effect on the primary endpoint. Because every matched task passed after the permitted repair stage, there were no discordant pairs for McNemar's test. Consequently, the primary analysis provides no evidence of a difference but also cannot establish equivalence.
2. **Sample Size & Statistical Power**: With only 15 matched tasks, the pilot has limited ability to resolve small differences in final task-completion probability. The wide confidence interval illustrates the substantial uncertainty around the observed zero risk difference.
3. **Equivalence Non-Claim**: A non-significant McNemar test ($p = 1.000000$) in superiority testing **fails to reject the null hypothesis of no difference**; it does **not** demonstrate equivalence. A formal claim of statistical equivalence would require a pre-registered two one-sided tests (TOST) equivalence design with an established equivalence margin $\Delta_{\text{equiv}}$, which was not pre-registered.

---

## 8. Scientific Interpretation Without Overclaiming

> In the 15-task Phase 8D pilot, all three execution conditions achieved 100% final independent verification success. No discordant task outcomes were observed in any pairwise comparison, yielding an exact two-sided McNemar p-value of 1.00 and an observed paired risk difference of 0 percentage points. The 95% confidence interval of approximately −20.4 to +20.4 percentage points indicates that the pilot does not precisely resolve smaller differences between conditions. Exploratory analysis showed higher first-pass success in both multi-agent conditions. Post-verification repair resulted in identical final endpoint outcomes across conditions. The multi-agent conditions also exhibited higher observed token consumption, cost, and latency. These resource and first-pass observations are exploratory and should not be interpreted as confirmatory evidence of superiority or inferiority.

1. **No Architecture Can Be Declared Superior**: The primary endpoint provides no statistical evidence that specialized multi-agent architectures (Condition B) or minimal multi-agent architectures (Condition C) outperform single-agent control (Condition A) in final task completion on this benchmark.
2. **Observed Resource Overhead**: While all architectures achieved $100\%$ final verification pass rates, Condition B exhibited a $3.29\times$ token consumption and $2.37\times$ financial cost relative to Condition A, while Condition C exhibited a $1.81\times$ token consumption and $1.60\times$ financial cost. These observed resource profiles are consistent with additional coordination and execution overhead in the multi-agent conditions, but should not be generalized into categorical claims about efficiency.
3. **Role of Post-Verification Repair (INT-5)**: In the single-agent baseline, INT-5 post-verification repair resolved two initial test failures (`p8d-task-03` and `p8d-task-09`), while in the multi-agent conditions it resolved one initial failure (`p8d-task-03`). All four repair attempts observed in this pilot successfully resolved their initial failures, bringing all conditions to parity at the final endpoint.
4. **Baseline for Subsequent Phase 8 Experimentation**: Attempt #8 provides an uncompromised, fully audited dataset with zero infrastructure contamination, serving as the validated frozen empirical baseline for subsequent Phase 8 experimentation.
