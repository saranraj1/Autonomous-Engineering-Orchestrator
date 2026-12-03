# AEO Stage 2.1 — Revised Architecture Plan & Safety Gates Specification

**Document ID:** `AEO-STAGE2-ARCH-PLAN-v2.0`  
**Date:** 2026-10-19  
**Repository Working Directory:** `c:\Production level projects\autonomous engineering orchestrator`  
**Baseline Git Commit:** `678dd226739257849bf62f8b14cd5cdb4946cdc9` (branch `master`)  
**Historical Audit Baseline:** Stage 1.1 Independent Audit (`STAGE1_1_ACCEPTED_WITHIN_AUDITED_SCOPE`, 215 tests recorded)  
**Execution Mode:** Strictly Read-Only Architecture Revision, Safety Contract Definition & Acceptance Planning  
**Target File:** `scratch/reports/aeo_stage2_architecture_and_implementation_plan_v2.md`

---

## 1. Executive Summary & Readiness Assessment

The Autonomous Engineering Orchestrator (AEO) aims to provide an **unattended overnight engineering worker**. The user supplies an engineering objective, and AEO inspects the repository, plans a directed acyclic graph (DAG) of tasks, executes tasks in isolated workspaces, verifies changes against ground-truth compilers and test runners, bounds repair attempts, recovers safely from interruption, and produces a truthful morning report.

### 1.1 Objective Verification Status (Calibrated to Evidence)

To avoid confusing model activity or architectural intent with verified reality, AEO's current readiness is calibrated strictly against traced source code and recorded test evidence:

| Subsystem / Capability | Status Label | Evidence Baseline | Architectural Reality & Constraints |
|---|---|---|---|
| **DAG Planning & Invariant Validation** | **Verified within scope** | `src/planner/engine.py`, `src/tasks/graph.py`; tested in `tests/test_structured_difficulty_schema.py` | Cycle detection, max depth, and fanout limits are enforced. Planning produces static candidate DAGs. |
| **Workspace Isolation via Worktrees** | **Verified within scope** | `src/worktree/manager.py`; tested in `tests/test_worktree_sprint2.py` | Isolated worktrees under `.aeo/worktrees/<task_id>`. Repository locked via `ProcessWorkspaceLock`. |
| **Subprocess Verification & Evidence Hashing** | **Verified within scope** | `src/verification/engine.py`; tested in `tests/test_phase8_verification_command_allowlist.py` | Direct binary execution (no shell), process-tree killing on timeout, secret redaction, SHA-256 evidence hashing. |
| **Diagnostic Classification & Repair (INT-5)** | **Verified within scope** | `src/diagnostics/analyzer.py`, `src/scheduler/graph_scheduler.py` | Classes A–D classified; repair prompts synthesized; retries bounded by `INT5_K_MAX = 2`. |
| **Three-Tier State Recovery (Tiers A/B/C)** | **Verified within scope** | `src/checkpoints/recovery.py`, `src/checkpoints/manager.py` | Reconciles Git working tree against baseline checkpoint. Non-destructive on primary workspace. |
| **Preflight Budget Enforcement** | **Verified within scope** | `src/economics/budget_guard.py`; tested in `tests/test_phase8_budget_enforcement.py` | Enforces preflight worst-case token spend limits before provider dispatch. |
| **Safety-First Execution Boundary** | **Partially implemented** | `src/policies/confinement.py`, `src/policies/sandbox.py` | Command allowlist and path checks exist, but global session time limits and process supervisors are missing. |
| **Action-Level Authorization Contract** | **Partially implemented** | `src/review/service.py` | Strict human hash-approval exists, but autonomous policy evaluation fails to evaluate concrete actions. |
| **Dependency-Aware Staging Integration** | **Partially implemented** | `src/worktree/manager.py` (lines 666–748) | Staging branch logic exists in isolation, but scheduler lacks multi-task base ref propagation and continuous staging. |
| **Process Crash & Restart Recovery** | **Partially implemented** | `src/scheduler/graph_scheduler.py#L123-L169` | Reconciles state on manual restart, but abandoned worktrees and in-flight subprocesses are not cleaned at startup. |
| **Unattended Single-Command Pipeline** | **Missing** | N/A | Requires 5+ separate manual CLI steps (`init` $\to$ `plan` $\to$ `review approve` $\to$ `run` $\to$ `integrate`). |
| **Durable Morning Synthesis Report** | **Missing** | N/A | Data is scattered across SQLite tables and individual CLI commands; no unified briefing document is produced. |
| **Autonomous Web Browsing** | **Explicitly deferred** | Out of scope | No browsing or external context retrieval is permitted or implemented in this stage. |

**Readiness Verdict:** The low-level isolation and verification mechanics are solid, but **AEO is currently unable to run safely unattended overnight**. Enabling autonomous execution without first establishing strict safety gates and action-level authorization would violate the core directive to protect the user's repository and ensure honest reporting.

---

## 2. Existing Architecture & Traced Execution Flow

AEO is built as a modular control plane adhering to clean architectural boundaries:

```mermaid
flowchart TD
    CLI["CLI Surface (src/cli/main.py)"] --> Orch["OrchestratorService (src/service/orchestrator.py)"]
    Orch --> Planner["PlanningEngine (src/planner/engine.py)"]
    Orch --> Review["PlanReviewService (src/review/service.py)"]
    Orch --> Scheduler["GraphExecutionScheduler (src/scheduler/graph_scheduler.py)"]
    Orch --> Worktree["WorktreeManager (src/worktree/manager.py)"]
    Orch --> Econ["BudgetGuard / UsageMeter (src/economics/)"]
    
    Scheduler --> SingleLoop["SingleTaskExecutionLoop (src/scheduler/single_task_loop.py)"]
    SingleLoop --> Runtime["VerifiedModelExecutor (src/runtime/executor.py)"]
    SingleLoop --> Verif["VerificationEngine (src/verification/engine.py)"]
    SingleLoop --> Diag["DiagnosticAnalyzer (src/diagnostics/analyzer.py)"]
    SingleLoop --> Chk["CheckpointManager (src/checkpoints/manager.py)"]
    
    Chk --> Repo["PersistenceRepository (SQLite: src/persistence/)"]
    Orch --> Repo
```

