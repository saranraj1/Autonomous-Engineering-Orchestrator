# AEO Sprint 2 — Task Dependency Semantics & Lifecycle Audit

## Executive Summary

This review investigates the scheduler semantics, dependency ordering, stacked worktree branches, and persistence lifecycles in the Autonomous Engineering Orchestrator (AEO).

A key architectural question in multi-task engineering orchestrators is:
> *Can a dependent task B begin execution before its prerequisite task A has been integrated into the repository default branch?*

Our audit of [`src/scheduler/graph_scheduler.py`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/scheduler/graph_scheduler.py), [`src/scheduler/single_task_loop.py`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/scheduler/single_task_loop.py), and [`src/tasks/graph.py`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/tasks/graph.py) clarifies this design, identifies historical edge cases, details the fixes applied, and verifies dependency ordering under adverse conditions.

---

## 1. Task Lifecycle State Machine & Terminal Success

### 1.1. State Progression
A task in AEO progresses through the following states:
```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> IN_PROGRESS: Allocated to Worktree
    IN_PROGRESS --> VERIFYING: Actions executed
    VERIFYING --> READY_FOR_INTEGRATION: Verification Passed & Committed
    VERIFYING --> FAILED: Verification Failed
    READY_FOR_INTEGRATION --> INTEGRATED: Merged into default branch
    READY_FOR_INTEGRATION --> INTEGRATION_CONFLICT: Merge conflict detected
    INTEGRATION_CONFLICT --> RETAINED_FOR_DIAGNOSIS: Retained per policy
    FAILED --> RETAINED_FOR_DIAGNOSIS: Retained per policy
    INTEGRATED --> [*]
```

### 1.2. The Semantics of `READY_FOR_INTEGRATION` vs `INTEGRATED`

In [`src/scheduler/graph_scheduler.py`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/scheduler/graph_scheduler.py):
- When a task completes execution, passes verification, and creates its Git commit in its worktree, its `TaskStatus` transitions to `READY_FOR_INTEGRATION`.
- Its `WorktreeMetadata.lifecycle_state` transitions to `EXECUTION_COMPLETED` (or `VERIFIED`).
- The scheduler considers a task "successful" for prerequisite resolution once it reaches `READY_FOR_INTEGRATION` or `INTEGRATED`.

**Why this is intentional**:
Allowing dependent tasks to execute against `READY_FOR_INTEGRATION` prerequisites enables **stacked task branches**. If Task A builds a core data model and Task B builds an API endpoint on top of that model, Task B does not need to wait for human PR review or repository-level integration of Task A before beginning work.

### 1.3. Hardening Applied: Strict Prerequisite Commit Lineage

Prior to this audit, if Task B depended on Task A, `GraphScheduler._resolve_task_base_ref` attempted to look up `dep_wt.commit_sha`. However, `WorktreeMetadata` had only `head_commit_sha` and `base_commit_sha`, resulting in an `AttributeError`. Furthermore, if the commit SHA was missing or invalid, the system silently defaulted to the repository HEAD, breaking the dependency stack.

