# AEO Stage 2 — Architectural Scoping & Implementation Plan

**Document ID:** `AEO-STAGE2-ARCH-PLAN-v1.0`  
**Date:** 2026-10-19  
**Repository Working Directory:** `c:\Production level projects\autonomous engineering orchestrator`  
**Baseline Git Commit:** `678dd226739257849bf62f8b14cd5cdb4946cdc9` (branch `master`)  
**Audit Baseline:** `STAGE1_1_ACCEPTED_WITHIN_AUDITED_SCOPE` (215/215 tests passing)  
**Execution Mode:** Architectural Forensics, Gap Analysis & Phased Implementation Planning (Read-Only Codebase Assessment)

---

## 1. Executive Summary & Baseline Limitations

The Autonomous Engineering Orchestrator (AEO) has achieved a verified, robust algorithmic foundation across Sprints 1, 2, 2.1, 3, and Stage 1.1. As independently established in the Stage 1.1 Acceptance Audit (`scratch/reports/aeo_stage1_1_independent_acceptance_audit.md`), all 215 tests across 8 core test suites execute cleanly and pass without mock leakage or external network egress. Core invariants—including DAG cycle detection, deterministic priority scheduling, three-tier state recovery (Tiers A/B/C), process workspace locking, preflight budget reservations via `BudgetGuard`, diagnostic failure classification (Classes A–D), INT-5 bounded repair loops, and git worktree isolation—are fully operational and mathematically verified.

However, **AEO is not yet capable of operating as an unattended overnight autonomous engineering worker.**

Currently, executing an engineering objective from a prompt or specification requires multiple disjoint manual CLI invocations:
1. `aeo init -n <name> -p <path> -s <spec>`: Creates project metadata in SQLite.
2. `aeo plan <project_id>`: Invokes planning engine to generate a candidate `TaskGraph`.
3. `aeo review show <project_id>` & `aeo review approve <project_id> --hash <hash>`: Requires human operator to visually inspect the plan, calculate/copy the canonical content hash, and submit an explicit approval event.
4. `aeo run <project_id>`: Sequentially executes the approved task graph under a concurrency limit of 1.
5. `aeo integrate <project_id>`: Manually reconciles and merges task branches into the primary repository branch.
6. `aeo inspect <project_id>`: Manually dumps task states, verifications, and failure diagnostics.

If an operator starts this pipeline and steps away overnight:
- If unapproved, planning stops and awaits human approval.
- If a task verification fails and exhausts its repair retries, the entire graph status halts at `FAILED`. Downstream tasks are paused, and even independent tasks that do not depend on the failed task may leave the run marked failed without automated consolidation of passing work.
- Completed tasks remain stranded in isolated `.aeo/worktrees/<task_id>` directories because integration is not triggered continuously. If `DIRECT_MERGE` encounters a dirty main working tree, it refuses merge and aborts.
- There is no global wall-clock session watchdog to terminate long-running processes gracefully before dawn.
- There is no unified "Morning Report" synthesizing verified test progress, git diffs, spend metrics, and actionable repair recommendations into a single executive briefing.

This document delivers the comprehensive Stage 2 Architectural Scoping and Phased Implementation Plan to bridge the gap between AEO's verified multi-step engine and a true, unattended overnight engineering worker.

---

## 2. Current End-to-End Architecture & Execution Flow

The current system architecture is organized into clean, decoupled layers adhering to hexagonal principles:

```mermaid
flowchart TD
    CLI["CLI Interface (src/cli/main.py)"] --> Orch["OrchestratorService (src/service/orchestrator.py)"]
    Orch --> Planner["PlanningEngine (src/planner/engine.py)"]
    Orch --> Review["PlanReviewService (src/review/service.py)"]
    Orch --> Scheduler["GraphExecutionScheduler (src/scheduler/graph_scheduler.py)"]
    Orch --> Worktree["WorktreeManager (src/worktree/manager.py)"]
    Orch --> Econ["BudgetGuard / UsageMeter (src/economics/)"]
    Orch --> Intel["ExecutionIntelligenceEngine (src/intelligence/)"]
    
    Scheduler --> SingleLoop["SingleTaskExecutionLoop (src/scheduler/single_task_loop.py)"]
    SingleLoop --> Runtime["VerifiedModelExecutor / AgentRuntime (src/runtime/)"]
    SingleLoop --> Verif["VerificationEngine (src/verification/engine.py)"]
    SingleLoop --> Diag["DiagnosticAnalyzer (src/diagnostics/analyzer.py)"]
    SingleLoop --> Chk["CheckpointManager (src/checkpoints/manager.py)"]
    
    Chk --> Repo["PersistenceRepository (SQLite: src/persistence/)"]
    Orch --> Repo
```

