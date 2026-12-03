# Phase 8E Experimental Design: Evaluating Architectural Differentiation in Autonomous Multi-Agent Engineering under Non-Local Task Complexity

**Document Version**: `1.2.0-PREREGISTERED-LOCKED`  
**Protocol Designation**: `Phase-8.2-Hardened`  
**Author**: Autonomous Engineering Orchestrator Core Team  
**Status**: `METHODOLOGICALLY HARDENED — N=60 LOCKED — READY FOR TASK AUTHORING`  
**Empirical Baseline**: Phase 8D Attempt #8 (`phase8d-corrected-pilot-01`, SHA-256: `f0660e981253fa06cb93d772b85ed85816fc4ce9d2d0860aae64e2112632b665`)  

---

## Executive Summary

Phase 8D Attempt #8 established an uncompromised, cryptographically verified empirical baseline across $N = 15$ matched tasks ($45$ executions) using live inference (`google.antigravity` / `gemma4:31b-cloud`). All three experimental conditions achieved $100\%$ final independent verification pass rates ($p = 1.000000, \text{RD} = 0.0000, 95\%\text{ CI} = [-20.4\%, +20.4\%]$). 

This outcome demonstrated that for modular, localized tasks (1–2 files, narrow algorithmic scopes), single-agent execution augmented with bounded post-verification repair ($K_{\max}=1$ INT-5) is sufficient to resolve all initial implementation defects, creating a **ceiling effect** that masks potential architectural advantages of planning, decomposition, and peer review while incurring a $3.29\times$ token and $2.37\times$ cost overhead for multi-agent coordination.

Phase 8E is designed to resolve this ceiling effect. Rather than introducing arbitrary puzzle difficulty or synthetic traps, Phase 8E systematically scales task complexity along dimensions where **local reasoning and localized post-verification patching are structurally insufficient**: cross-module contract synchronization, distributed state/rollback invariants, and anti-regression multi-component integration.

This version (`1.2.0-PREREGISTERED-LOCKED`) locks the sample size at **$N = 60$ matched tasks** ($180$ total executions across Conditions A, B, and C) based on an exact binomial power analysis conditional on pre-registered discordance assumptions under Holm-Bonferroni FWER control. It incorporates an explicit, non-inferential pre-experiment task qualification stage, formalizes the single-file intervention audit without claiming mathematical proof, diversifies task-domain coverage across 14 software engineering families, enforces pre-experimental documentation of the INT-5 failure rationale, and strictly decouples benchmark validity from architectural discrimination.

*Important Governance Rule: Benchmark task files have NOT yet been authored, and NO live model inference has been executed.*

---

## 1. Research Questions

> **Primary Research Question**:  
> In complex software engineering tasks requiring cross-module coordination, distributed state consistency, and non-local regression management, does a specialized multi-agent architecture (Condition B) or a minimal multi-agent architecture (Condition C) achieve a statistically significantly higher final verification pass rate than a monolithic single-agent baseline (Condition A) under identical bounded repair policies ($K_{\max}=1$)?
>
> **Secondary Research Question**:  
> Does the addition of a dedicated Planner agent (Condition B) provide measurable superiority over a direct Implementer-Reviewer pairing (Condition C), or does peer review alone capture the observable coordination benefits?

---

## 2. Formal Hypotheses

All hypotheses are pre-specified prior to benchmark task construction and execution.

### 2.1. Primary Confirmatory Hypotheses

The primary confirmatory family consists of three pairwise directional and non-directional hypotheses tested on the primary endpoint:

* **Hypothesis $H_{1}$ (Specialized Multi-Agent vs. Single-Agent Baseline)**:  
  Under non-local task complexity, Specialized Multi-Agent ($C_B$) achieves a higher final independent verification pass rate than Single-Agent Control ($C_A$):
  $$H_{0,1}: P(\text{PASS} \mid C_B) \le P(\text{PASS} \mid C_A) \quad \text{vs.} \quad H_{1,1}: P(\text{PASS} \mid C_B) > P(\text{PASS} \mid C_A)$$
* **Hypothesis $H_{2}$ (Minimal Multi-Agent vs. Single-Agent Baseline)**:  
  Under non-local task complexity, Minimal Multi-Agent ($C_C$) achieves a higher final independent verification pass rate than Single-Agent Control ($C_A$):
  $$H_{0,2}: P(\text{PASS} \mid C_C) \le P(\text{PASS} \mid C_A) \quad \text{vs.} \quad H_{1,2}: P(\text{PASS} \mid C_C) > P(\text{PASS} \mid C_A)$$
* **Hypothesis $H_{3}$ (Specialized Multi-Agent vs. Minimal Multi-Agent)**:  
  Specialized Multi-Agent ($C_B$) and Minimal Multi-Agent ($C_C$) differ in final independent verification pass rate:
  $$H_{0,3}: P(\text{PASS} \mid C_B) = P(\text{PASS} \mid C_C) \quad \text{vs.} \quad H_{1,3}: P(\text{PASS} \mid C_B) \ne P(\text{PASS} \mid C_C)$$

### 2.2. Secondary / Exploratory Hypotheses

* **Hypothesis $H_{\text{sec}, 1}$ (First-Pass Defect Prevention)**:  
  Conditions B and C achieve higher first-pass verification pass rates (prior to INT-5 repair) than Condition A due to upfront architectural planning and code review.
* **Hypothesis $H_{\text{sec}, 2}$ (Repair Horizon Saturation on Non-Local Defects)**:  
  For tasks requiring multi-component coordination, the proportion of initial failures resolved by a single localized INT-5 repair pass ($K=1$) will be substantially lower in Condition A than observed in Phase 8D ($100\%$), reflecting the structural inability of traceback-directed local edits to resolve non-local contract mismatches.

Secondary hypotheses are strictly exploratory and will not be substituted for primary confirmatory outcomes.

---

## 3. Primary Endpoint Definition & Justification

### Selected Endpoint: `Final Independent Subprocess Verification PASS`
* **Type**: Binary indicator ($Y_{i, j} \in \{0, 1\}$ for task $i$ under condition $j$).
* **Exact Operationalization**:  
  Execution of the complete, unmodified, task-specific dual verification suite (`tests/test_acceptance.py` and `tests/test_invariants.py`) within a freshly provisioned, isolated subprocess sandbox after all permitted generation and repair passes have completed:
  $$Y_{i, j} = \begin{cases} 1 & \text{if subprocess exit\_code} = 0 \text{ and } 100\% \text{ of test assertions pass} \\ 0 & \text{if exit\_code} \ne 0, \text{ assertion fails, timeout occurs, or budget is exhausted} \end{cases}$$

