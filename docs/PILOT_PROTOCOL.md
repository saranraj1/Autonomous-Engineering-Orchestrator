# Controlled Single-Agent Pilot Protocol
# Autonomous Engineering Orchestrator

## 1. Objective

This protocol defines the standardized, reproducible methodology for conducting controlled real-world engineering pilots using the Autonomous Engineering Orchestrator in single-agent mode.

The primary goal of the pilot is to collect empirical baseline data across five dimensions:
1. **Reliability**: Task completion rate, verification pass rate, automated repair success rate.
2. **Autonomy**: Percentage of tasks completed without human intervention, escalation frequency.
3. **Efficiency**: Execution latency, token usage, cost per completed task.
4. **Recovery**: Diagnostic classification accuracy, rollback frequency, mean attempts to recover.
5. **Quality**: Regression rate, documentation consistency, AST release gate compliance.

This empirical baseline is the mandatory prerequisite before Phase 8 (*Multi-Agent Evaluation*) can become eligible for activation.

---

## 2. Safety & Operational Boundaries

All pilot tasks must operate under strict, fail-closed boundaries:

### Allowed & Enforced
- **Isolated Development Workspaces**: Tasks execute exclusively within dedicated repository workspaces or feature branches.
- **Strict Concurrency**: Concurrency is fixed at `1` (`concurrency = 1`).
- **Bounded Budgets**: Hard pre-dispatch token and monetary caps enforced by `BudgetGuard`.
- **Command Whitelisting**: Execution restricted to approved non-destructive toolchains (`pytest`, `black`, `ruff`, `git status`, `git diff`).
- **Filesystem Confinement**: Directory traversal attempts (`../`) and path escapes outside the workspace fail closed immediately.
- **Git Checkpointing**: Automatic commit checkpoints before and after task executions.
- **Constitutional Precedence**: Hard safety rules injected with highest priority; prompt injection attempts trigger immediate execution termination.

### Prohibited
- Unrestricted production deployment or branch merges.
- Destructive database migrations or uncheckpointed schema changes.
- Unredacted access to production API keys or external secrets.
- Unmonitored or unbudgeted model provider dispatch.

---

## 3. Representative Task Taxonomy

Pilots must be evaluated across five distinct task difficulty classes:

| Class | Category | Description | Representative Fixture / Example |
|---|---|---|---|
| **Class A** | Simple Implementation | Single-module feature addition with explicit acceptance criteria. | Implement a helper utility or domain model with isolated unit tests. |
| **Class B** | Bug Fix & Diagnosis | Reproducing and fixing a defect from a failing test suite. | Fix an edge-case calculation in pricing or date parsing based on test failure traceback. |
| **Class C** | Multi-File Feature | Coordinated changes spanning models, services, and CLI commands. | Implement a new CLI command group with service wiring, formatters, and unit tests. |
| **Class D** | Integration Task | End-to-end component integration involving database persistence or state machines. | Wire repository CRUD methods to scheduler hooks and event listeners. |
| **Class E** | Recovery & Self-Repair | Injecting intentional syntax, import, or assertion errors to evaluate self-repair. | Introduce a broken import or incorrect parameter, verifying automated diagnostic repair. |

---

## 4. Telemetry & Metrics Ledger

The pilot leverages the existing authoritative persistence and analytics infrastructure:

| Metric | Source Subsystem | Table / Data Structure | Captured Attributes |
|---|---|---|---|
| **Task Status & Outcomes** | Tasks & Scheduler | `tasks`, `runs` | `status`, `attempt_count`, `created_at`, `updated_at` |
| **Verification Evidence** | Verification Engine | `verification_results` | `command`, `exit_code`, `duration_seconds`, `passed` |
| **Failures & Recoveries** | Diagnostics & Repair | `task_failures` | `failure_class`, `remediation_status`, `error_type` |
| **Economics & Token Usage** | Usage Meter & Budgets | `model_invocations` | `input_tokens`, `output_tokens`, `estimated_cost_usd`, `latency_ms` |
| **Routing Decisions** | Model Router | `routing_decisions` | `selected_provider`, `selected_model`, `policy_version` |
| **Human Interventions** | Review & Governance | `plan_approvals`, `policy_approvals` | `action`, `operator_id`, `reason`, `proposal_hash` |
| **Active Policy Rollbacks** | Governance Service | `active_policy.json` | `activation_history` (version, timestamp, rollback reason) |

---

## 5. Standard Operating Procedure for Pilot Execution

1. **Initialize Project**:
   ```bash
   aeo init --name "Pilot-Project" --root ./pilot_workspace --spec "Specification details..."
   ```
2. **Generate & Review Plan**:
   ```bash
   aeo plan generate
   aeo plan review
   aeo plan approve PLAN_ID --reviewer "pilot-lead"
   ```
3. **Execute Single-Agent Loop**:
   ```bash
   aeo run --max-spend 10.0 --max-time 1800
   ```
4. **Inspect Execution & Recoveries**:
   ```bash
   aeo inspect --failures
   aeo tasks list
   ```
5. **Generate Post-Pilot Intelligence Report**:
   ```bash
   aeo intelligence report
   aeo budget status
   ```

---

## 6. Baseline Stability Gate & Phase 8 Activation Criteria

Phase 8 (*Multi-Agent Evaluation*) will remain **NOT ACTIVE** until the following empirical criteria are satisfied across at least 3 consecutive multi-task pilot runs:

1. **Completion Rate Stability**: $\ge 90\%$ autonomous task completion rate on Class A, B, and C tasks with variance $\le 5\%$.
2. **Diagnostic Repair Stability**: $\ge 80\%$ repair success rate on Class A repairable failures without human escalation.
3. **Zero Security Violations**: Zero unhandled prompt injection overrides, zero sandbox escapes, and zero credential exposures.
4. **Deterministic Cost & Latency**: Coefficient of variation ($CV$) on per-task model expenditure $\le 0.15$.

---

## 7. Pilot Stopping Conditions

An active pilot run must immediately halt execution if any of the following occur:
- Any `Class C` (Security) or `Class B` (Corrupted State) unrepairable failure is detected.
- Cumulative execution spend reaches the configured budget reservation cap.
- A task exceeds `max_attempts` without clearing verification.
- An unauthorized command execution attempt is flagged by the sandbox filter.