### 2.1 Trace of Current Execution Paths & Identified Breakpoints

1. **Intake & Repository Inspection (`src/service/orchestrator.py#L163-L298`):**
   - Discovers directory contents, filters secrets and `.git`, identifies test frameworks (`pytest`, `cargo`, `go test`, `npm`), and queries current branch.
   - *Breakpoint:* Does not inspect uncommitted working tree dirty status before planning; does not inspect compiler toolchain availability.

2. **Graph Planning (`src/planner/engine.py#L125-L270`):**
   - Synthesizes user specification and repo context into a `TaskGraph` (status `DRAFT`).
   - Validates DAG cycle absence, depth $\le 5$, and task count $\le 20$.
   - *Breakpoint:* Generates a task plan without inspecting proposed concrete shell commands or filesystem operations for security policy compliance.

3. **Human Approval Handshake (`src/review/service.py#L100-L160`):**
   - Requires manual calculation and matching of `compute_canonical_graph_hash(graph)`.
   - *Breakpoint:* Hard manual boundary. No automated policy evaluation exists; any unattended script calling `run_graph` on an unapproved graph crashes with `UnauthorizedGraphExecutionError`.

4. **Multi-Task Scheduling (`src/scheduler/graph_scheduler.py#L170-L549`):**
   - Executes approved tasks sequentially (`concurrency = 1`) in priority-descending topological order.
   - Evaluates `ready_tasks = graph.get_ready_tasks()`.
   - *Breakpoint:* If Task 1 fails terminally, `graph.propagate_failures()` pauses dependent tasks. Although independent tasks continue in the loop, the graph's terminal exit code is forced to `GraphExecutionStatus.FAILED`, and verified work from passing tasks is left unintegrated in `.aeo/worktrees/<task_id>`.

5. **Single-Task Execution & Verification (`src/scheduler/single_task_loop.py`):**
   - Allocates task worktree, captures baseline checkpoint, checks `BudgetGuard`, invokes model, and runs `VerificationEngine.run_command_isolated`.
   - *Breakpoint:* Verification timeout terminates only the immediate command subprocess; there is no overall task execution timeout or global session timer.

6. **Worktree Integration (`src/worktree/manager.py#L510-L750`):**
   - Separate, detached manual phase (`aeo integrate`).
   - Under `DIRECT_MERGE`, refuses to merge if user repository is dirty (`snapshot.is_dirty == True`).
   - `INTEGRATION_BRANCH` exists in code but is not wired into the execution loop.

---

## 3. Resolution of Critical Review Findings

This revised plan addresses all six review findings by re-architecting the dependencies and execution boundaries:

```mermaid
flowchart LR
    subgraph S0["Stage 0: Safety & Recovery Foundation"]
        S0_1["Timeouts & Watchdogs"]
        S0_2["Action-Level Sandbox"]
        S0_3["Crash & Orphan Cleanup"]
    end

    subgraph S1["Stage 1: Orchestration & Policy Gate"]
        S1_1["Unified Pipeline Runner"]
        S1_2["Action Authorization Contract"]
        S1_3["Dry-Run & Explicit Modes"]
    end

    subgraph S2["Stage 2: Dependency-Aware Staging"]
        S2_1["Base Ref Propagation"]
        S2_2["Continuous Staging Merges"]
        S2_3["Partial Success State"]
    end

    subgraph S3["Stage 3: Evidence & Acceptance"]
        S3_1["Durable Morning Report"]
        S3_2["E2E Disposable Acceptance"]
    end

    S0 --> S1 --> S2 --> S3
```

### Finding A — Safety Prerequisites Must Come First
*Correction:* Stage 0 is established as a mandatory safety foundation. Unattended execution cannot be enabled until hard wall-clock limits, process-tree termination, orphaned worktree recovery, and persistence failure boundaries are implemented and validated. Safety limits are enforced strictly by the orchestration runtime boundary (operating system timers, process signals, and preflight budget gates), never relying on the model to self-regulate.

### Finding B — Define a Real Authorization Contract
*Correction:* Replaced naive task-count heuristics with a concrete **Action Authorization Contract**. The policy evaluator parses and inspects proposed filesystem paths, shell command binaries, network egress flags, and target branches against strict allowlists. Unclassified or malformed actions fail closed. Autonomous approvals are cryptographically bound to a canonical content hash and permanently distinguished from human approvals in SQLite.

### Finding C — Specify Dependency-Aware Worktree & Integration Semantics
*Correction:* Defined exact branch lifecycle and base ref resolution. In sequential execution (`concurrency=1`), dependent tasks branch from the tip of the isolated staging branch (`aeo/staging/<project_id>`) which contains all verified prerequisite commits. Integration conflicts are distinguished from dirty-working-tree refusals. Passing independent tasks are continuously integrated, preserving partial progress even when a sibling task fails.

### Finding D — Separate Watchdog, Restart Recovery, and Automatic Resumption
*Correction:* De-conflicted recovery behaviors into three distinct layers:
1. *In-process watchdog:* Monitors per-task and global session wall-clock deadlines; terminates process trees on expiry.
2. *Process restart recovery:* Startup reconciliation detects stale locks, orphaned worktrees, and ambiguous task states from prior crashes without repeating completed work.
3. *Automatic resumption:* Explicitly documented that operating system daemon auto-restart is **deferred**. Resumption after host restart requires a manual `aeo resume` command. Budgets and authorization are never silently renewed.