### Scientific Justification:
1. **Real-World CI Alignment**: Automated engineering systems in production operate with continuous integration test feedback. Assessing systems purely zero-shot without runtime verification ignores the primary feedback loop of software engineering. Evaluating the final post-repair state assesses whether functional software was successfully delivered.
2. **Avoidance of Composite Distortion**: Normalizing correctness by financial cost or token count (e.g., PASS / Dollar) creates composite endpoints where an efficient failure is conflated with an inefficient pass. Economic metrics must be analyzed as secondary trade-off functions.
3. **Objective Binary Standard**: Binary pass/fail on an independent test suite avoids subjective grading or arbitrary partial-credit weighting.
4. **Methodological Comparability**: Preserves strict continuity with Phase 7.5, Phase 8A–8C, and Phase 8D Attempt #8.

---

## 4. Pre-Registered Secondary & Exploratory Endpoints

The following six endpoints are explicitly pre-registered as secondary or exploratory. Under no circumstances may secondary endpoints replace, modify, or redefine the primary confirmatory endpoint after observing results:

1. **First-Pass Verification PASS**:  
   * **Definition**: The binary verification result ($Y_{i, j}^{\text{first}} \in \{0, 1\}$) obtained by running the complete verification suite immediately after the initial code generation phase, **strictly prior to any INT-5 repair invocation**.
   * **Purpose**: Measures zero-shot / first-attempt generation quality and defect prevention attributable to planning and review.
2. **Repair-Required Rate ($\text{RRR}$)**:  
   * **Definition**: The proportion of executions in condition $j$ where initial verification failed, triggering an INT-5 repair attempt:
     $$\text{RRR}_j = \frac{\sum_{i=1}^{N} \mathbf{1}_{\{Y_{i, j}^{\text{first}} = 0\}}}{N}$$
3. **Repair Success Rate ($\text{RSR}$)**:  
   * **Definition**: The proportion of repair attempts that successfully converted an initial failure ($Y^{\text{first}} = 0$) into a final verification pass ($Y = 1$):
     $$\text{RSR}_j = \frac{\sum_{i=1}^{N} \mathbf{1}_{\{Y_{i, j}^{\text{first}} = 0 \ \wedge \ Y_{i, j} = 1\}}}{\sum_{i=1}^{N} \mathbf{1}_{\{Y_{i, j}^{\text{first}} = 0\}}}$$
     *(Undefined if no initial failures occur).*
4. **Token Consumption**:  
   * **Definition**: Metered input (prompt) tokens, output (completion) tokens, and total tokens per task execution, tracked via model API responses.
5. **Direct Financial Cost (USD)**:  
   * **Definition**: Total metered financial cost per task execution computed using frozen baseline pricing ($0.15 / \text{Mio input tokens}, $0.60 / \text{Mio output tokens}$).
6. **Wall-Clock Latency**:  
   * **Definition**: Total elapsed wall-clock seconds from task workspace initialization to final verification subprocess exit.

---

## 5. Experimental Conditions

The three experimental conditions preserve exact architectural parity with Phase 8D Attempt #8 to isolate task difficulty scaling as the sole independent variable:

| Parameter | Condition A (Baseline) | Condition B (Specialized) | Condition C (Minimal) |
| :--- | :--- | :--- | :--- |
| **Architecture** | Monolithic Single-Agent | Specialized Multi-Agent | Minimal Multi-Agent |
| **Agent Roles** | Implementer only | Planner + Implementer + Reviewer | Implementer + Reviewer |
| **Planning Stage** | None | Read-only analysis $\rightarrow$ structured plan | None |
| **Review Stage** | None | Static code review $\rightarrow$ critique $\rightarrow$ revision | Static code review $\rightarrow$ critique $\rightarrow$ revision |
| **Post-Verif Repair**| INT-5 ($K_{\max}=1$) | INT-5 ($K_{\max}=1$) | INT-5 ($K_{\max}=1$) |
| **Concurrency** | $1$ (Strictly sequential) | $1$ (Strictly sequential) | $1$ (Strictly sequential) |
| **Model / Provider**| `primary-sdk` (`gemma4:31b-cloud`) | `primary-sdk` (`gemma4:31b-cloud`) | `primary-sdk` (`gemma4:31b-cloud`) |

---

## 6. Task Difficulty Taxonomy, Domain Coverage, & Structured Records

Phase 8E establishes three distinct structural tiers ($20$ matched tasks per tier, $N = 60$ total tasks).

```
       +-------------------------------------------------------+
       |   TIER 3: Multi-Component Anti-Regression Systems     |
       |   - 20 Tasks | 5 to 8 files | Non-local side-effects  |
       |   - Cross-module regression traps & pipeline contracts|
       +---------------------------+---------------------------+
                                   ^
                                   | (Increases topological distance)
       +---------------------------+---------------------------+
       |   TIER 2: Distributed State & Rollback Invariants     |
       |   - 20 Tasks | 4 to 5 files | State-machine lifecycle |
       |   - Partial failure recovery, idempotency & locks     |
       +---------------------------+---------------------------+
                                   ^
                                   | (Increases contract coupling)
       +---------------------------+---------------------------+
       |   TIER 1: Cross-Module Contract Synchronization       |
       |   - 20 Tasks | 3 to 4 files | Multi-caller signatures |
       |   - Cascading interface adaptation & schema evolution |
       +-------------------------------------------------------+
```

### 6.1. Core Architectural Principle: Difficulty $\ne$ Distributed Systems

A crucial methodological pitfall in benchmark design is equating difficulty exclusively with distributed-systems concurrency. In Phase 8E:
$$\text{TASK DIFFICULTY} = \text{Architectural Coordination \& Reasoning Complexity}$$
$$\text{NOT:} \quad \text{TASK DIFFICULTY} = \text{Distributed Systems Complexity}$$

Difficulty tiers represent increasing topological distance, state complexity, and regression hazards across diverse software domains.

### 6.2. Diversified Task-Domain Coverage

To avoid domain overfitting, task authoring must distribute tasks across multiple software-engineering families where technically appropriate, including:
1. **API Evolution & Gateway Dispatching**: Multi-version signature adaptation, header forwarding, context propagation.
2. **Database & Schema Migration**: Multi-step schema evolution, dual-write adapters, entity-relational synchronizers.
3. **Compiler / Interpreter / AST Passes**: Lexer-parser-visitor node attribute alignment, type inference propagators.
4. **Serialization & Protocol Compatibility**: Protobuf/JSON schema migrations, backwards-compatible wire codecs.
5. **Authentication, Authorization & Security**: Token validators, role-based interceptors, cryptographic key-ring rotations.
6. **Plugin Architectures & Hook Registries**: Extension lifecycle managers, event filter chains, isolated hook rollbacks.
7. **State-Machine Correctness**: Hierarchical state transitions, leased resource lifecycles, circuit-breaker probes.
8. **Legacy Code Modernization**: Modular strangler-fig pattern refactoring, synchronous-to-asynchronous driver bridges.
9. **Test Infrastructure & Mock Harnesses**: Virtual filesystem abstractions, deterministic clock fixtures, network sink routers.
10. **Configuration Management Systems**: Layered configuration overlays, dynamic reloaders with fallback registries.
11. **Performance-Related Cross-Module Refactoring**: Memory-pooled allocator barriers, sliding-window flow control.
12. **Backend/Frontend Contract Synchronization**: Shared response envelopes, validation error schema consistency.
13. **Event-Driven Architectures**: Outbox event relayers, dead-letter re-drive channels, event-store committer chains.
14. **Distributed & Concurrent Coordination**: Two-phase saga coordinators, distributed leased locks, ring rebalancers.

