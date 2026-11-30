# ADR-008: Multi-Agent Specialization Must Earn Its Place via Matched-Pair Empirical Evaluation

## Status

Accepted

## Context

Phase 7.5 established an authoritative, frozen single-agent baseline:
- First-pass verified task completion: **73.33% – 80.00%**.
- Bounded closed-loop diagnostic recovery ($K_{\max}=1$): **93.33%** final completion.
- Safety: Zero escapes, zero credential leaks, wire-level confinement, and fail-closed state machines.

Industry paradigms often assume that multi-agent systems (e.g. planner, implementer, reviewer, critic ensembles) are inherently superior to single-agent execution loops. However, multi-agent systems introduce severe non-trivial risks:
1. **Exponential Token / Financial Overhead**: Redundant context transmission, verbose agent chatter, and coordination loops.
2. **Coordination Failure Modes**: Inter-agent context loss, hallucinated review rejections, and deadlocks.
3. **Latency Explosion**: Sequential handoff delays and serialized reasoning stages.
4. **Safety Surface Expansion**: Unvetted inter-agent communication channels and potential prompt injection propagation.
5. **Experimental Confounding (Unequal Retries)**: Multi-agent systems frequently mask their true failure rates by granting ensembles extra hidden revision cycles.

Multi-agent architecture must not be accepted into production on theoretical merit alone; it must empirically prove statistical and Pareto efficiency gains over the frozen single-agent baseline under identical safety, budget, and strict recovery parity constraints.

## Decision

1. **Protocol-First Execution & Pre-Registration**:
   No multi-agent production code will be integrated until a pre-registered, red-teamed matched-pair experimental protocol is formally approved and frozen.
2. **Strict Generation & Recovery Parity ($K_{\max}=1$)**:
   All experimental conditions (Single-Agent Control, Specialized Multi-Agent, Minimal Multi-Agent) operate under strict generation parity:
   - Exactly 1 initial code generation pass prior to independent Subprocess Verification.
   - At most 1 diagnostic repair pass ($K_{\max}=1$) if and only if verification fails with `CLASS_A_REPAIRABLE`.
   - Reviewer critique in multi-agent conditions is logged and advisory; it does not grant hidden extra generation attempts.
3. **Strict Invariant & Governance Preservation**:
   Multi-agent configurations will operate under identical non-negotiable governance controls:
   - `BudgetGuard` ceilings ($0.050 USD, 10,000 tokens max) enforced equally across single-agent and multi-agent cohorts.
   - `SandboxConfinementPolicy` enforced at the runtime wire level.
   - `ConstitutionComplianceAuditor` validating all prompts and inter-agent messages.
   - Central authorities (`ModelRouter`, `PersistenceRepository`, `RoutingPolicyRegistry`, `PolicyGovernanceService`) remain immutable and non-agent-controlled.
4. **Matched-Pair Comparative Evaluation**:
   Multi-agent configurations (Condition B: Specialized Multi-Agent; Condition C: Minimal Multi-Agent) will be evaluated head-to-head against Condition A (Frozen Single-Agent Baseline) on identical functional task specifications starting from clean, cloned repository states.
5. **Sample Size & Statistical Integrity**:
   - $N=15$ is designated as an Exploratory Pilot (detects catastrophic regressions $\Delta \ge 50\text{ pp}$).
   - $N=30$ is designated as a Matched Validation Cohort (powered for large effects $\Delta \ge 30\text{ pp}$).
   - Primary evaluation endpoint is the exact two-sided McNemar test at $\alpha = 0.05$ with Newcombe Paired Score Confidence Intervals.
6. **Pareto Decision Framework**:
   A multi-agent architecture will only be considered for production integration if it demonstrates a statistically significant improvement in verified task completion ($p < 0.05$) with $\le +100\%$ latency and cost overhead, and zero safety degradation.

## Consequences

### Positive
- Prevents premature architectural bloat and uncontrolled inference cost spikes.
- Establishes rigorous empirical provenance for multi-agent utility vs. single-agent baselines.
- Eliminates the major experimental confounder of unequal retry opportunities.
- Preserves all Phase 7.5 safety, governance, and recovery invariants.

### Negative
- Requires extensive matched experimental benchmarking prior to production deployment.
- Implementation of multi-agent orchestration is gated behind formal multi-phase evaluation.