### Finding E — Define Verifiable Evidence and Honest Reporting
*Correction:* Specified a durable, schema-backed evidence model. Clarified that empty stdout/stderr is valid for successful commands. Documented the limits of cryptographic hashes (integrity verification vs. semantic correctness). The morning report strictly derives from persisted database records and distinguishes six discrete task outcomes.

### Finding F — Calibrate All Claims to Actual Evidence
*Correction:* Applied strict evidentiary labels throughout. Removed unverified claims of "production-readiness" or "mathematical proof". Baseline test counts are documented as historical execution records.

---

## 4. Safety & Authorization Contract

To permit unattended execution, AEO must enforce a deterministic, fail-closed authorization boundary.

```mermaid
flowchart TD
    Plan["Candidate TaskGraph + Action Set"] --> Hash["Compute Canonical Content Hash"]
    Hash --> Eval{"Action Policy Evaluator"}
    
    Eval -- "Any Prohibited Path?" --> Reject["FAIL CLOSED: NEEDS_HUMAN"]
    Eval -- "Any Unwhitelisted Command?" --> Reject
    Eval -- "Sensitive Credential Access?" --> Reject
    Eval -- "Protected Branch Target?" --> Reject
    Eval -- "Budget > Ceiling?" --> Reject
    
    Eval -- "All Actions Whitelisted" --> Sign["Sign with AutonomousPolicySigner"]
    Sign --> Record["Persist PlanApprovalEvent (AUTONOMOUS_POLICY)"]
    Record --> Exec["Authorized for Execution Loop"]
```

### 4.1 Permitted and Prohibited Operations

1. **Filesystem Boundaries:**
   - *Permitted:* Read/write access strictly confined within `.aeo/worktrees/<task_id>/` and the project root directory (excluding protected files).
   - *Prohibited (Fail-Closed):* Any path containing `..` resolving outside the workspace, null bytes (`\x00`), or Windows drive-crossing symlinks.
   - *Sensitive Credential Patterns:* Absolute prohibition on `.env*`, `.git/config`, `id_rsa*`, `id_ed25519*`, `credentials.json`, `token.json`, `*.pem`, `*.key`, `settings.local.json`, and `.aws/` (enforced via `src/policies/confinement.py#is_sensitive_path`).

2. **Command & Shell Execution Restrictions:**
   - *Execution Model:* All verification and build tools must execute directly via `asyncio.create_subprocess_exec` with explicit argv parsing (`shlex.split`). Direct shell invocation (`cmd.exe /c`, `/bin/sh -c`) is prohibited.
   - *Allowlisted Toolchains:* Standard verified compilers and runners: `python`, `pytest`, `ruff`, `black`, `cargo`, `go`, `npm test`, `git status`, `git diff`, `git log`, `git add`, `git commit`.
   - *Prohibited Commands:* Network utilities (`curl`, `wget`, `nc`, `ssh`), system management (`format`, `shutdown`, `reboot`), destructive filesystem commands (`rm -rf /`, `del /s /q`), package publishing (`pip upload`, `npm publish`), and unquoted shell chaining operators (`;`, `&&`, `||`, `|`, `$()`).

3. **Repository Boundaries & Protected Branches:**
   - Execution is restricted to task branches (`aeo/task/<task_id>`) and the dedicated staging branch (`aeo/staging/<project_id>`).
   - Direct writes or merges to `master`, `main`, `production`, or `release/*` are strictly forbidden during unattended mode.

4. **Credential Redaction & Deferred Network Isolation:**
   - Subprocess environments strictly strip all provider and cloud credentials (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `AWS_SECRET_ACCESS_KEY`, etc.) via `sanitize_environment()`. Network utilities (`curl`, `wget`, `nc`, `ssh`) are blocked at the command allowlist layer.
   - *Important Security Boundary Note (F-S2-P1-1):* Credential redaction does NOT constitute OS-level outbound network socket isolation. OS-level network isolation (such as Windows Filtering Platform / Firewall rules, container isolation, or POSIX network namespaces) is not implemented in Stage 0 and is explicitly deferred.

### 4.2 Authorization Protocol & Immutability

1. **Deterministic Action Parsing:** Before approval, the planning engine must extract all proposed shell commands, verification commands, and target files across all task nodes.
2. **Fail-Closed Default:** If an action cannot be parsed, contains unrecognized flags, or attempts unclassified operations, the policy evaluator returns `DENY` with status `NEEDS_HUMAN`. A model-generated `LOW_RISK` label has zero authority.
3. **Identity & Provenance Separation:**
   - Human approvals record `reviewer_id = "operator:<name>"` with `review_mode = "HUMAN_OPERATOR"`.
   - Autonomous approvals record `reviewer_id = "policy:v1.0.0"` with `review_mode = "AUTONOMOUS_POLICY"`.
   - Both are persisted as immutable `PlanApprovalEvent` records in SQLite.
4. **Content Hash Binding & Material Change Invalidation:**
   - Approval is bound to `graph_content_hash = compute_canonical_graph_hash(graph)`.
   - If any task, command, or dependency is mutated, the hash invalidates immediately, raising `StaleApprovalError` and halting execution until re-authorized.

---

## 5. Dependency-Aware Worktree & Integration Semantics

Unattended multi-task execution requires precise Git semantics so that dependent tasks receive prerequisite code, independent tasks proceed without blocking, and the user's primary working tree remains untouched.