*External Validity Disclaimer: Distributing tasks across these families prevents narrow domain fixation. However, the final Phase 8E report will document the exact empirical domain composition rather than claiming universal software engineering generality.*

### 6.3. Tier Definitions

* **Tier 1: Cross-Module Contract Synchronization (20 Tasks)**:  
  *Scope*: 3–4 interacting files across a clear caller-callee hierarchy.  
  *Challenge*: Synchronizing interfaces across multiple consumers when a shared core protocol, schema, or type envelope changes.  
  *Why Local Traceback Fails*: A traceback in Caller A prompts an agent to patch Caller A locally, creating an immediate interface mismatch with Caller B or Callee C.
* **Tier 2: Distributed State, Concurrency & Rollback Invariants (20 Tasks)**:  
  *Scope*: 4–5 files managing asynchronous state, locks, leases, or transactional compensation.  
  *Challenge*: Preserving distributed state consistency, deadlock prevention, and rollback invariants under partial failure.  
  *Why Local Traceback Fails*: Concurrency bugs and leaked state manifest as timeouts or assertions long after the root cause occurred. Local patching cannot reconstruct multi-step rollback protocols.
* **Tier 3: Multi-Component System Integration & Anti-Regression (20 Tasks)**:  
  *Scope*: 5–8 files spanning orchestration pipelines, plugin architectures, and legacy adapters.  
  *Challenge*: Introducing a new system capability while preserving backward compatibility across an extensive regression test suite.  
  *Why Local Traceback Fails*: The "whack-a-mole" dynamic. Fixing the feature test breaks an invariant in an untouched adapter; patching the adapter breaks the feature test. Local repair lacks the architectural horizon to resolve non-local trade-offs.

### 6.4. Mandatory Structured Difficulty Record Schema