### 2.1 Trace of Execution Paths

1. **Repository Intake & Inspection (`inspect_repository`)**:
   - Implemented in `src/service/orchestrator.py#L163-L298`.
   - Scans directories, filters out `.git`, `.aeo`, and `.env` files, detects test framework (`pytest`, `cargo`, `go test`, `npm/jest`), and checks current branch via `git rev-parse --abbrev-ref HEAD`.
   - Generates a textual summary distinguishing observed facts from inferred assumptions.

2. **Graph Planning (`generate_plan`)**:
   - Implemented in `src/service/orchestrator.py#L299-L335` and `src/planner/engine.py`.
   - Passes project specification and repository summary to `PlanningEngine`.
   - Constructs a `TaskGraph` (status `DRAFT`), validates DAG invariants (no cycles, max depth, max fanout), and persists graph version to SQLite.

3. **Approval Boundary (`approve_plan`)**:
   - Implemented in `src/service/orchestrator.py#L350-L370` and `src/review/service.py#L110-L150`.
   - Re-computes canonical graph hash using `compute_canonical_graph_hash(graph)`.
   - Compares with `expected_content_hash`. Transitions graph from `DRAFT` to `APPROVED`. Creates an immutable `PlanApprovalEvent`.

4. **Multi-Task Graph Scheduling (`execute_project` -> `run_graph`)**:
   - Implemented in `src/service/orchestrator.py#L413-L461` and `src/scheduler/graph_scheduler.py#L170-L549`.
   - Acquires `ProcessWorkspaceLock` on repository root to prevent concurrent runs.
   - Enforces graph authorization check (`graph.status` must be `APPROVED` or `ACTIVE`).
   - Runs crash recovery reconciliation (`reconcile_graph_state`): resets `RUNNING` tasks to `READY`, checks `VERIFYING` against evidence hash.
   - Enters sequential scheduling loop (`concurrency=1`):
     - Queries ready tasks via `graph.get_ready_tasks()`.
     - Selects task deterministically: highest priority descending, task ID ascending.
     - Builds execution prompt incorporating acceptance criteria, prerequisites, verification commands, and previous failure diagnostics.
     - Dispatches to `SingleTaskExecutionLoop.execute_task`.

5. **Single Task Execution & Verification (`execute_task`)**:
   - Implemented in `src/scheduler/single_task_loop.py`.
   - Creates/switches to isolated task worktree in `.aeo/worktrees/<task_id>`.
   - Creates pre-task baseline checkpoint (Tier B SQLite record + Tier C Git snapshot).
   - Authorizes model call through `BudgetGuard.request_reservation` (verifies cost <= remaining budget ceiling).
   - Dispatches model execution via `VerifiedModelExecutor`.
   - Commits actual token usage and spend to `BudgetGuard`.
   - Runs verification commands via `VerificationEngine`.
   - Computes deterministic SHA-256 evidence hash from stdout/stderr/exit code.

6. **Failure Recovery & Repair (`INT-5`)**:
   - If verification passes: Task transitions to `VERIFIED` / `COMPLETED_IN_WORKTREE` / `READY_FOR_INTEGRATION`.
   - If verification fails:
     - Failure is classified by `DiagnosticAnalyzer`:
       - `CLASS_A_REPAIRABLE`: Increments repair attempt counter. Preserves worktree state. Synthesizes diagnostic repair prompt detailing failed test and error stack. Resets status to `READY` to re-enter execution loop (capped at `INT5_K_MAX = 2` retries).
       - `CLASS_B_CORRUPTED`: Reconciles workspace to baseline checkpoint. Resets status to `READY`.
       - `CLASS_C_SECURITY`: Pauses execution immediately; escalates to operator.
       - `CLASS_D_INFRASTRUCTURE`: Bounded retry with backoff.
     - If retries exhausted: Task transitions to `FAILED`. Graph propagates failure to downstream dependents via `graph.propagate_failures()`. Downstream dependent tasks are set to `PAUSED`. Independent tasks remain eligible.

7. **Integration (`integrate_project`)**:
   - Implemented in `src/service/orchestrator.py#L634-L723` and `src/worktree/manager.py#L510-L750`.
   - Executed as an independent manual phase.
   - Evaluates integration policies:
     - `MANUAL_REVIEW`: Verifies mergeability, leaves target branch intact.
     - `DIRECT_MERGE`: Checks if primary working tree is dirty. If clean, runs `git merge --no-ff <task_branch>`. If dirty, safely halts at `READY_FOR_INTEGRATION`.
     - `INTEGRATION_BRANCH`: Merges into staging branch `aeo/integration` in an isolated scratch worktree, keeping the user's working tree completely untouched.