```mermaid
sequenceDiagram
    participant S as Scheduler
    participant W1 as Worktree (Task 1)
    participant Staging as Staging Branch (aeo/staging)
    participant W2 as Worktree (Task 2)
    participant User as Primary User Workspace

    Note over S,User: Primary repo HEAD remains untouched
    S->>W1: Allocate Worktree off Staging Tip (Commit C0)
    W1->>W1: Execute Edits & Run Verification (PASS)
    W1->>Staging: Safe Merge via Scratch Worktree (Commit C1)
    Note over Staging: Staging Branch now at C1
    
    S->>W2: Allocate Worktree off Staging Tip (Commit C1)
    Note over W2: Task 2 has full access to Task 1 changes!
    W2->>W2: Execute Edits & Run Verification (PASS)
    W2->>Staging: Safe Merge via Scratch Worktree (Commit C2)
    Note over Staging: Staging Branch now at C2
    
    Note over User: User wakes up: reviews git diff C0...C2 on staging branch
```

### 5.1 Worktree Lifecycle & Branch Architecture

1. **Dedicated Project Staging Branch:**
   - At run start, AEO creates an isolated staging branch: `aeo/staging/<project_id>` rooted at the user repository's current `HEAD` commit ($C_0$).
   - The user's active branch and working tree are never checked out, modified, or rebased.

2. **Sequential Task Execution (`concurrency = 1`):**
   - Concurrency remains strictly 1. This completely avoids concurrent Git index locks and parallel merge races.
   - For any ready task $T_i$:
     - A task branch `aeo/task/<task_id>` is allocated from the current tip of `aeo/staging/<project_id>`.
     - An isolated worktree is spawned under `.aeo/worktrees/<task_id>`.
     - *Prerequisite Visibility:* Because execution is topologically ordered, all satisfied prerequisites have already merged into `aeo/staging/<project_id>`. Thus, $T_i$ automatically starts with all verified prerequisite code.

3. **Continuous Staging Integration:**
   - Upon verification passing (`VerificationStatus.PASS`):
     - A detached scratch worktree (`.aeo/scratch_integ`) merges `aeo/task/<task_id>` into `aeo/staging/<project_id>` with `--no-ff`.
     - If clean, the staging branch advances to new commit $C_k$.
     - Task status transitions to `INTEGRATED`.
     - Worktree directory `.aeo/worktrees/<task_id>` is pruned (`CleanupPolicy.PRUNE_COMPLETED`).

4. **Integration Conflicts vs. Safety Refusals:**
   - *Integration Conflict:* If a merge into the staging branch fails, `git merge --abort` is immediately executed. The task transitions to `INTEGRATION_CONFLICT`. The staging branch remains clean at $C_{k-1}$. The task branch is preserved for diagnostics.
   - *Safety Refusal:* If `DIRECT_MERGE` was requested but the user's primary repo is dirty, AEO refuses merge and leaves the staging branch untouched, recording `SAFETY_REFUSAL_DIRTY_TREE`.

5. **Partial Success & Failure Isolation:**
   - If Task A fails, its worktree is preserved for forensic inspection.
   - `graph.propagate_failures()` pauses only tasks that depend on Task A.
   - Independent Task B continues execution, runs verification, and merges into the staging branch.
   - Final run status is marked `PARTIAL_SUCCESS`.

6. **Presentation to User:**
   - When the user inspects the project in the morning, AEO presents:
     - Cumulative diff: `git diff master...aeo/staging/<project_id>`
     - Instructions to merge: `git merge --no-ff aeo/staging/<project_id>` or `aeo integrate <project_id> --policy direct_merge`
     - Diagnostic commands to inspect failed task branches: `git log aeo/task/<failed_task_id>`.

---

## 6. Persistence, Recovery, and Resumption Semantics

To prevent runaway loops, resource leaks, or state corruption across unexpected crashes, AEO defines three distinct operational recovery levels.

### 6.1 Level 1: In-Process Watchdog & Cancellation

- **Global Wall-Clock Watchdog (`SessionTimeoutWatchdog`):**
  - Monitors total elapsed seconds against `max_session_seconds` (e.g. 28,800s = 8 hours).
  - Main loop checks deadline before selecting each task.
  - If global deadline is exceeded:
    1. Active task is cancelled cooperatively via `asyncio.wait_for`.
    2. Subprocess process trees are forcefully terminated via `kill_process_tree(pid)`.
    3. Active run status in SQLite is marked `INTERRUPTED_TIMEOUT`.
    4. Task status is transitioned to `PAUSED`.
    5. Exclusive workspace lock file (`.aeo/process.lock`) is released.
    6. Loop exits cleanly to generate the Morning Report.
- **Per-Task Execution Watchdog:**
  - Enforces per-task runtime ceiling (default: 900s = 15 minutes).
  - Subprocess timeouts raise `VerificationStatus.TIMEOUT`, incrementing attempt count without hanging the session.

### 6.2 Level 2: Process Restart Recovery

When the AEO CLI is invoked after an abrupt power loss, crash, or `kill -9`:
1. **Stale Lock Invalidation:**
   - `ProcessWorkspaceLock` inspects `.aeo/process.lock`.
   - Reads recorded PID and acquisition timestamp.
   - Calls `is_pid_alive(pid)`. If the OS confirms the PID does not exist or matches an unrelated binary, the lock is broken and logged as `STALE_LOCK_RECOVERED`.
2. **Abandoned Worktree & Subprocess Reaping:**
   - Scans `.aeo/worktrees/` and `.aeo/scratch_integ`.
   - Queries `git worktree list`. Any worktree not associated with an `ACTIVE` run in SQLite is pruned via `git worktree remove --force` followed by `git worktree prune`.
3. **Task State Reconciliation (`reconcile_graph_state`):**
   - Tasks left in `RUNNING` are transitioned to `PAUSED` then `READY` (attempt count preserved).
   - Tasks left in `VERIFYING` check the latest persisted `VerificationResult.evidence_hash`:
     - If evidence hash matches worktree snapshot commit $\implies$ transitions to `COMPLETED`.
     - Otherwise $\implies$ rolls back to pre-task baseline checkpoint and transitions to `READY`.
   - Tasks that were already `INTEGRATED` are validated against Git commit SHAs; completed work is never repeated.