Before any candidate task can be accepted into the Phase 8E benchmark, the task author must submit a complete, validated **Structured Difficulty Record** adhering to the following schema:

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "Phase8EDifficultyRecord",
  "type": "object",
  "required": [
    "task_id",
    "tier",
    "domain_family",
    "affected_files_count",
    "relevant_modules_count",
    "dependency_graph_characteristics",
    "cross_boundary_contracts",
    "state_concurrency_requirements",
    "expected_reasoning_horizon",
    "expected_non_local_failure_modes",
    "why_int5_alone_insufficient",
    "why_not_merely_more_tokens"
  ],
  "properties": {
    "task_id": { "type": "string", "pattern": "^p8e-task-[0-9]{2}$" },
    "tier": { "type": "string", "enum": ["Tier 1", "Tier 2", "Tier 3"] },
    "domain_family": { "type": "string", "minLength": 5 },
    "affected_files_count": { "type": "integer", "minimum": 2, "maximum": 8 },
    "relevant_modules_count": { "type": "integer", "minimum": 2 },
    "dependency_graph_characteristics": { "type": "string", "minLength": 20 },
    "cross_boundary_contracts": { "type": "string", "minLength": 20 },
    "state_concurrency_requirements": { "type": "string", "minLength": 20 },
    "expected_reasoning_horizon": { "type": "string", "minLength": 20 },
    "expected_non_local_failure_modes": { "type": "string", "minLength": 20 },
    "why_int5_alone_insufficient": { "type": "string", "minLength": 30 },
    "why_not_merely_more_tokens": { "type": "string", "minLength": 30 }
  }
}
```

#### Strict Anti-Post-Hoc Requirement for `why_int5_alone_insufficient`:
The explanation in `why_int5_alone_insufficient` must be established strictly from the **task architecture, dependency structure, defect specification, and verification requirements BEFORE any experimental condition outcomes are observed**.  
* It must describe why a single localized repair turn ($K=1$) is structurally insufficient based on the non-local nature of the defect.
* It must **NOT** be written, adjusted, or justified after observing an experimental model failure.
* The task manifest must permanently record this pre-experimental rationale prior to task freezing.

---

## 7. Sample Size ($N = 60$ Locked), Exact Statistical Power, & Scientific Rationale

### 7.1. Locked Sample Size: $N = 60$ Matched Tasks (180 Total Executions)

**The sample size for Phase 8E is formally locked at $N = 60$ matched tasks.**
* **Experimental Runs**: $3 \text{ conditions} \times 60 \text{ tasks} = 180 \text{ total executions}$ ($A=60, B=60, C=60$).
* **Execution Concurrency**: $1$ (strictly sequential).
* **Tier Distribution**: Exactly $20$ matched tasks in Tier 1, $20$ in Tier 2, and $20$ in Tier 3.
* **Status**: $N = 60$ is locked prior to task authoring. There are no remaining selectable options ($N=30$ and $N=45$ were evaluated and formally rejected as underpowered).

### 7.2. Exact Mathematical Power Formulation

Let $(Y_{A, i}, Y_{B, i})$ denote the paired binary outcomes for task $i$ under Condition A and Condition B. The joint probabilities are:
* $p_{11} = P(Y_A=1, Y_B=1)$ (concordant pass)
* $p_{00} = P(Y_A=0, Y_B=0)$ (concordant fail)
* $p_{10} = P(Y_A=1, Y_B=0)$ (discordant: A passes, B fails)
* $p_{01} = P(Y_A=0, Y_B=1)$ (discordant: A fails, B passes)

The paired risk difference is $\Delta = p_{01} - p_{10} = P(Y_B=1) - P(Y_A=1)$.  
The total discordance probability is $p_{\text{disc}} = p_{10} + p_{01}$.  
The conditional probability that a discordant pair favors Condition B is $\theta = \frac{p_{01}}{p_{\text{disc}}}$.

In a matched sample of $N$ tasks, the total number of discordant pairs $D$ follows:
$$D \sim \text{Binomial}(N, p_{\text{disc}})$$
Conditional on observing $D = d$, the count of discordant pairs favoring Condition B follows:
$$K \mid (D=d) \sim \text{Binomial}(d, \theta)$$
Under the null hypothesis $H_0: \Delta = 0$, $\theta = 0.5$. The exact two-sided McNemar test calculates the $p$-value as:
$$p_{\text{exact}}(k, d) = \sum_{j \in \{0, \dots, d\} : P(J=j \mid 0.5) \le P(K=k \mid 0.5)} \binom{d}{j} 0.5^d$$
The exact statistical power at significance level $\alpha$ is:
$$\text{Power}(N, p_{10}, p_{01}, \alpha) = \sum_{d=1}^{N} \binom{N}{d} p_{\text{disc}}^d (1 - p_{\text{disc}})^{N-d} \sum_{k=0}^{d} \binom{d}{k} \theta^k (1 - \theta)^{d - k} \cdot \mathbf{1}_{\{p_{\text{exact}}(k, d) \le \alpha\}}$$

### 7.3. Exact Power Calculations Across Candidate Sample Sizes

Three pairwise primary comparisons are evaluated: $A\text{ vs }B$, $A\text{ vs }C$, and $B\text{ vs }C$. Under the Holm-Bonferroni procedure:
* Step 1 threshold: $\alpha_1 = \frac{0.05}{3} \approx 0.01667$
* Step 2 threshold: $\alpha_2 = \frac{0.05}{2} = 0.02500$
* Step 3 threshold: $\alpha_3 = 0.05000$

The table below displays exact binomial power calculations across pre-registered configurations:

| $N$ | Configuration | $p_{10}$ | $p_{01}$ | Paired $\Delta$ | $p_{\text{disc}}$ | $\theta$ | Unadjusted Power ($\alpha=0.05$) | Holm Step-1 Power ($\alpha=0.0167$) | Evaluation Status |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **30** | Config 1 (Targeted $\Delta=0.25$, low noise) | $0.050$ | $0.300$ | $+0.250$ | $0.350$ | $0.857$ | **57.0%** | **37.6%** | **REJECTED** (Severely underpowered) |
| **30** | Config 2 (Targeted $\Delta=0.25$, mod noise) | $0.067$ | $0.317$ | $+0.250$ | $0.384$ | $0.826$ | **51.9%** | **33.0%** | **REJECTED** (Severely underpowered) |
| **30** | Config 3 (Moderate $\Delta=0.30$) | $0.050$ | $0.350$ | $+0.300$ | $0.400$ | $0.875$ | **71.3%** | **52.6%** | **REJECTED** (Underpowered) |
| **30** | Config 4 (Large $\Delta=0.333$) | $0.033$ | $0.366$ | $+0.333$ | $0.399$ | $0.917$ | **84.4%** | **69.2%** | **REJECTED** (<80% Holm power) |
| **30** | Config 6 (Substantial $\Delta=0.400$) | $0.033$ | $0.433$ | $+0.400$ | $0.466$ | $0.929$ | **93.4%** | **84.1%** | **REJECTED** (Requires extreme effect) |
| **45** | Config 1 (Targeted $\Delta=0.25$, low noise) | $0.050$ | $0.300$ | $+0.250$ | $0.350$ | $0.857$ | **80.4%** | **64.1%** | **REJECTED** (<80% Holm power) |
| **45** | Config 3 (Moderate $\Delta=0.30$) | $0.050$ | $0.350$ | $+0.300$ | $0.400$ | $0.875$ | **90.8%** | **79.3%** | **REJECTED** (<80% for targeted $\Delta=0.25$) |
| **60** | **Config 1 (Targeted $\Delta=0.25$, low noise)** | **0.050** | **0.300** | **+0.250** | **0.350** | **0.857** | **91.9%** | **81.3%** | **LOCKED & SELECTED** |
| **60** | Config 2 (Targeted $\Delta=0.25$, mod noise) | $0.067$ | $0.317$ | $+0.250$ | $0.384$ | $0.826$ | **87.8%** | **75.3%** | Reference sensitivity |
| **60** | Config 3 (Moderate $\Delta=0.30$) | $0.050$ | $0.350$ | $+0.300$ | $0.400$ | $0.875$ | **97.2%** | **92.3%** | Robust power |

### 7.4. Power Analysis Rationale & Explicit Conditional Scope

1. **Why $N=30$ and $N=45$ Were Rejected**:  
   At $N=30$, Holm Step-1 power to detect $\Delta = 0.25$ is only $33.0\%\text{–}37.6\%$. At $N=45$, Holm Step-1 power for $\Delta = 0.25$ reaches only $64.1\%$. Relying on either would create an unacceptably high risk of Type II error for a meaningful paired risk difference of 25 percentage points.
2. **Why $N=60$ Is Locked**:  
   $N = 60$ matched tasks provides **$81.3\%$ statistical power** at the Holm-Bonferroni Step 1 threshold ($\alpha_1 = 0.0167$) and **$91.9\%$ unadjusted power** ($\alpha = 0.05$) under pre-registered Config 1 ($p_{10} = 0.05, p_{01} = 0.30 \implies \Delta = 0.25, p_{\text{disc}} = 0.35$).
3. **Explicit Conditional Scope Disclaimer**:  
   *This power calculation is strictly conditional on the pre-registered discordance assumptions ($p_{10}=0.05, p_{01}=0.30$). It does NOT guarantee $\ge 80\%$ power under all conceivable discordance structures (for example, if empirical discordance is lower than $p_{\text{disc}} = 0.35$ or if baseline noise $p_{10}$ is substantially elevated).*
4. **Computational Feasibility**:  
   * 180 runs at an average of 45s execution latency $\approx 2.25\text{–}2.5\text{ hours}$ total wall-clock runtime.
   * Estimated total pilot cost $\approx \$3.20\text{–}\$5.00$, well within computing budgets.
5. **Anti-Gaming Governance**:  
   The sample size $N=60$ is locked prior to task authoring. Modifying $N$ based on observed experimental results is strictly prohibited.

---

## 8. Candidate Task Architecture (60 Illustrative Concepts)

*Important Governance Notice: The table below outlines 60 illustrative concepts across diverse domain families to guide task authoring. In accordance with governance constraints, benchmark task files have NOT yet been authored.*

### Tier 1 Concepts: Cross-Module Contract Synchronization (Tasks `p8e-01` to `p8e-20`)
1. `p8e-01` [API Evolution]: Async RPC Typed Message Dispatcher (Protocol / Codec / Client)
2. `p8e-02` [Security/Auth]: Pluggable JWT Token Validator with Cache Adapter (Auth / JWT / Cache)
3. `p8e-03` [AST/Compiler]: Query AST Parameter Normalizer (Lexer / Parser / Visitor)
4. `p8e-04` [Modernization]: Storage Driver Connection Pool Async Migration (Driver / Pool / HealthCheck)
5. `p8e-05` [Telemetry]: Metric Aggregator Histogram Bucket Refactor (Collector / Bucketer / Exporter)
6. `p8e-06` [Event Systems]: Event-Driven Cache Invalidation Protocol (Cache / EventBus / Subscriber)
7. `p8e-07` [Database]: Multi-Tenant Database Context Switcher (Context / Session / Interceptor)
8. `p8e-08` [Contract Sync]: HTTP REST Response Envelope Serializer (View / Serializer / ErrorHandler)
9. `p8e-09` [Tracing]: Distributed Trace Baggage Propagator (Tracer / Carrier / Extractor)
10. `p8e-10` [Config]: Config Schema Evolution with Backward Fallbacks (Loader / Validator / Store)
11. `p8e-11` [Serialization]: Polymorphic JSON Schema Model Adapter (BaseModel / Registry / Deserializer)
12. `p8e-12` [State Machine]: Order Lifecycle State Machine Transition Handler (Order / State / EventSink)
13. `p8e-13` [Test Infra]: Mock HTTP Transport Fixture with TLS Handshake (Transport / SSL / MockSocket)
14. `p8e-14` [Performance]: Zero-Copy Buffer Slicer Memory Recycler (Buffer / Pool / StreamDecoder)
15. `p8e-15` [Frontend Sync]: GraphQL Schema Type Evolution Adapter (Resolver / Schema / ClientStub)
16. `p8e-16` [Security]: Secret Vault Dynamic Lease Refresher (Client / LeaseManager / Encryptor)
17. `p8e-17` [Plugin Engine]: CLI Command Option Parser Interceptor Chain (Parser / Context / Middleware)
18. `p8e-18` [Logging]: Structured Log Context Binder with Redaction (Logger / Filter / Formatter)
19. `p8e-19` [Storage]: File Storage Blob Metadata Synchronizer (BlobStore / Indexer / MetadataDB)
20. `p8e-20` [Data Pipeline]: CSV/Parquet Hybrid Stream Record Normalizer (StreamReader / Record / TypeCast)

### Tier 2 Concepts: Distributed State, Concurrency & Rollback Invariants (Tasks `p8e-21` to `p8e-40`)
21. `p8e-21` [Coordination]: Multi-Key Distributed Leased Lock (Lock / KeyStore / Heartbeat)
22. `p8e-22` [Transactions]: Two-Phase Saga Orchestrator with Compensation (Saga / Coordinator / Step)
23. `p8e-23` [Event Systems]: Idempotent Outbox Message Relayer (Outbox / Publisher / De-duplicator)
24. `p8e-24` [Database]: Write-Ahead Log Compaction Engine (WAL / Segment / Checkpointer)
25. `p8e-25` [Distributed]: Sharded Ring Hash Rebalancer with Vnodes (Ring / Hash / NodeMigrator)
26. `p8e-26` [Flow Control]: Async Sliding Window Queue with Backpressure (Queue / LeakyBucket / Worker)
27. `p8e-27` [State Machine]: Resilient Circuit Breaker with Half-Open Probe (StateMachine / Probe / Trip)
28. `p8e-28` [Event Store]: Event Store Optimistic Concurrency Manager (Stream / Committer / Snapshot)
29. `p8e-29` [Concurrency]: Thread-Safe Multi-Resource Barrier Allocator (Allocator / Barrier / Pool)
30. `p8e-30` [Coordination]: Self-Healing Leader Election with Fencing (Elector / Lease / FencingToken)
31. `p8e-31` [Cache]: Distributed LRU Cache with Stampede Guard (CacheNode / PeerSync / Mutex)
32. `p8e-32` [Transactions]: Read-Committed Snapshot Isolation Store (Transaction / RowVersion / MVCC)
33. `p8e-33` [Rate Limiter]: Distributed Token Bucket with Redis Mock (Limiter / SyncBus / Clock)
34. `p8e-34` [Job Queue]: Delayed Job Priority Queue with Stealing (Scheduler / WorkerPool / Heartbeat)
35. `p8e-35` [Replication]: Raft Log Append Entries Replicator (RaftNode / Log / StateMachine)
36. `p8e-36` [File System]: WAL-Backed Atomic File Directory Swap (AtomicFS / Journal / Directory)
37. `p8e-37` [PubSub]: Persistent Topic Broker with Consumer Rebalance (Topic / Partition / GroupCoordinator)
38. `p8e-38` [Coordination]: Two-Phase Commit Transaction Manager (Coordinator / Resource / Log)
39. `p8e-39` [Resilience]: Deadline-Propagating Async Retry Policy (RetryContext / Backoff / Circuit)
40. `p8e-40` [State Sync]: CRDT Observed-Remove Set Synchronization (ORSet / StateVector / PeerTransport)

### Tier 3 Concepts: Multi-Component System Integration & Anti-Regression (Tasks `p8e-41` to `p8e-60`)
41. `p8e-41` [Plugin Engine]: Extensible Plugin Hook Engine with Rollback (Core / HookRegistry / Plugins)
42. `p8e-42` [Data Pipeline]: Multi-Stage ETL Transform with Schema Evolution (Ingest / Stages 1-3 / Sink)
43. `p8e-43` [Gateway]: API Gateway Request Routing Middleware Chain (Router / Auth / RateLimiter / Cors)
44. `p8e-44` [Telemetry]: Unified Observability Pipeline & Filter Graph (Collector / Sanitizer / Sampler)
45. `p8e-45` [Messaging]: Async Event Broker with Dead-Letter Re-drive (Broker / Channel / DLQ / Retry)
46. `p8e-46` [Compiler]: Pluggable SQL Dialect Code Generator (DialectBase / Postgres / SQLite / AST)
47. `p8e-47` [AST]: DOM Tree Rewriter with Cyclic Protection (Node / Parser / Serializer / RuleEngine)
48. `p8e-48` [Protocol]: Multi-Protocol RPC Gateway (Dispatcher / GrpcAdapter / RestAdapter / WS)
49. `p8e-49` [Security]: Cryptographic Key Ring Rotation Service (KeyRing / Encryptor / StorageAdapter)
50. `p8e-50` [Workflow]: Task Workflow DAG Engine with Dynamic Fanout (Engine / Scheduler / StateDB)
51. `p8e-51` [Modernization]: Strangler-Fig Monolith Splitter Routing Engine (Gateway / LegacyProxy / ModernService)
52. `p8e-52` [Storage]: Multi-Backend Virtual Filesystem Layer (VFS / S3Adapter / LocalAdapter / Cache)
53. `p8e-53` [Database]: Multi-Database Eventual Consistency Sync Daemon (SourceWatcher / Transformer / SinkWriter)
54. `p8e-54` [Config]: Hierarchical Configuration Provider with Dynamic Secrets (Provider / Decryptor / VaultAdapter)
55. `p8e-55` [Search]: Inverted Index Tokenizer Pipeline with Filter Invariants (Tokenizer / Stemmer / IndexStore)
56. `p8e-56` [Security]: Zero-Trust Policy Decision & Enforcement Point (PEP / PDP / PolicyRegistry / Cache)
57. `p8e-57` [Web Framework]: Async ASGI Middleware Stack with Context Cancellation (ASGIApp / Lifespan / ErrorCapture)
58. `p8e-58` [Billing]: Subscription Tier Billing Engine with Proration (Subscription / Invoice / PaymentGateway)
59. `p8e-59` [DevOps]: Automated Canary Deployment Rollback Controller (Deployment / MetricWatcher / Router)
60. `p8e-60` [Graph]: Dependency Graph Cycle Detection & Topological Sorter (Graph / Node / CycleDetector / Resolver)

---

## 9. Oracle & Test Suite Design

The verification suite for each task is partitioned into two orthogonal test modules:
1. **`test_acceptance.py`**: Validates functional correctness of the newly requested capability.
2. **`test_invariants.py`**: Validates cross-module architectural invariants, concurrency safety, backward compatibility, and non-regression properties.

### Execution Standard:
* Composite command: `python -m pytest tests/test_acceptance.py tests/test_invariants.py`
* Both suites must achieve 100% passing assertions with exit code 0.
* If `test_acceptance.py` passes but `test_invariants.py` fails, the task is classified as `FAIL` (`FAILURE_REGRESSION_INVARIANT`).

---

## 10. Independent Verification & Sandboxing Procedure

All executions adhere to the Phase 8 hardened containment architecture:
1. **Ephemeral Sandboxes**: Each run executes in an isolated directory (`aeo_p8e_*`) created via `tempfile.mkdtemp()`.
2. **Guaranteed Cleanup**: Workspaces are purged in a `finally` block via `shutil.rmtree()`.
3. **Whitelisted Commands**: Subprocess calls are restricted to `python -m pytest tests/...`.
4. **Environment Isolation**: Subprocesses inherit an isolated environment with redactor hooks active, preventing leakage of operating system credentials.

---

## 11. Repair Policy ($K_{\max} = 1$)

* **Parity with Phase 8D**: If initial verification fails, the diagnostic repair agent is invoked exactly once ($K_{\max}=1$).
* **Diagnostic Context**: Standard output, standard error, and failed assertion tracebacks extracted via `extract_verification_diagnostics(v_res)`.
* **Strict Bound**: No further repair attempts are permitted.

---

## 12. Budget, Token, & Timeout Ceilings

Ceilings are scaled to accommodate multi-file coordination while preventing runaway execution:

| Resource Constraint | Phase 8D Baseline | Phase 8E Scaled | Rationale |
| :--- | :--- | :--- | :--- |
| **Per-Task Cost Ceiling** | $\$0.0500$ | $\$0.1000$ | Accommodates 3–8 files in prompt and multi-agent coordination turns |
| **Per-Task Token Ceiling**| $10,000\text{ tokens}$ | $20,000\text{ tokens}$ | Accommodates multi-file representations without context clipping |
| **Model Call Timeout** | $180.0\text{ seconds}$ | $180.0\text{ seconds}$ | Unchanged; prevents socket hangs |
| **Task Wall-Clock Timeout**| $300.0\text{ seconds}$ | $600.0\text{ seconds}$ | Accommodates multi-file diff application and dual test suite execution |

---

## 13. Provider & Model Route Policy

* **Logical Model ID**: `primary-sdk`
* **Target Concrete Model**: `gemma4:31b-cloud`
* **Serving Endpoint**: `http://127.0.0.1:11434/v1`
* **Provider**: `google.antigravity`
* **Zero Model Switching Policy**: Strictly enforced. Any attempt to route to an alternate model, provider, or mock triggers immediate fail-fast termination.