**Hardened Mechanics**:
1. Added `@property commit_sha` to [`src/worktree/models.py`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/worktree/models.py#L75-L80) returning `self.head_commit_sha or self.base_commit_sha`.
2. In [`GraphScheduler._resolve_task_base_ref`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/scheduler/graph_scheduler.py#L125-L145), the scheduler resolves the specific commit SHA of prerequisite Task A:
   - For single prerequisites, `base_ref = dep_wt.commit_sha`.
   - The child worktree is created directly branched from that commit: `git worktree add -b <child_branch> <path> <prerequisite_sha>`.
3. In [`WorktreeManager.allocate_worktree`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/worktree/manager.py#L180-L195), if `base_ref` is supplied, it is validated using `self.commit_exists(root, base_ref)` and `self.branch_exists(root, base_ref)`. If unreachable, allocation raises an explicit `ValueError`, refusing to branch from an arbitrary commit.

---

## 2. Dependency Scenarios & Empirical Test Findings

### 2.1. Simple A → B Dependency
- **Scenario**: Task A implements `multiply(a, b)`. Task B implements `square(x)` by importing `multiply`.
- **Observed Behavior**: Task B remains blocked in `PENDING` until Task A reaches `READY_FOR_INTEGRATION`. Task B's worktree is created branched from Task A's commit. Tests in Task B pass without requiring Task A to be integrated into `master`.

### 2.2. Stacked Branches (A → B → C)
- **Scenario**: Tested in [`tests/test_worktree_adversarial_sprint2.py::test_stacked_branches_a_b_c`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_worktree_adversarial_sprint2.py#L305-L350).
- **Execution**:
  - Task A adds `step_a.txt` -> commits SHA `A_SHA`.
  - Task B allocated with `base_ref=A_SHA`, adds `step_b.txt` -> commits SHA `B_SHA`.
  - Task C allocated with `base_ref=B_SHA`, adds `step_c.txt` -> commits SHA `C_SHA`.
- **Observed Git Lineage**:
  - `git log` in Task C's worktree confirms commit ancestry: `C_SHA` -> `B_SHA` -> `A_SHA` -> `master`.
  - Files `step_a.txt`, `step_b.txt`, and `step_c.txt` are all present in Worktree C.
  - Worktree A only contains `step_a.txt`.
  - Primary repository `master` contains none of the three files until integration.

### 2.3. Prerequisite Failure or Conflict Blocks Downstream
- **Prerequisite Verification Failure**: If Task A fails its verification suite, its status becomes `FAILED`. The topological queue in `GraphScheduler` refuses to dispatch Task B. Task B remains `PENDING` and is eventually marked blocked.
- **Prerequisite Integration Conflict**: If Task A encounters an `INTEGRATION_CONFLICT` during integration, downstream tasks are not merged into `master`, preventing conflict cascading.

### 2.4. Cyclic Dependencies and Invalid Task IDs
- `TaskGraph.topological_sort()` performs cycle detection using Kahn's algorithm or DFS back-edge detection. If a cycle (A → B → A) is introduced, `ValueError("Graph contains cycles")` is raised before any worktree allocation or execution can take place.

---

## 3. Persistence & Crash Recovery Semantics

### 3.1. SQLite Migration Safety
- Schema migration `v8_create_worktree_tables` in [`src/persistence/migrations.py`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/persistence/migrations.py) creates the `worktrees` table with foreign key `REFERENCES projects(id)`.
- Re-running migrations is idempotent; migrations track applied versions in `schema_migrations`.
- Foreign key constraints are enforced (`PRAGMA foreign_keys = ON`).

### 3.2. Disagreement Between Filesystem and Database
A critical failure injection scenario was tested:
- What happens if the process crashes midway between `git worktree add` and database update, or if the worktree directory is deleted externally?
- **Handling**:
  - [`WorktreeManager.detect_worktree_status`](file:///C:/Production%20level%20projects/autonomous%20engineering%20orchestrator/src/worktree/manager.py#L330-L380) checks both physical directory existence (`os.path.isdir`) and Git registry (`git worktree list --porcelain`).
  - If the directory was deleted externally, `detect_worktree_status` returns `(False, "Worktree directory does not exist on disk")`.
  - `reconcile_orphaned_worktrees()` detects the corruption, transitions the metadata state to `WorktreeLifecycleState.CORRUPTED`, sets `is_stale = True`, and runs `git worktree prune -v` to remove dead Git tracking pointers.
  - Subsequent calls to `allocate_worktree()` for that task cleanly recreate the worktree without crashing.

### 3.3. Distinction: Database Transaction vs Filesystem Mutation
- Database writes (SQLite) are atomic per query/transaction.
- Filesystem and Git mutations are **not atomic with SQLite writes**. There is no distributed two-phase commit between SQLite and the host OS filesystem or Git index.
- Therefore, AEO relies on **eventual reconciliation**: on process startup or before task dispatch, `reconcile_orphaned_worktrees()` audits the state of on-disk worktrees against SQLite metadata and reconciles discrepancies safely.