### 6.3 Level 3: Automatic Resumption (Explicitly Deferred)

- **Release Contract:** Automatic operating system daemon recovery (via Windows Service, Task Scheduler, or systemd) is **explicitly deferred**.
- **Manual Resumption Requirement:** In this version, resumption after host reboot requires an explicit operator command:
  ```bash
  aeo resume <project_id>
  ```
- **Invariant Guarantees on Resumption:**
  - Original spend limits are preserved; committed costs are NOT reset to zero.
  - Wall-clock session timeouts account for prior consumed time.
  - Content hash and authorization approvals are re-validated; if repository files were manually altered during the interruption, resumption halts with `MISMATCH_DETECTED`.

---

## 7. Verifiable Evidence Schema & Reporting Contract

AEO must never report task success based on model assertion or unverified text generation. All claims in the Morning Report must originate from durable records in SQLite.

### 7.1 Durable Task Evidence Schema

For every task run, the following schema must be persisted in SQLite (`verification_results` and `runs` tables):

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "TaskExecutionEvidence",
  "type": "object",
  "required": [
    "run_id", "task_id", "project_id", "plan_version", "status",
    "working_directory", "start_time", "end_time", "duration_seconds",
    "commands", "overall_status", "evidence_hash"
  ],
  "properties": {
    "run_id": { "type": "string" },
    "task_id": { "type": "string" },
    "project_id": { "type": "string" },
    "plan_version": { "type": "integer" },
    "status": { "type": "string", "enum": ["COMPLETED", "VERIFIED", "FAILED", "PAUSED", "INTEGRATED", "CONFLICT"] },
    "source_revision": { "type": "string", "description": "Git commit SHA before task execution" },
    "worktree_path": { "type": "string" },
    "working_directory": { "type": "string" },
    "start_time": { "type": "string", "format": "date-time" },
    "end_time": { "type": "string", "format": "date-time" },
    "duration_seconds": { "type": "number" },
    "commands": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["command", "exit_code", "status", "duration_seconds"],
        "properties": {
          "command": { "type": "string" },
          "exit_code": { "type": "integer" },
          "status": { "type": "string", "enum": ["PASS", "FAIL", "TIMEOUT", "BLOCKED"] },
          "duration_seconds": { "type": "number" },
          "stdout": { "type": "string" },
          "stderr": { "type": "string" },
          "error_message": { "type": ["string", "null"] }
        }
      }
    },
    "overall_status": { "type": "string", "enum": ["PASS", "FAIL", "TIMEOUT", "BLOCKED"] },
    "evidence_hash": { "type": "string", "description": "SHA-256 hash of concatenated command outputs and exit codes" },
    "repair_attempts": { "type": "integer" },
    "failure_class": { "type": ["string", "null"] },
    "integrated_commit_sha": { "type": ["string", "null"] },
    "token_usage": {
      "type": "object",
      "properties": {
        "input_tokens": { "type": "integer" },
        "output_tokens": { "type": "integer" },
        "cost_usd": { "type": "number" }
      }
    }
  }
}
```

### 7.2 Evidence Truth & Limitations of Hashes

1. **Empty Output Semantics:** A verification command (e.g. `pytest -q`, `cargo check`, `git diff --quiet`) may succeed with an empty stdout/stderr and exit code 0. Zero output is explicitly treated as valid success, provided exit code is 0.
2. **Cryptographic Hash Limits:** The SHA-256 evidence hash guarantees that recorded stdout, stderr, and exit codes have not been altered in SQLite after execution. However:
   - A hash does *not* prove the test suite was semantically rigorous.
   - A hash does *not* prove compiler dependencies were untainted.
   - Therefore, the Morning Report displays both the hash and the human-readable summary of executed commands and return codes.

### 7.3 Morning Report Structure

The generated report (`.aeo/reports/morning_report_<project_id>.md`) presents six unambiguous task categories:

1. **Verified Completed Tasks:** Verification passed (`exit_code == 0`) and successfully merged into staging. Evidence hash and commit SHA provided.
2. **Execution Completed, Verification Failed:** Model generated edits, but compiler or test runner exited non-zero. Diagnostic error and repair attempts displayed.
3. **Blocked Tasks:** Downstream dependent tasks paused because a prerequisite failed.
4. **Failed Work:** Tasks that exhausted all INT-5 repair retries.
5. **Interrupted / Uncertain:** Tasks terminated mid-run by global session timeout or process termination. Checkpoint status documented.
6. **Overall Run Verdict:** Explicitly reported as `COMPLETED`, `PARTIAL_SUCCESS`, `BLOCKED`, `TIMEOUT`, or `FAILED`.

---

## 8. Dependency-Ordered Implementation Plan

The revised plan is organized into four sequential stages where safety and recovery precede unattended execution.

```mermaid
gantt
    title AEO Revised Implementation Sequence
    dateFormat  X
    axisFormat %s
    section Stage 0
    Safety & Recovery Foundation       :active, s0, 0, 10
    section Stage 1
    Single-Command Orchestration & Gate :s1, 10, 20
    section Stage 2
    Dependency-Aware Execution & Staging:s2, 20, 30
    section Stage 3
    Durable Reporting & E2E Acceptance  :s3, 30, 40