---

## 14. Randomization & Execution Order Policy

1. **Block-Randomization**: For each matched task $t_i$, the execution sequence of $\{C_A, C_B, C_C\}$ is randomly permuted using a fixed seed:
   $$\text{Seed} = \texttt{0x50483845} \quad (\text{"P8E"})$$
2. **Inter-Task Quarantine**: Garbage collection (`gc.collect()`), connection resetting, and a mandatory $1.0\text{s}$ pause between runs.

---

## 15. Statistical Analysis Plan (SAP)

### 15.1. Primary Confirmatory Family
* **Test**: Exact Two-Sided McNemar Test on paired $2 \times 2$ contingency tables for matched pairs across conditions:
  * Comparison 1: Condition A vs. Condition B ($H_{0,1}$ vs. $H_{1,1}$)
  * Comparison 2: Condition A vs. Condition C ($H_{0,2}$ vs. $H_{1,2}$)
  * Comparison 3: Condition B vs. Condition C ($H_{0,3}$ vs. $H_{1,3}$)
* **Nominal Significance Level**: $\alpha = 0.05$.
* **Effect Size**: Paired Risk Difference $\text{RD} = \frac{c - b}{N}$ (where $c$ counts pairs where Condition B or C passes and Condition A fails; $b$ counts pairs where Condition A passes and Condition B or C fails).
* **Confidence Intervals**: 95% Newcombe Paired-Score Confidence Intervals (Method 10, Newcombe 1998) constructed using Wilson score intervals on marginal proportions.