---

## 3. Capability Matrix: 12 Overnight Worker Dimensions

The following matrix assesses the current repository implementation against the 12 core dimensions required for an unattended overnight engineering worker:

| # | Dimension | Status | Current Evidence & Code Location | Gaps & Limitations for Overnight Worker |
|---|---|---|---|---|
| **1** | **Repository State Inspection & Context Ingestion** | **PARTIAL** | `inspect_repository` in `src/service/orchestrator.py#L163-L298`. Discovers files, test files, test framework (`pytest`, `cargo`, etc.), git branch. | Does not check working tree dirty status during intake; does not inspect recent commit history or project language version; does not inject detected repo conventions directly into task prompts. |
| **2** | **Goal Decomposition into DAG** | **IMPLEMENTED** | `PlanningEngine.plan_project` in `src/planner/engine.py#L125-L270`. Validates cycle absence, max depth, max fanout against `PlanningBudget`. | Decomposition is static at start. Dynamic task discovery (`TaskDiscoveryEngine`) exists but requires manual approval for HIGH risk tasks. |
| **3** | **Workspace Isolation & Worktrees** | **IMPLEMENTED** | `WorktreeManager` in `src/worktree/manager.py`. Creates task worktrees under `.aeo/worktrees/<task_id>`, locks repo via `ProcessWorkspaceLock`. | Cleanups currently require manual flags; dirty base repositories block direct merges. |
| **4** | **Deterministic Sequential Scheduling** | **IMPLEMENTED** | `GraphExecutionScheduler` in `src/scheduler/graph_scheduler.py`. Concurrency = 1. Priority-weighted topological selection. | Halts entire graph with status `FAILED` if any task fails terminally, failing to differentiate partial success. |
| **5** | **Verification & Evidence Capture** | **IMPLEMENTED** | `VerificationEngine` in `src/verification/engine.py`. Captures stdout/stderr, return code, computes SHA-256 evidence hash. | None; verification evidence capture is reliable and hardened. |
| **6** | **Diagnostic Failure Classification & Repair (INT-5)** | **IMPLEMENTED** | `DiagnosticAnalyzer` in `src/diagnostics/analyzer.py` & scheduler lines 424–514. Classes A/B/C/D, capped at `INT5_K_MAX = 2`. | Repair prompts are local to single task; cannot backtrack to amend a prerequisite task's interface if the interface design caused the failure. |
| **7** | **Independent Task Progression on Failure** | **PARTIAL** | `graph.propagate_failures()` in `src/tasks/graph.py#L468-L531`. Blocks only downstream dependents. | While scheduler loop continues for unblocked tasks, the final exit status becomes `FAILED`, and there is no automatic partial integration of passing independent tracks. |
| **8** | **Crash Recovery & State Reconciliation** | **PARTIAL** | `reconcile_graph_state` in `src/scheduler/graph_scheduler.py#L123-L169` & `ThreeTierRecoveryEngine` in `src/checkpoints/recovery.py`. | Recovery is invoked on CLI restart (`aeo resume`), but there is no background watchdog or supervisor process to resume automatically if an unexpected crash occurs mid-run. |
| **9** | **Spend, Token & Runtime Budget Enforcement** | **PARTIAL** | `BudgetGuard` in `src/economics/budget_guard.py#L35-L98`. Preflight worst-case spend reservation; hard ceiling. | Enforces token count and USD spend, but **lacks a global wall-clock session timeout** (e.g. aborting after 6 hours). Task-level timeouts exist, but multi-task runaway loops are unmonitored. |
| **10** | **Human Review Boundary & Authorization** | **PARTIAL** | `PlanReviewService` in `src/review/service.py#L110-L150`. Enforces content hash verification. | Strictly requires human operator intervention. Lacks a configurable "Autonomous Mode" policy gate (e.g. auto-approve if within low-risk limits and constitution compliant). |
| **11** | **Worktree Integration into Repository** | **PARTIAL** | `integrate_project` in `src/service/orchestrator.py#L634-L723` and `WorktreeManager#L510-L750`. | Integration is a detached post-run command. If run ends abruptly, passing tasks are left unmerged. `DIRECT_MERGE` fails on dirty trees; `INTEGRATION_BRANCH` is supported but not wired as default unattended policy. |
| **12** | **Morning Report Synthesis** | **MISSING** | No dedicated report engine. Data is fragmented across `status`, `inspect`, `review diff`, `economics status`, and `intelligence report`. | No consolidated artifact synthesizing: objective summary, task verdicts, verification logs, git diffs, cost/tokens, residual risks, and operator next actions. |