```

---

### Stage 0 — Safety & Recovery Foundation

#### 1. Objective
Establish the non-negotiable safety guardrails: global session timers, process-tree termination, strict action-level command/path filtering, orphaned worktree cleanup, and persistence failure handling.

#### 2. Existing Modules to Reuse
- `src/policies/confinement.py` (`is_command_permitted`, `is_path_inside_workspace`, `is_sensitive_path`)
- `src/verification/engine.py` (`kill_process_tree`, `sanitize_environment`)
- `src/worktree/lock.py` (`ProcessWorkspaceLock`, `is_pid_alive`)
- `src/checkpoints/recovery.py` (`ThreeTierRecoveryEngine`)

#### 3. Minimal Expected Source Changes
- Create `src/scheduler/watchdog.py`: `SessionTimeoutWatchdog` tracking wall-clock deadlines.
- Enhance `src/policies/confinement.py`: Add strict binary allowlists and reject shell subshell invocations.
- Enhance `src/worktree/manager.py`: Add `prune_orphaned_worktrees()` method invoked during startup.
- Update `src/persistence/repository.py`: Wrap write operations in fail-closed error boundaries.

#### 4. Dependencies
None; foundational.

#### 5. Failure Scenarios Addressed
- Command execution hangs indefinitely.
- Process killed via SIGTERM/SIGKILL leaving stale lock files.
- Path traversal attempt escaping workspace.
- Subprocess attempting network call or reading `.env`.

#### 6. Tests & Evidence Required
- `test_session_timeout_terminates_process_tree`: Verifies child and grandchild processes are terminated when watchdog fires.
- `test_stale_lock_recovery_dead_pid`: Verifies lock is safely acquired if previous owner process died.
- `test_confinement_rejects_subshells_and_chaining`: Verifies `pytest; rm -rf /` is blocked.
- `test_startup_prunes_abandoned_worktrees`: Verifies unlinked worktree directories are pruned.

#### 7. Acceptance Criteria
- 100% of subprocess timeouts terminate child process trees cleanly.
- Confined policies fail closed on all unwhitelisted commands or sensitive paths.
- Stale locks from dead PIDs are automatically recovered without operator intervention.

#### 8. Stop Conditions
If process-tree termination fails on Windows (`taskkill /F /T`) or Unix (`os.killpg`), stop and resolve platform compatibility before proceeding.

#### 9. Capabilities Explicitly Deferred
Automated OS daemon service registration.

---

### Stage 1 — Single-Command Orchestration & Authorization Gate

#### 1. Objective
Connect existing intake, pre-flight inspection, planning, review, and execution into a unified entry point, governed by a strict Action Authorization Contract and supporting dry-run execution.

#### 2. Existing Modules to Reuse
- `src/service/orchestrator.py` (`create_project`, `inspect_repository`, `generate_plan`)
- `src/review/service.py` (`PlanReviewService`, `compute_canonical_graph_hash`)
- `src/constitution/validator.py` (`ConstitutionComplianceAuditor`)

#### 3. Minimal Expected Source Changes
- Create `src/review/auto_approval.py`: `AutonomousApprovalPolicyGate` implementing action-level policy checks.
- Create `src/service/pipeline.py`: `AutonomousWorkerPipeline` coordinating end-to-end lifecycle.
- Update `src/service/orchestrator.py`: Add `audit_working_tree_cleanliness()` to pre-flight inspection.

#### 4. Dependencies
Requires Stage 0 safety foundation.

#### 5. Failure Scenarios Addressed
- Unattended pipeline attempting to execute without authorization.
- Plan mutated after approval (stale approval).
- Plan requesting unwhitelisted shell tools or targeting protected branches.
- Pre-existing uncommitted changes in user repository.

#### 6. Tests & Evidence Required
- `test_pipeline_dry_run_outputs_plan_without_execution`: Validates `--dry-run` stops before running tasks.
- `test_auto_approval_permits_whitelisted_actions`: Clean DAG with allowed commands receives `AUTONOMOUS_POLICY` approval.
- `test_auto_approval_fails_closed_on_unwhitelisted_command`: Plan with `curl` or `rm` triggers `NEEDS_HUMAN`.
- `test_approval_bound_to_stable_content_hash`: Mutating task after approval invalidates execution.

#### 7. Acceptance Criteria
- Single entrypoint coordinates intake $\to$ pre-flight $\to$ plan $\to$ authorization.
- Unapproved plans never dispatch to scheduler.
- Autonomous approvals are distinguished from human approvals in SQLite.

#### 8. Stop Conditions
If policy gate permits an unclassified action or fails to distinguish human vs. autonomous provenance, halt immediately.

#### 9. Capabilities Explicitly Deferred
Autonomous self-modification of policy allowlists.

---

### Stage 2 — Dependency-Aware Execution & Staging Integration

#### 1. Objective
Implement base ref propagation from the project staging branch, continuous staging merges of verified tasks, non-blocking failure progression, and partial success reporting.

#### 2. Existing Modules to Reuse
- `src/scheduler/graph_scheduler.py` (`run_graph`, `reconcile_graph_state`)
- `src/tasks/graph.py` (`get_ready_tasks`, `propagate_failures`)
- `src/worktree/manager.py` (`integrate_task`, `IntegrationPolicy.INTEGRATION_BRANCH`)

#### 3. Minimal Expected Source Changes
- Update `src/scheduler/graph_scheduler.py`:
  - Wire continuous integration: on task `VERIFIED`, immediately merge into staging branch.
  - Update `_resolve_task_base_ref`: base ref resolves to staging branch tip containing prerequisite commits.
  - Update `_determine_terminal_status`: support `PARTIAL_SUCCESS`.
- Update `src/worktree/manager.py`: Guarantee staging branch merges use isolated scratch worktrees and cleanly abort on conflict.

#### 4. Dependencies
Requires Stage 0 (safety) and Stage 1 (pipeline & gate).

#### 5. Failure Scenarios Addressed
- Task B depends on Task A but cannot see Task A's changes.
- Task A fails and halts unrelated Task C.
- Merge conflict on staging branch corrupts user workspace.
- Retrying a task generates duplicate Git commits.

#### 6. Tests & Evidence Required
- `test_dependent_task_sees_prerequisite_commit`: Task 2 worktree contains files created by Task 1.
- `test_independent_task_succeeds_when_sibling_fails`: In fork DAG, Task C completes and merges despite Task B failure.
- `test_staging_merge_conflict_isolation`: Conflicted merge aborts cleanly; staging branch remains uncorrupted.
- `test_terminal_status_partial_success`: Evaluates to `PARTIAL_SUCCESS` when 1 of 2 tasks succeeds.

#### 7. Acceptance Criteria
- Dependent tasks reliably build upon prerequisite changes.
- Passing independent tasks are integrated into staging branch even if other tasks fail.
- User's primary working tree remains 100% clean and untouched.

#### 8. Stop Conditions
If any operation modifies the user's active branch or leaves a dirty merge state on failure, abort immediately.

#### 9. Capabilities Explicitly Deferred
Multi-threaded concurrent task worktrees (`concurrency > 1`).

---

### Stage 3 — Durable Reporting & End-to-End Unattended Acceptance

#### 1. Objective
Implement the schema-backed `MorningReportGenerator` compiling Markdown and JSON reports strictly from SQLite, expose the unified CLI command `aeo overnight`, and execute the comprehensive disposable repository acceptance scenario.

#### 2. Existing Modules to Reuse
- `src/persistence/repository.py`
- `src/intelligence/analyzer.py`
- `src/cli/main.py`

#### 3. Minimal Expected Source Changes
- Create `src/reporting/morning_report.py`: `MorningReportGenerator` compiling verified evidence, diffs, and diagnostics.
- Update `src/cli/main.py`: Add `aeo overnight` command with options `--name`, `--spec`, `--timeout-hours`, `--max-budget`, `--dry-run`, `--json`.

#### 4. Dependencies
Requires Stages 0, 1, and 2.

#### 5. Failure Scenarios Addressed
- Incomplete or hallucinated execution reports.
- Report claiming success for unverified tasks.
- CLI failing to exit with appropriate status code on partial success or failure.

#### 6. Tests & Evidence Required
- `test_morning_report_derives_strictly_from_persisted_evidence`: Report rejects unpersisted claims.
- `test_morning_report_distinguishes_six_categories`: Verifies all 6 task outcome states are represented.
- `test_disposable_repo_acceptance_scenario`: Full 13-point end-to-end integration test in temporary Git repo.

#### 7. Acceptance Criteria
- `aeo overnight` runs from specification to completion without human interaction.
- Produces clean staging branch and valid `.aeo/reports/morning_report_<project_id>.md`.
- 100% of acceptance criteria in Section 9 pass.

#### 8. Stop Conditions
Acceptance fails if any task is reported completed without valid verification evidence.

#### 9. Capabilities Explicitly Deferred
Autonomous web browsing and remote git pushing.

---

## 9. End-to-End Acceptance Specification

The system's unattended capability must be certified against a repeatable, automated integration scenario executed in a disposable Git repository.

```mermaid
flowchart TD
    Init["Disposable Git Repo Initialized with Base Tests"] --> Dirty["Add Unrelated Uncommitted File to Working Tree"]
    Dirty --> Launch["Execute 'aeo overnight' Single Command"]
    Launch --> Pre["Pre-flight Audit & Staging Branch Creation"]
    Pre --> Plan["Generate 3-Task DAG (T1 -> T2, T3 Independent)"]
    Plan --> Gate["Action Authorization Policy Evaluation (PASS)"]
    
    Gate --> ExT1["Execute Task 1: Pass Verification -> Merge to Staging"]
    ExT1 --> ExT2["Execute Task 2: Injected Failure -> INT-5 Repair -> Terminal Fail"]
    ExT2 --> Block["Task 2 Downstream Dependents Blocked"]
    
    Gate --> ExT3["Execute Independent Task 3: Pass Verification -> Merge to Staging"]
    
    ExT3 --> Staging["Staging Branch Contains Verified T1 + T3 Commits"]
    Staging --> Report["Generate Morning Report (PARTIAL_SUCCESS)"]
    Report --> Verify["Audit Primary Working Tree: Original Dirty File Intact!"]