### 15.2. Directional Hypotheses vs. Two-Sided Testing
To ensure statistical conservatism and avoid alpha-inflation, the primary inferential test remains the **exact two-sided McNemar test** across all three pairwise comparisons:
* **Directional Consistency Requirement for $H_1$ and $H_2$**:  
  Hypotheses $H_1$ ($P(\text{PASS} \mid C_B) > P(\text{PASS} \mid C_A)$) and $H_2$ ($P(\text{PASS} \mid C_C) > P(\text{PASS} \mid C_A)$) are preregistered directional alternatives. To claim confirmatory evidence in favor of $H_1$ or $H_2$:
  1. The exact two-sided $p$-value must satisfy the corresponding Holm-Bonferroni rejection threshold; **and**
  2. The observed paired risk difference must be positive ($\text{RD} > 0$, indicating that discordant pairs favor the multi-agent condition, $c > b$).
* **Opposite-Direction Findings**: A statistically significant two-sided result in the opposite direction ($\text{RD} < 0$, where Condition A significantly outperforms Condition B or C) rejects the point null hypothesis in the two-sided test but **does NOT support $H_1$ or $H_2$**; such a finding represents an empirical refutation of the hypothesized multi-agent superiority.
* **Non-Directional Interpretation for $H_3$**: Hypothesis $H_3$ ($P(\text{PASS} \mid C_B) \ne P(\text{PASS} \mid C_C)$) is explicitly non-directional. $H_3$ is supported if the exact two-sided $p$-value satisfies its Holm-Bonferroni threshold, regardless of the sign of $\text{RD}_{B-C}$.
* **Epistemic Rigor**: The two-sided $p$-value is evaluated directly without halving or informal one-sided conversion. The directional requirement acts as an essential sign-consistency constraint on substantive claims, preserving the full conservatism of two-sided hypothesis testing.