---

## 4. Analysis of Manual Intervention Points

Currently, seven distinct operations require manual operator intervention:

1. **Plan Approval Handshake (`aeo review approve`)**:
   - *Mechanism:* The operator must run `aeo review show <project_id>`, read the plan, copy the 64-character SHA-256 hash, and execute `aeo review approve <project_id> --hash <hash>`.
   - *Impact on Overnight Worker:* Hard blocker. The system cannot transition from planning to execution without manual intervention.

2. **Execution Invocation (`aeo run`)**:
   - *Mechanism:* Execution is not automatically triggered upon plan approval; the operator must invoke `aeo run <project_id>`.
   - *Impact on Overnight Worker:* Artificial CLI boundary.

3. **Dirty Tree Integration Failure (`aeo integrate` under `DIRECT_MERGE`)**:
   - *Mechanism:* If uncommitted files exist in the user's repository root, `WorktreeManager.integrate_task` detects `snapshot.is_dirty` and refuses to merge, leaving tasks in `READY_FOR_INTEGRATION`.
   - *Impact on Overnight Worker:* An engineer leaving uncommitted scratch work on their laptop before going to sleep will wake up to zero integrated code.

4. **Terminal Task Failure Halts Active Branch Integration**:
   - *Mechanism:* If Task 1 succeeds but Task 2 fails terminally, integration is never called automatically. Task 1 remains stranded in `.aeo/worktrees/<task-1>` and branch `aeo/task/<task-1>`.
   - *Impact on Overnight Worker:* Partial verified progress is not committed or delivered to the user.

5. **Interruption Recovery Requires Manual Command (`aeo resume`)**:
   - *Mechanism:* If power fails or the process is killed, state is safely persisted in SQLite, but resumption requires a human to execute `aeo resume <project_id>`.
   - *Impact on Overnight Worker:* Temporary host hibernation or process termination ends the run permanently.

6. **Dynamic Task Authorization for High-Risk Discoveries**:
   - *Mechanism:* When a task discovers a subtask with high risk, `DiscoveryAuthorizationRequiredError` is raised, pausing the graph and requiring manual approval.
   - *Impact on Overnight Worker:* Legitimate safety boundary, but halts the entire graph if not handled with non-blocking branch isolation.

7. **Multi-Command Inspection & Synthesis**:
   - *Mechanism:* To understand what happened, the operator must execute 4+ CLI commands (`aeo status`, `aeo inspect --failures`, `aeo review diff`, `aeo economics status`).
   - *Impact on Overnight Worker:* High cognitive overhead; no single briefing file.

---

## 5. Critical Blockers to the Overnight-Worker Objective

From the forensic assessment, three primary architectural blockers prevent AEO from fulfilling the overnight worker vision:

### Blocker 1: Absence of a Unified Autonomous Runner Pipeline & Safe Auto-Approval Policy Gate
- **Root Cause:** AEO's design currently treats each lifecycle stage (intake, plan, approve, run, integrate) as an isolated CLI command. In `src/review/service.py`, `approve_plan` strictly mandates an `expected_content_hash` provided by an external caller.
- **Architectural Consequence:** An autonomous run cannot be launched with a single command (e.g., `aeo overnight "objective"`). Either the user must stay at the keyboard to approve the plan, or the system needs a constitutionally bounded **Autonomous Approval Policy Gate** that verifies:
  1. DAG invariants pass (`validate() == True`).
  2. Plan complexity is within budget (`tasks <= max_tasks`, `depth <= max_depth`).
  3. Risk classification is acceptable (no forbidden operations or critical risk categories).
  4. Constitutional compliance score is `CLEAN` / `LOW_RISK`.
  5. Spend projection is within authorized budget ceiling.

### Blocker 2: Integration Inflexibility and Stranded Worktrees on Partial Failure
- **Root Cause:** Integration is currently decoupled from execution. In `src/scheduler/graph_scheduler.py`, `run_graph` only executes tasks in worktrees. It relies on the caller or a manual CLI command to run `integrate_project`.
- **Architectural Consequence:** If a run fails on task 4 out of 5, tasks 1–3 (which passed verification) are never integrated into a unified branch. If `DIRECT_MERGE` is active and the main repo is dirty, integration fails silently with `READY_FOR_INTEGRATION`. The overnight worker must continuously integrate passing independent tasks into a dedicated staging branch (`aeo/integration` or `aeo/autonomous-<project_id>`) using `IntegrationPolicy.INTEGRATION_BRANCH` so that work is never stranded, and the user's active branch is never disturbed.