```

### 9.1 Disposable Repository Acceptance Scenario (13 Scenario Points)

1. **Objective Submission:** User submits engineering objective: *"Implement math utilities, string formatters, and logging adapter with unit tests"*.
2. **Repository Intake & Dirty State Injection:** Disposable repo initialized. An uncommitted scratch file (`scratch_notes.txt`) is deliberately placed in the root directory to verify dirty working tree preservation.
3. **Pre-flight & Staging Setup:** AEO inspects repo, detects Python/pytest, notes uncommitted file, and initializes isolated staging branch `aeo/staging/<project_id>` at baseline commit $C_0$.
4. **Planning & Action Extraction:** Planning engine generates 3-task DAG:
   - Task 1: `create_math_utils` (no prereqs)
   - Task 2: `create_string_formatters` (depends on Task 1)
   - Task 3: `create_logging_adapter` (independent root task)
5. **Policy Authorization Gate:** Evaluates actions. All paths within worktrees; all commands are `pytest` and `python`; spend within budget $\implies$ signed with `AUTONOMOUS_POLICY`.
6. **Execution of Prerequisite Task 1:** Spawns worktree off staging branch tip. Task 1 writes `math_utils.py` and `test_math.py`. Verification passes (`pytest test_math.py` exits 0). Immediately merges into staging branch (Commit $C_1$).
7. **Dependent Task Execution & Injected Failure:** Task 2 spawns worktree off staging branch tip $C_1$ (verifying it sees `math_utils.py`). An intentional syntax error or assertion defect is injected.
8. **Bounded Repair Attempt (INT-5):** Verification fails. Classified as `CLASS_A_REPAIRABLE`. Repair prompt synthesized. Attempt 2 executes. Injected defect persists $\implies$ attempts exhausted (`max_attempts = 2`). Task 2 transitions to `FAILED`.
9. **Failure Isolation:** Downstream dependents of Task 2 are set to `PAUSED`. Independent Task 3 is NOT blocked.
10. **Independent Task 3 Execution & Staging:** Task 3 spawns worktree off staging branch tip $C_1$. Writes `logger.py` and tests. Verification passes. Merges into staging branch (Commit $C_2$).
11. **Session Termination & Status:** Execution loop completes. Evaluates terminal status as `PARTIAL_SUCCESS`.
12. **Durable Morning Report Generation:** Writes `.aeo/reports/morning_report_<project_id>.md` and `.json`. Report details: Task 1 (COMPLETED), Task 2 (FAILED with diagnostics), Task 3 (COMPLETED), diff of $C_0 \dots C_2$, token spend, and recommendation to inspect staging branch.
13. **Primary Repository Invariant Verification:**
   - Primary branch remains on original branch.
   - Primary `HEAD` SHA is unchanged at $C_0$.
   - `scratch_notes.txt` remains uncommitted, unmodified, and unstaged.
   - Zero untracked or orphan files left in root.

### 9.2 Measurable Pass/Fail Criteria

- **PASS:** All 13 points complete; Task 1 and 3 commits exist on staging branch; primary working tree untouched; report accurately reflects `PARTIAL_SUCCESS`.
- **FAIL:** Any prompt was shown to user; Task 3 was blocked by Task 2; primary working tree was modified or overwritten; report claims Task 2 succeeded.

---

## 10. Autonomous Browsing — Explicitly Deferred

Autonomous web browsing, crawling, and external context retrieval are **explicitly out of scope** for this release. All context must be derived exclusively from local files, repository history, compiler messages, and user-provided specifications.

When autonomous browsing is designed in subsequent stages, it must implement these **seven mandatory architectural safeguards**:

1. **Read-Only Ingestion:** Headless browsers must operate in strictly unauthenticated, read-only mode. Form submissions, logins, external API POSTs, and state-modifying actions are blocked.
2. **SSRF-Resistant URL & IP Filtering:** Prohibit access to private/loopback IP ranges (`127.0.0.1`, `10.0.0.0/8`, `192.168.0.0/16`, `169.254.169.254` AWS metadata endpoints) and internal domain names.
3. **Strict Network & Response Quotas:** Enforce hard payload limits (e.g. max 2MB per page), connection timeouts (10s), and max pages fetched per run (e.g. 5).
4. **Prompt-Injection Containment:** External web content must be quarantined as untrusted data in an isolated envelope. Untrusted content must never be concatenated directly into system instruction blocks.
5. **Source Provenance & Content Integrity:** Every retrieved document must record source URL, fetch timestamp, HTTP headers, and SHA-256 body hash in SQLite.
6. **No Dynamic Execution:** Downloaded JavaScript, WASM, or active binaries must never be executed outside the sandboxed browser context.
7. **Explicit User Authorization:** Web browsing capabilities must be gated by explicit operator opt-in flags (`--allow-web-search`), disabled by default in overnight runs.

---

## 11. Risks, Unresolved Questions & Explicit Assumptions

### 11.1 Identified Architectural Risks & Mitigations

| Risk | Impact | Architectural Mitigation |
|---|---|---|
| **R1: Flaky Tests Cause False Failures** | Task fails verification intermittently, aborting dependent work. | Allow task verification spec to declare `retry_flaky = 1` for verification runs before classifying failure. |
| **R2: Subprocess Process Leaks on Windows** | Grandchild processes spawned by test suites survive task timeout. | Use `taskkill /F /T /PID <pid>` on Windows and POSIX process groups (`os.killpg`) on Unix. |
| **R3: Staging Branch Divergence from Primary Branch** | Long overnight run produces staging branch that conflicts with changes made by user on master. | Staging branch is presented as a branch/PR for human review; never automatically force-merged into active branches. |
| **R4: Model Hallucinates Unwhitelisted Tooling** | Model attempts to run uninstalled binaries (e.g. `pylint`), failing verification. | Pre-flight check inspects installed binaries in virtual environment and injects explicit allowed tool list into system prompt. |

### 11.2 Explicit Assumptions

- The host machine running AEO maintains power and operating system execution throughout the scheduled run (automatic OS reboot recovery is deferred).
- The Python virtual environment in which AEO executes has access to the target project's build dependencies (compilers, test runners).
- An 8-hour maximum wall-clock limit and $5.00 USD model spend ceiling are appropriate defaults for overnight runs.

### 11.3 Key Architectural Uncertainties to Resolve During Implementation

1. **Windows Subprocess Handle Inheritance:** Under Windows, open file handles held by child processes can occasionally prevent immediate directory deletion during worktree pruning. Stage 0 tests must verify retry-backed directory removal.
2. **Large Test Output Memory Consumption:** Very noisy test suites emitting tens of megabytes of logs could exhaust memory if not truncated before SQLite insertion. Enforced 512KB output truncation in `VerificationEngine` must be verified.

---

## 12. Final Statement of Verification

- **Codebase Modifications During This Audit:** **0 lines of production code, 0 lines of test code modified.**
- **Git Metadata State:** **0 commits created, 0 branches switched, 0 stashes created.**
- **Implementation Status of Proposed Stages:** **Stages 0 through 3 are specifications and designs. None are claimed to be implemented until source code and tests are committed under authorization.**
- **Document Status:** This specification is complete, dependency-ordered, verified against repository forensics, and ready for Stage 0 implementation.