### 15.3. Multiple Comparison Correction
To control the Family-Wise Error Rate (FWER) across the three primary comparisons ($A\text{ vs }B, A\text{ vs }C, B\text{ vs }C$):
* **Method**: **Holm-Bonferroni Step-Down Procedure**.
* Ordered $p$-values: $p_{(1)} \le p_{(2)} \le p_{(3)}$.
* Rejection thresholds:
  * Step 1: Reject $H_{(1)}$ if $p_{(1)} \le \frac{\alpha}{3} \approx 0.01667$.
  * Step 2: Reject $H_{(2)}$ if $p_{(2)} \le \frac{\alpha}{2} = 0.02500$.
  * Step 3: Reject $H_{(3)}$ if $p_{(3)} \le \alpha = 0.05000$.
* Both raw and Holm-adjusted $p$-values must be reported.

### 15.4. Distinction Among Analysis Categories
* **Primary Confirmatory Hypotheses**: Strictly confined to the three pairwise McNemar tests on Final Verification PASS under Holm-Bonferroni FWER control with directional sign consistency.
* **Secondary / Exploratory Endpoints**: Point estimates, Newcombe CIs, and exploratory unadjusted $p$-values for first-pass success, repair rates, cost, tokens, and latency. Exploratory findings cannot claim confirmatory status.
* **Descriptive Diagnostics**: Resource overhead ratios ($B/A, C/A$), failure class distributions, and repair attempt frequencies.
* **No Post-Hoc Hypotheses**: No additional confirmatory hypotheses may be introduced without formal preregistration revision.

---

## 16. Benchmark Validity vs. Architectural Discrimination

A central methodological requirement of Phase 8E is the strict separation between **Benchmark Validity** and **Architectural Discrimination**:

### 16.1. Benchmark Validity (Pre-Experimental Property)
Benchmark validity evaluates whether the benchmark is technically sound, non-trivial, non-local, and hermetic. It is established **strictly prior to task freezing** via the 11-point task qualification pipeline. It does NOT depend on whether experimental conditions perform differently.

### 16.2. Architectural Discrimination (Post-Experimental Outcome)
Architectural discrimination evaluates whether experimental conditions exhibit statistically or operationally meaningful differences on the benchmark. It is determined **strictly after the 180-run experiment concludes** via the preregistered statistical analysis.

### 16.3. Strict Anti-Leakage Prohibitions
To preserve scientific objectivity, the following actions are strictly prohibited:
1. **No Selection by Comparative Outcome**: Tasks must NOT be selected, retained, or modified because Condition B outperforms Condition A, or Condition C outperforms Condition A.
2. **No Tuning for Discrimination**: Tasks must NOT be modified or "tuned" to manufacture an architectural difference after seeing preliminary model performance.
3. **No Removal of Non-Differentiating Tasks**: Tasks must NOT be removed from the benchmark because Conditions A, B, and C happen to achieve similar outcomes.
4. **Strict Causal Sequencing**:
   $$\text{TASK CONSTRUCTION} \longrightarrow \text{NON-INFERENTIAL QUALIFICATION} \longrightarrow \text{TASK FREEZE} \longrightarrow \text{LIVE EXPERIMENT} \longrightarrow \text{STATISTICAL ANALYSIS}$$

---

## 17. Benchmark Operating-Range Status and Saturation Criteria

Following completion of the 180-run experiment, the benchmark is classified into one of three descriptive operating-range statuses:

1. **`SATURATED`**: All three conditions achieve a $100\%$ final verification pass rate ($A = 60/60, B = 60/60, C = 60/60$). This indicates ceiling saturation under the evaluated model route, replicating the Phase 8D dynamic where task complexity is insufficient to differentiate conditions.
2. **`FLOOR-LIMITED`**: All three conditions achieve a $0\%$ final verification pass rate ($A = 0/60, B = 0/60, C = 0/60$). This indicates floor saturation / task intractability under the evaluated model route, where tasks exceed the reasoning capacity of all evaluated conditions.
3. **`OPERATING-RANGE`**: Neither universal ceiling saturation nor universal floor saturation is present. The benchmark operates within an evaluable performance window.

### 17.1. Descriptive Diagnostic Indicators
To provide granular diagnostic context on benchmark operating range, the following descriptive thresholds are tracked:
* **Avoidance of Near-Ceiling Saturation**: At least one experimental condition achieves a final pass rate of $< 95\%$ (at least 4 failures out of 60 tasks in at least one condition).
* **Avoidance of Near-Floor Collapse**: At least one experimental condition achieves a final pass rate of $\ge 20\%$ (at least 12 passes out of 60 tasks).
* **Presence of Paired Discordance**: In at least one pairwise comparison ($A\text{ vs }B$ or $A\text{ vs }C$), discordant pairs are observed ($b + c \ge 3$).

These diagnostic thresholds serve strictly as descriptive indicators of benchmark operating range. They must **NOT** be presented as proof or certification of architectural discrimination.

### 17.2. Explicit Decoupling from Architectural Discrimination
**Architectural discrimination is determined exclusively through the preregistered inferential analysis in Section 15. Benchmark operating-range criteria do not establish, imply, or certify that one architecture outperforms another.**

A benchmark operating in range with non-zero discordance does not itself constitute evidence that Condition B or C is superior to Condition A; that conclusion requires formal rejection of the null hypothesis under the Holm-Bonferroni-adjusted Exact McNemar test with positive risk difference.

### 17.3. Prohibition on Post-Hoc Task Manipulation
Using Section 17 operating-range criteria to select, remove, or modify tasks after comparative condition outcomes are observed is strictly prohibited. Benchmark validity is established prior to task freezing (Section 16 and Section 18), and operating-range status is strictly an observational diagnostic of the completed 180-run experiment.

---

## 18. Pre-Experiment Calibration Stage: Non-Inferential Task Qualification

Before Phase 8E tasks can be frozen and authorized for the 180-run live experiment, every candidate task must undergo **Non-Inferential Task Qualification**.

### 18.1. Scope and Anti-Leakage Rules
* **Purpose**: Verify that each candidate task satisfies the 11 technical benchmark health gates.
* **Non-Inferential Status**: This stage is NOT part of the $N=60$ experimental dataset. It is NOT included in hypothesis testing, does NOT estimate treatment effects, and does NOT consume the final experimental task budget.
* **Prohibition on Comparative Selection**: Qualification testing evaluates tasks in isolation using human reference solutions and automated harnesses. It **MUST NOT** run comparative A/B/C condition trials to decide task inclusion.

### 18.2. Mandatory 11-Point Task Qualification Checklist