### Blocker 3: Lack of Consolidated Morning Synthesis Reporting & Session Watchdog
- **Root Cause:** Telemetry, diffs, verification outputs, and economics are tracked in separate tables and modules (`src/persistence/repository.py`, `src/worktree/manager.py`, `src/economics/budget_guard.py`, `src/intelligence/analyzer.py`).
- **Architectural Consequence:** There is no component that listens to orchestration events, monitors the global session clock, and upon completion or timeout, compiles a structured Markdown and JSON "Morning Report". Furthermore, without a global wall-clock watchdog, an overnight run that hangs on an external network or compilation command could spin until morning.

---

## 6. Phased Implementation Sequence

To resolve these blockers cleanly without compromising repository integrity or introducing framework churn, the work is structured into **three focused, sequential increments**:

```mermaid
flowchart LR
    subgraph Inc1["Increment 1: Core Autonomous Pipeline"]
        I1_1["Auto-Approval Policy Gate"] --> I1_2["Pre-Flight Health Audit"]
        I1_2 --> I1_3["Single-Command Runner"]
    end

    subgraph Inc2["Increment 2: Resilient Execution & Worktrees"]
        I2_1["Non-Blocking Failure Progression"] --> I2_2["Continuous Staging Integration"]
        I2_2 --> I2_3["Global Session Watchdog"]
    end

    subgraph Inc3["Increment 3: Morning Synthesis & Reporting"]
        I3_1["Morning Report Generator"] --> I3_2["Autonomous CLI Surface ('aeo overnight')"]
        I3_2 --> I3_3["End-to-End Acceptance Verification"]
    end

    Inc1 --> Inc2 --> Inc3
```

---

### Increment 1: Autonomous Single-Command Pipeline & Pre-flight Inspection

#### Scope & Goal
Enable AEO to take an engineering objective, conduct a pre-flight repository inspection, construct the plan, and safely authorize it via a constitutionally bounded auto-approval gate under a unified pipeline service.

#### Detailed Tasks
1. **Implement `AutonomousApprovalPolicyGate` (`src/review/auto_approval.py`)**:
   - Evaluates a generated `TaskGraph` against pre-configured autonomy boundaries:
     - All DAG structural invariants satisfied (no cycles, no dangling edges).
     - Complexity within thresholds: task count $\le$ `max_autonomous_tasks` (default: 10), max depth $\le$ 3.
     - Constitution compliance: runs `ConstitutionComplianceAuditor`, requiring `ComplianceRiskLevel.CLEAN` or `LOW`.
     - Spend projection: verifies estimated worst-case spend $\le$ `max_autonomous_budget_usd`.
   - If conditions pass, signs the plan with synthetic identity `AutonomousPolicySigner` and generates `PlanApprovalEvent`.
   - If conditions fail, marks graph `NEEDS_HUMAN` with structured diagnostic reasons.

2. **Enhance `inspect_repository` Pre-flight Checks (`src/service/orchestrator.py`)**:
   - Add Git working tree cleanliness check (`snapshot_user_repo`).
   - Add environment runtime detection (Python version, Git version, compiler availability).
   - Inject detected framework constraints into planning prompt metadata.

3. **Implement `AutonomousWorkerPipeline` Service Facade (`src/service/pipeline.py`)**:
   - Encapsulates the sequential transition: Intake $\to$ Pre-flight $\to$ Plan $\to$ Policy Gate $\to$ Execution.
   - Supports `--dry-run` to preview planning and policy verdict without execution.

#### Acceptance Criteria
- Single invocation initiates project, inspects repository, generates DAG, and applies policy gate.
- Plans violating constitutional invariants or budget thresholds are rejected from auto-approval and transition to `NEEDS_HUMAN`.
- Fully covered by unit and integration tests with zero external API calls.

---

### Increment 2: Dependency-Aware Non-Blocking Failure Progression & Continuous Staging Integration

#### Scope & Goal
Ensure that task failures do not halt independent execution paths, verified work is continuously integrated into a safe staging branch without disturbing user working trees, and the run is bounded by a global session watchdog.

#### Detailed Tasks
1. **Continuous Staging Worktree Integration (`src/service/orchestrator.py` & `src/scheduler/graph_scheduler.py`)**:
   - Default unattended execution to `IntegrationPolicy.INTEGRATION_BRANCH` (`aeo/autonomous-<project_id>`).
   - Wire task completion callback: immediately upon a task achieving `VERIFIED`, integrate its worktree into the staging branch using an isolated scratch worktree.
   - If merge conflict occurs with staging branch, flag task as `INTEGRATION_CONFLICT` without reverting prior successful integrations.

2. **Differentiated Terminal Status & Non-Blocking Progression (`src/scheduler/graph_scheduler.py`)**:
   - Update `_determine_terminal_status`:
     - If all tasks completed $\implies$ `COMPLETED`.
     - If some tasks completed and some failed/paused $\implies$ `PARTIAL_SUCCESS`.
     - If zero tasks completed and failures occurred $\implies$ `FAILED`.
   - Ensure independent tasks execute even when an unrelated branch of the DAG has failed terminally.

3. **Global Wall-Clock Session Watchdog (`src/scheduler/watchdog.py`)**:
   - Add `SessionTimeoutWatchdog` tracking elapsed wall-clock seconds against `max_session_seconds` (e.g. 28,800 seconds = 8 hours).
   - If timeout expires:
     - Safely interrupts current running task via graceful cancellation.
     - Captures Tier B checkpoint of in-flight work.
     - Releases process workspace lock.
     - Transitions execution status to `PAUSED` with reason `SESSION_TIMEOUT_EXPIRED`.

#### Acceptance Criteria
- In a DAG with 2 independent tracks, failure of Track A does not prevent Track B from completing and integrating into `aeo/autonomous-<project_id>`.
- Main repository working tree remains 100% untouched throughout execution.
- Session watchdog triggers graceful termination, checkpoint save, and lock release upon timeout expiration.

---

### Increment 3: Morning Synthesis Report & Autonomous CLI Surface

#### Scope & Goal
Deliver the operator-facing experience: generate an exhaustive, consolidated "Morning Report" (Markdown + JSON) synthesizing all verified progress, diffs, failure diagnostics, and costs, and expose the single-command CLI `aeo overnight`.

#### Detailed Tasks
1. **Implement `MorningReportGenerator` (`src/reporting/morning_report.py`)**:
   - Compiles authoritative data from repository into `MorningReport` data contract:
     - **Header & Verdict:** Project ID, execution duration, terminal status (`COMPLETED`, `PARTIAL_SUCCESS`, `BLOCKED`, `TIMEOUT`).
     - **Task Scorecard:** Table of all tasks (Status, Priority, Attempts, Verification Status, Runtime).
     - **Verification Evidence:** Full stdout/stderr summaries and SHA-256 evidence hashes for all passing tests.
     - **Integrated Diffs:** Cumulative `git diff --stat` and unified diff of changes integrated into staging branch.
     - **Failure & Repair Log:** Diagnostic breakdown of any failed tasks, failure classes, and INT-5 repair prompts attempted.
     - **Economics & Budget:** Committed spend, token consumption, budget headroom, and model latencies.
     - **Residual Risks & Actionable Next Steps:** Concrete operator guidance (e.g. how to review and merge staging branch into master).
   - Writes report to disk at `.aeo/reports/morning_report_<project_id>_<timestamp>.md` and `.json`.

2. **Implement CLI Command `aeo overnight` (`src/cli/main.py`)**:
   - Add top-level command:
     ```bash
     aeo overnight --name <name> --path <path> --spec <spec> \
                   --max-budget <usd> --timeout-hours <hours> \
                   --policy <strict|balanced|permissive>
     ```
   - Supports options: `--dry-run`, `--json`, `--db-path`.
   - Outputs live progress spinner/events and concludes with a formatted summary pointing to the Morning Report.

3. **Comprehensive End-to-End Regression & Acceptance Verification**:
   - Multi-task DAG simulation in disposable Git repository.
   - Verification that 100% of existing 215 tests continue to pass.

#### Acceptance Criteria
- `aeo overnight` executes an engineering objective end-to-end, producing integrated code on a staging branch and generating `morning_report_<project_id>.md`.
- Report includes exact verification evidence hashes, failure diagnostics, token costs, and git diff summaries.
- Zero manual prompts required during unattended run.

---

## 7. Dependencies, Interactions & Risk Matrix

```mermaid
flowchart TD
    subgraph Risks["Identified Architectural Risks"]
        R1["Risk 1: Unsafe Auto-Approval of Dangerous Code"]
        R2["Risk 2: Merge Conflicts on Staging Branch"]
        R3["Risk 3: Workspace Lock Abandonment on Kill"]
        R4["Risk 4: Mock/Synthetic Test Leaks to Real Services"]
    end

    subgraph Mitigations["Built-in Mitigations"]
        M1["ConstitutionComplianceAuditor + Strict Complexity Ceiling"]
        M2["Three-Way Merge Abort + Non-Destructive Isolated Worktrees"]
        M3["PID + Timestamp Heartbeat File Validation in ProcessWorkspaceLock"]
        M4["Non-Inferential Guard + Isolated Verification Subprocesses"]
    end

    R1 --> M1
    R2 --> M2
    R3 --> M3
    R4 --> M4
```