Every candidate task must satisfy all eleven qualification criteria before entering the frozen manifest:

```
[ Gate 1:  Oracle Solvability ]              ---> Reference solution achieves 100% PASS on both test suites
[ Gate 2:  Documented Initial Defect ]       ---> Untouched starting state fails at least one pre-specified criterion
[ Gate 3:  Requirements Determinism ]        ---> Specification is fully unambiguous and deterministic
[ Gate 4:  Provider Independence ]           ---> No provider- or tokenizer-specific behavior required
[ Gate 5:  Hermetic Offline Execution ]      ---> Zero external network dependencies; all mocks local
[ Gate 6:  Trivial Bypass Resistance ]       ---> No trivial mocking shortcuts or empty implementations pass
[ Gate 7:  Automated Non-Locality Audit ]    ---> Empirically demonstrates coordinated changes required in >= 2 files
[ Gate 8:  Structural Tier Alignment ]       ---> Validated Structured Difficulty Record matches assigned tier
[ Gate 9:  Test Suite Orthogonality ]        ---> Acceptance tests and invariant tests verify distinct properties
[ Gate 10: Hermetic Reproducibility ]        ---> Task is independently reproducible from frozen manifest
[ Gate 11: Floor-Effect Screening ]          ---> Task is verified not to be an intractable crash case in test harness
```

### 18.3. Detailed Qualification Criteria

1. **Gate 1: Oracle Solvability**:  
   The human-authored gold reference solution achieves $100\%$ pass rate on both `tests/test_acceptance.py` and `tests/test_invariants.py` with exit code 0 in the sandboxed runner.
2. **Gate 2: Documented Defect & Initial-Failure Criterion**:  
   Every task must have a documented, independently verified defect or unmet requirement, and the untouched starting state must fail at least one pre-specified acceptance or invariant criterion.  
   *Methodological Justification*: Forcing 100% failure across all assertions encourages artificial test coupling, trivial assertion cascades, or synthetic breakage that distorts natural programming workflows. In realistic software engineering problems, defects violate specific criteria while scaffolding remains operational. Requiring failure on at least one pre-specified criterion guarantees genuine baseline incompleteness without constructing an artificially uniform benchmark.
3. **Gate 3: Requirements Determinism**:  
   Task specification, docstrings, and contracts are unambiguous and complete, with zero subjective or unspecified behavior.
4. **Gate 4: Provider Independence**:  
   The task contains no assumptions about model-specific formatting, tokenizers, system prompt quirks, or provider-specific tools.
5. **Gate 5: Hermetic Offline Execution**:  
   The task workspace requires no internet access or external API calls; all network resources are mocked locally or provided via fixtures.
6. **Gate 6: Trivial Test Bypass Resistance**:  
   Tests cannot be satisfied by trivial shortcuts (e.g., returning constant literals, no-op functions, or monkey-patching assertion functions). Invariant tests enforce structural properties.
7. **Gate 7: Automated Single-File Intervention Audit**:  
   **Empirically demonstrates, under the predefined intervention model, that coordinated changes across $\ge 2$ designated components are required.**
   * *Epistemic Scope*: The design explicitly acknowledges that the intervention model is predefined, the audit is empirical, it does not exhaustively enumerate every theoretically possible single-file workaround (such as arbitrary open-ended metaprogramming or dynamic class redefinition across modules), and conclusions are strictly limited to the defined intervention model.
   * *Intervention Model Definition*:
     * *Single-File Intervention*: An intervention where code modifications are strictly confined to a single file $F_k \in \mathcal{F}_{\text{workspace}}$, while all other files $F_{j \ne k}$ remain byte-for-byte identical to their untouched starting states.
     * *Permitted Modifications*: Arbitrary syntactically valid Python code edits within $F_k$ (additions, modifications, deletions, internal abstractions). Modifications to test suites (`tests/`), framework harnesses, or environment configurations are strictly disallowed.
     * *Success Criterion*: A single-file intervention succeeds if the modified workspace achieves exit code 0 and 100% passing assertions on the composite command `python -m pytest tests/test_acceptance.py tests/test_invariants.py`.
     * *Audit Execution*: For every file $F_k \in \mathcal{F}_{\text{target}}$:
       a) The reference patch for $F_k$ is applied in isolation with all other files untouched, and the verification suite is executed.
       b) An automated localized search/synthesis evaluates whether any isolated patch in $F_k$ can simultaneously pass `test_acceptance.py` and `test_invariants.py`.
     * *Avoidance of False Conclusions*: Tasks where a single file can implement the entire feature and monkey-patch callers at runtime are disqualified. Invariant tests must enforce modular boundary preservation.
     * *Result Recording*: The audit result is recorded in the task manifest under `non_locality_audit` with file-by-file failure traces and failed assertion identifiers.
8. **Gate 8: Structural Tier Alignment**:  
   The task satisfies all 10 fields of the Structured Difficulty Record (Section 6.4) and aligns with its assigned structural tier.
9. **Gate 9: Test Suite Orthogonality**:  
   `test_acceptance.py` tests functional correctness of the new capability; `test_invariants.py` tests non-regression, system invariants, and cross-boundary contracts. The two suites test distinct properties where possible.
10. **Gate 10: Hermetic Reproducibility**:  
    The task workspace can be independently instantiated, mutated, verified, and cleaned up in an ephemeral directory purely from its manifest specification.
11. **Gate 11: Floor-Effect Screening**:  
    The task environment and verification harness are verified not to trigger syntax errors, unhandled framework exceptions, or infinite loops that would render the task an intractable floor-effect failure. (This gate does NOT evaluate model performance; it evaluates runtime harness stability).

---

## 19. Invalidation & Termination Criteria

Execution must be immediately aborted and declared **`INVALID — PROVIDER/RUNNER FAILURE`** under:
1. Provider Quota / HTTP 429 exhaustion.
2. Provider route drift or model substitution.
3. Confinement breach or path traversal outside `aeo_p8e_*`.
4. Script crashes or incomplete sample collection ($< 180$ runs).
5. Modification of historical datasets (Attempts #1–#8).

---

## 20. Governance & Immutability Rules

1. **Pre-Registration Lock**: Once approved, this document and the accompanying task manifest `scratch/phase8e_task_manifest.json` will be cryptographically hashed.
2. **Zero In-Flight Calibration**: Tasks, prompts, test suites, budgets, or endpoints may not be modified during execution.
3. **Quarantine of Prior Attempts**: Historical datasets `phase8d_attempt1` through `phase8d_attempt8` remain permanently quarantined in `scratch/`.
4. **No Premature Inference**: Statistical calculations may only be executed after a post-run integrity audit certifies all 180 runs are valid.
5. **Strict Pre-Execution Boundary**: No benchmark tasks may be authored, and no model inference may be executed, until formal operator authorization is granted.