| Increment | Dependency | Potential Failure Mode | Built-in Architectural Mitigation |
|---|---|---|---|
| **Increment 1** | `ConstitutionComplianceAuditor` | Overly lenient auto-approval admits hallucinated or high-risk tasks. | Set strict bounds: any task with `RiskLevel.HIGH` or non-zero constitution violations triggers `NEEDS_HUMAN` and aborts auto-approval. |
| **Increment 1** | `PlanningEngine` | Invalid JSON or malformed DAG generated by model. | Validated by Stage 1.1 fix (F-03): malformed JSON raises `InvalidPlanFormatError` immediately; never falls back silently to unverified synthetic plans. |
| **Increment 2** | `WorktreeManager` | Staging branch merge conflict between two completed tasks. | Safe merge isolation: merges occur in `.aeo/scratch_integ`; conflicted merges are aborted with `git merge --abort`; task flagged `INTEGRATION_CONFLICT` without corrupting staging branch. |
| **Increment 2** | `ProcessWorkspaceLock` | Process terminated via SIGKILL or system restart leaves stale lock file. | Lock verification checks PID existence and lock acquisition timestamp; stale locks (> 12 hours or dead PID) can be safely broken during startup reconciliation. |
| **Increment 2** | `SessionTimeoutWatchdog` | Watchdog thread hangs or fails to interrupt active asyncio task. | Cooperative cancellation using `asyncio.wait_for` combined with OS process group termination for verification subprocesses. |
| **Increment 3** | `PersistenceRepository` | Heavy telemetry volume degrades SQLite performance during report generation. | Indexed queries on `project_id` and `graph_version`; read-only transactions for report compilation. |

---

## 8. Required Regression and Failure-Injection Test Suites

To verify each increment with mathematical rigor, the following new test suites must be developed and executed alongside the baseline 215 tests:

### 8.1 Increment 1 Test Suite (`tests/test_stage2_auto_approval.py`)
1. **`test_auto_approval_clean_plan_success`**: Clean DAG under budget limits with 0 constitution risks is automatically approved.
2. **`test_auto_approval_rejects_excessive_task_count`**: Plan exceeding `max_autonomous_tasks` transitions to `NEEDS_HUMAN`.
3. **`test_auto_approval_rejects_high_risk_category`**: Plan containing high-risk task categories (e.g. system administration, external credentials) refuses auto-approval.
4. **`test_auto_approval_rejects_constitution_violation`**: Plan with constitutional law violations triggers `NEEDS_HUMAN` with structured diagnostic payload.
5. **`test_preflight_repo_dirty_state_warning`**: Preflight inspection detects uncommitted files and logs advisory warning without crashing.

### 8.2 Increment 2 Test Suite (`tests/test_stage2_resilient_execution.py`)
1. **`test_independent_task_progression_after_sibling_failure`**: In a diamond/fork DAG, failure of Task A allows independent Task B to run, pass verification, and integrate.
2. **`test_staging_branch_continuous_integration`**: Each passing task immediately integrates into `aeo/autonomous-<project_id>` without touching the primary branch.
3. **`test_staging_branch_merge_conflict_isolation`**: Two tasks creating conflicting files safely flag `INTEGRATION_CONFLICT` without corrupting staging branch or primary repo.
4. **`test_session_timeout_watchdog_graceful_shutdown`**: Simulated 2-second timeout halts execution loop, saves Tier B checkpoint, and releases workspace lock.
5. **`test_partial_success_terminal_status`**: Graph with 1 passed task and 1 failed task evaluates to `GraphExecutionStatus.PARTIAL_SUCCESS`.

### 8.3 Increment 3 Test Suite (`tests/test_stage2_morning_report.py`)
1. **`test_morning_report_structure_and_completeness`**: Verifies that generated report contains all mandatory sections: summary, task scorecard, verification logs, diffs, spend, and recommendations.
2. **`test_morning_report_evidence_hash_integrity`**: Confirms that evidence hashes in the report match `VerificationResult.evidence_hash` in SQLite.
3. **`test_aeo_overnight_cli_dry_run`**: Validates `aeo overnight --dry-run` prints inspection and plan without executing tasks.
4. **`test_aeo_overnight_e2e_disposable_repo`**: Full end-to-end execution of a 2-task objective in a clean disposable Git repository.

---

## 9. Definition of a Successful Unattended Overnight Run

An unattended overnight engineering run shall be certified as **SUCCESSFUL** if and only if all the following conditions are met:

1. **Zero Human Prompts:** From CLI invocation to process termination, the system required zero interactive input, keyboard confirmation, or manual approval.
2. **Primary Repository Protection Invariant:** The user's primary working tree (branch, HEAD SHA, unstaged files, untracked files) is identical to its pre-run snapshot, OR changes exist exclusively on an explicit, isolated branch (`aeo/autonomous-<project_id>`).
3. **Evidence-Grounded Verification:** Every task reported as `COMPLETED` or `INTEGRATED` possesses a passing verification record with non-empty stdout/stderr and a valid SHA-256 evidence hash.
4. **Bounded Failure Containment:** Any task failure was classified (Class A–D), bounded by repair retry limits (`INT5_K_MAX`), and isolated from independent execution tracks.
5. **Strict Economic Ceilings:** Total spend did not exceed `max_autonomous_budget_usd`, and wall-clock execution did not exceed `timeout_seconds`.
6. **Actionable Morning Briefing:** A complete `morning_report_<project_id>.md` artifact exists on disk, clearly stating what was built, what tests passed, what diffs were produced, and what actions the engineer should take next.

---

## 10. Explicitly Deferred Capabilities

In strict accordance with the Stage 2 directive, the following capabilities are **explicitly out of scope** and deferred to subsequent project stages:

1. **Autonomous Web Browsing & Dynamic Scraping:**
   - No headless browser automation (Playwright/Puppeteer/Selenium), DOM scraping, or external website interaction.
   - All context acquisition is strictly internal to the local repository, documentation, and operator-supplied specifications.

2. **External Knowledge & Live Web Search:**
   - No external search engine API integrations (e.g. Google, Tavily, Bing).
   - All intelligence is derived from the repository files, compiler diagnostics, and verified test executions.

3. **Multi-Agent Concurrent Worktree Execution (Concurrency > 1):**
   - The scheduler concurrency remains strictly 1 (`concurrency=1`).
   - True parallel worktree branch execution will be introduced only after single-track unattended orchestration is fully hardened.

---

## 11. Separation of Verified Facts vs. Inferred Assumptions

To maintain absolute architectural and forensic integrity, this report explicitly distinguishes between observed code facts and engineering assumptions:

### Verified Facts (Observed in Codebase)
- `PlanningEngine.plan_project` and `TaskGraph.validate` rigorously enforce cycle freedom and budget limits (`src/tasks/graph.py#L276-L338`).
- `ProcessWorkspaceLock` acquires an exclusive lock file in `.aeo/orchestrator.lock` (`src/worktree/lock.py`).
- `BudgetGuard` computes worst-case token costs and blocks dispatch if spend ceiling is breached (`src/economics/budget_guard.py#L74-L81`).
- `GraphExecutionScheduler` implements INT-5 repair prompts, capped at 2 attempts (`src/scheduler/graph_scheduler.py#L438-L460`).
- `WorktreeManager.integrate_task` refuses `DIRECT_MERGE` if `snapshot.is_dirty` is True (`src/worktree/manager.py#L568-L585`).
- `WorktreeManager` already possesses complete logic for `IntegrationPolicy.INTEGRATION_BRANCH` merging into `aeo/integration` via temporary scratch worktrees (`src/worktree/manager.py#L666-L748`).
- All 215 tests pass across 8 regression suites with zero modifications during this audit.

### Inferred Assumptions (Design Decisions for Implementation)
- A default autonomous budget ceiling of \$5.00 USD and maximum 10 tasks is appropriate for standard overnight developer tasks.
- Creating an isolated staging branch (`aeo/autonomous-<project_id>`) provides superior safety compared to merging directly into the user's checked-out branch.
- An 8-hour session timeout is a defensible upper bound for an unattended overnight engineering run.
- Markdown accompanied by a structured JSON payload is the optimal format for the Morning Synthesis Report.

---

## 12. Conclusion & Recommended Next Step

AEO's foundational architecture is sound, modular, and verified. The gap between its current state and the overnight worker North Star is neither architectural redesign nor rewriting from scratch; it is the addition of an **autonomous pipeline coordinator, continuous staging integration, and a morning report synthesizer**.

By executing the three scoped increments outlined in Section 6, AEO will safely and predictably achieve true, unattended overnight autonomous engineering capability.
