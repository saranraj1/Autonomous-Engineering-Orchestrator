"""Persistence repository layer providing typed CRUD and atomic state transitions."""

import hashlib
import json
import secrets
import sqlite3
import uuid
from typing import Any
from src.project.models import Project
from src.tasks.models import (
    Task,
    TaskStatus,
    TaskPriority,
    validate_task_transition,
    utc_now_iso,
)
from src.tasks.graph import (
    TaskGraph,
    TaskDependency,
    GraphStatus,
    DependencyType,
    InvalidGraphStateError,
    GraphValidationError,
    LEGAL_GRAPH_TRANSITIONS,
)
from src.tasks.run import Run, RunStatus
from src.budgets.models import ExecutionBudget, BudgetMetric, MetricOrigin
from src.verification.models import (
    VerificationResult,
    VerificationStatus,
    VerificationCommandResult,
)
from src.checkpoints.models import Checkpoint, WorkspaceOwnership, GitSnapshot
from src.review.models import PlanApprovalEvent, ReviewAction
from src.diagnostics.models import (
    FailureRecord,
    FailureClass,
    RemediationStatus,
    DiagnosticDetail,
    DiagnosticConfidence,
    LEGAL_REMEDIATION_TRANSITIONS,
)
from src.discovery.models import DiscoveryProposal, DiscoveryAuditRecord
from src.documentation.models import DocumentationAuditReport, DocValidationFinding
from src.economics.models import (
    ModelInvocationRecord,
    ReservationTicket,
    BudgetReservationStatus,
    BudgetLimitMutationRecord,
    ReservationReconciliationRecord,
    ImmutableEvidenceViolationError,
    MetricOrigin as EconMetricOrigin,
)
from src.routing.models import RoutingDecision
from src.worktree.models import WorktreeMetadata, WorktreeLifecycleState
from src.persistence.database import DatabaseManager, BaseDatabaseBackend




def _safe_json_loads(value: Any, default: Any = None) -> Any:
    """Decodes JSON text or returns pre-parsed dict/list values (e.g. PostgreSQL JSONB)."""
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    return json.loads(value)


class PersistenceRepository:
    """Provides strongly typed CRUD operations and atomic transactional boundaries."""

    def __init__(self, db: DatabaseManager | BaseDatabaseBackend):
        self.db = db

    def claim_next_task(
        self,
        worker_id: str,
        lease_duration_seconds: int = 60,
        project_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Atomically leases the next READY task for a worker using backend-native atomic locking."""
        return self.db.claim_next_task(
            worker_id=worker_id,
            lease_duration_seconds=lease_duration_seconds,
            project_id=project_id,
        )

    # -------------------------------------------------------------------------
    # Project Operations
    # -------------------------------------------------------------------------

    def _row_get(self, row: Any, key: str, default: Any = None) -> Any:
        try:
            keys = row.keys()
            if key in keys:
                return row[key]
        except Exception:
            try:
                return row[key]
            except Exception:
                return default
        return default

    def create_project(self, project: Project) -> Project:
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO projects (id, name, root_path, specification, created_at, updated_at, metadata_json, org_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project.id,
                    project.name,
                    project.root_path,
                    project.specification,
                    project.created_at,
                    project.updated_at,
                    json.dumps(project.metadata) if project.metadata is not None else None,
                    project.org_id,
                ),
            )
        return project

    def get_project(self, project_id: str) -> Project | None:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM projects WHERE id = ?", (project_id,))
            row = cur.fetchone()
            if not row:
                return None
            return Project(
                id=row["id"],
                name=row["name"],
                root_path=row["root_path"],
                specification=row["specification"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                metadata=_safe_json_loads(row["metadata_json"], None),
                org_id=self._row_get(row, "org_id"),
            )
        finally:
            conn.close()

    def update_project(self, project: Project) -> Project:
        """Updates mutable fields (updated_at, metadata_json) of an existing Project."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE projects
                SET name = ?, root_path = ?, specification = ?, updated_at = ?, metadata_json = ?, org_id = ?
                WHERE id = ?
                """,
                (
                    project.name,
                    project.root_path,
                    project.specification,
                    project.updated_at,
                    json.dumps(project.metadata) if project.metadata is not None else None,
                    project.org_id,
                    project.id,
                ),
            )
            if cur.rowcount == 0:
                raise ValueError(f"Project '{project.id}' not found for update.")
        return project

    def list_projects(self, org_id: str | None = None) -> list[Project]:
        """Lists projects ordered by created_at (optionally tenant-filtered by org_id)."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            if org_id is not None:
                cur.execute("SELECT * FROM projects WHERE org_id = ? ORDER BY created_at ASC", (org_id,))
            else:
                cur.execute("SELECT * FROM projects ORDER BY created_at ASC")
            rows = cur.fetchall()
            return [
                Project(
                    id=row["id"],
                    name=row["name"],
                    root_path=row["root_path"],
                    specification=row["specification"],
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                    metadata=_safe_json_loads(row["metadata_json"], None),
                    org_id=self._row_get(row, "org_id"),
                )
                for row in rows
            ]
        finally:
            conn.close()

    # -------------------------------------------------------------------------
    # Task Operations
    # -------------------------------------------------------------------------

    def create_task(self, task: Task) -> Task:
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO tasks (
                    id, project_id, graph_version, title, description, status, priority, parent_id,
                    discovery_depth, is_required, discovery_reason,
                    acceptance_criteria_json, verification_commands_json, attempt_count,
                    max_attempts, created_at, updated_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task.id,
                    task.project_id,
                    task.graph_version,
                    task.title,
                    task.description,
                    task.status.value,
                    task.priority.value,
                    task.parent_id,
                    task.discovery_depth,
                    1 if task.is_required else 0,
                    task.discovery_reason,
                    json.dumps(task.acceptance_criteria),
                    json.dumps(task.verification_commands),
                    task.attempt_count,
                    task.max_attempts,
                    task.created_at,
                    task.updated_at,
                    json.dumps(task.metadata) if task.metadata is not None else None,
                ),
            )
        return task

    def update_task(self, task: Task) -> Task:
        """Updates mutable fields (status, attempt_count, max_attempts, updated_at, metadata_json) for an existing task."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            now = utc_now_iso()
            cur.execute(
                """
                UPDATE tasks
                SET status = ?, attempt_count = ?, max_attempts = ?, updated_at = ?, metadata_json = ?
                WHERE id = ?
                """,
                (
                    task.status.value,
                    task.attempt_count,
                    task.max_attempts,
                    now,
                    json.dumps(task.metadata) if task.metadata is not None else None,
                    task.id,
                ),
            )
            cur.execute("SELECT * FROM tasks WHERE id = ?", (task.id,))
            row = cur.fetchone()
            if not row:
                raise ValueError(f"Task '{task.id}' not found.")
            return self._row_to_task(row)

    def get_task(self, task_id: str) -> Task | None:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
            row = cur.fetchone()
            if not row:
                return None
            return self._row_to_task(row)
        finally:
            conn.close()

    def get_tasks(self, project_id: str, graph_version: int | None = None) -> list[Task]:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            if graph_version is not None:
                cur.execute(
                    "SELECT * FROM tasks WHERE project_id = ? AND graph_version = ? ORDER BY created_at ASC",
                    (project_id, graph_version),
                )
            else:
                cur.execute(
                    "SELECT * FROM tasks WHERE project_id = ? ORDER BY created_at ASC",
                    (project_id,),
                )
            return [self._row_to_task(row) for row in cur.fetchall()]
        finally:
            conn.close()

    def list_tasks_by_status(self, project_id: str, status: TaskStatus) -> list[Task]:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM tasks WHERE project_id = ? AND status = ? ORDER BY created_at ASC",
                (project_id, status.value),
            )
            return [self._row_to_task(row) for row in cur.fetchall()]
        finally:
            conn.close()

    def transition_task_status(self, task_id: str, target_status: TaskStatus) -> Task:
        """Atomically transitions task status within a single transaction, validating legal transitions."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
            row = cur.fetchone()
            if not row:
                raise ValueError(f"Task '{task_id}' not found.")

            current_status = TaskStatus(row["status"])
            validate_task_transition(current_status, target_status, task_id=task_id)

            now = utc_now_iso()
            if target_status == TaskStatus.RUNNING:
                cur.execute(
                    "UPDATE tasks SET status = ?, attempt_count = attempt_count + 1, updated_at = ? WHERE id = ?",
                    (target_status.value, now, task_id),
                )
            else:
                cur.execute(
                    "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                    (target_status.value, now, task_id),
                )

            # Reload updated task within same transaction
            cur.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
            updated_row = cur.fetchone()
            return self._row_to_task(updated_row)

    def _row_to_task(self, row: sqlite3.Row) -> Task:
        graph_version = row["graph_version"] if "graph_version" in row.keys() else 1
        discovery_depth = row["discovery_depth"] if "discovery_depth" in row.keys() and row["discovery_depth"] is not None else 0
        is_required = bool(row["is_required"]) if "is_required" in row.keys() and row["is_required"] is not None else True
        discovery_reason = row["discovery_reason"] if "discovery_reason" in row.keys() and row["discovery_reason"] is not None else ""
        return Task(
            id=row["id"],
            project_id=row["project_id"],
            graph_version=graph_version,
            title=row["title"],
            description=row["description"],
            status=TaskStatus(row["status"]),
            priority=TaskPriority(row["priority"]),
            parent_id=row["parent_id"],
            discovery_depth=discovery_depth,
            is_required=is_required,
            discovery_reason=discovery_reason,
            acceptance_criteria=_safe_json_loads(row["acceptance_criteria_json"], []),
            verification_commands=_safe_json_loads(row["verification_commands_json"], []),
            attempt_count=row["attempt_count"],
            max_attempts=row["max_attempts"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            metadata=_safe_json_loads(row["metadata_json"], None),
        )


    # -------------------------------------------------------------------------
    # Run Operations
    # -------------------------------------------------------------------------

    def create_run(self, run: Run) -> Run:
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO runs (
                    id, project_id, status, target_task_id, started_at, ended_at,
                    exit_reason, worktree_path, baseline_commit_sha, created_at,
                    updated_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.id,
                    run.project_id,
                    run.status.value,
                    run.target_task_id,
                    run.started_at,
                    run.ended_at,
                    run.exit_reason,
                    run.worktree_path,
                    run.baseline_commit_sha,
                    run.created_at,
                    run.updated_at,
                    json.dumps(run.metadata) if run.metadata is not None else None,
                ),
            )
        return run

    def get_run(self, run_id: str) -> Run | None:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM runs WHERE id = ?", (run_id,))
            row = cur.fetchone()
            if not row:
                return None
            return Run(
                id=row["id"],
                project_id=row["project_id"],
                status=RunStatus(row["status"]),
                target_task_id=row["target_task_id"],
                started_at=row["started_at"],
                ended_at=row["ended_at"],
                exit_reason=row["exit_reason"],
                worktree_path=row["worktree_path"],
                baseline_commit_sha=row["baseline_commit_sha"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                metadata=_safe_json_loads(row["metadata_json"], None),
            )
        finally:
            conn.close()

    def update_run_status(self, run_id: str, status: RunStatus, exit_reason: str | None = None) -> Run:
        with self.db.transaction() as conn:
            cur = conn.cursor()
            now = utc_now_iso()
            ended_at = now if status in (RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED) else None
            cur.execute(
                """
                UPDATE runs
                SET status = ?, exit_reason = COALESCE(?, exit_reason), ended_at = COALESCE(?, ended_at), updated_at = ?
                WHERE id = ?
                """,
                (status.value, exit_reason, ended_at, now, run_id),
            )
        return self.get_run(run_id)  # type: ignore

    def get_runs_for_task(self, task_id: str) -> list[Run]:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM runs WHERE target_task_id = ? ORDER BY created_at DESC", (task_id,))
            rows = cur.fetchall()
            return [
                Run(
                    id=row["id"],
                    project_id=row["project_id"],
                    status=RunStatus(row["status"]),
                    target_task_id=row["target_task_id"],
                    started_at=row["started_at"],
                    ended_at=row["ended_at"],
                    exit_reason=row["exit_reason"],
                    worktree_path=row["worktree_path"],
                    baseline_commit_sha=row["baseline_commit_sha"],
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                    metadata=_safe_json_loads(row["metadata_json"], None),
                )
                for row in rows
            ]
        finally:
            conn.close()

    # -------------------------------------------------------------------------
    # Execution Budget Operations
    # -------------------------------------------------------------------------

    def create_budget(self, budget: ExecutionBudget) -> ExecutionBudget:
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO execution_budgets (
                    id, project_id, run_id, task_id, max_wall_clock_seconds,
                    max_attempts, max_retries, max_parallel_tasks,
                    max_model_spend_usd, max_tokens_total,
                    wall_clock_consumed_seconds, attempts_consumed, retries_consumed,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    budget.id,
                    budget.project_id,
                    budget.run_id,
                    budget.task_id,
                    budget.max_wall_clock_seconds,
                    budget.max_attempts,
                    budget.max_retries,
                    budget.max_parallel_tasks,
                    budget.max_model_spend_usd,
                    budget.max_tokens_total,
                    budget.wall_clock_consumed_seconds,
                    budget.attempts_consumed,
                    budget.retries_consumed,
                    budget.created_at,
                    budget.updated_at,
                ),
            )
            for m in budget.metrics:
                cur.execute(
                    """
                    INSERT INTO budget_metrics (id, budget_id, name, value, unit, origin, recorded_at, details_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (m.id, budget.id, m.name, m.value, m.unit, m.origin.value, m.recorded_at, json.dumps(m.details) if m.details else None),
                )
        return budget

    def get_budget(self, budget_id: str) -> ExecutionBudget | None:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM execution_budgets WHERE id = ?", (budget_id,))
            row = cur.fetchone()
            if not row:
                return None

            cur.execute("SELECT * FROM budget_metrics WHERE budget_id = ?", (budget_id,))
            metric_rows = cur.fetchall()
            metrics = [
                BudgetMetric(
                    id=m_row["id"],
                    name=m_row["name"],
                    value=m_row["value"],
                    unit=m_row["unit"],
                    origin=MetricOrigin(m_row["origin"]),
                    recorded_at=m_row["recorded_at"],
                    details=_safe_json_loads(m_row["details_json"], None),
                )
                for m_row in metric_rows
            ]

            return ExecutionBudget(
                id=row["id"],
                project_id=row["project_id"],
                run_id=row["run_id"],
                task_id=row["task_id"],
                max_wall_clock_seconds=row["max_wall_clock_seconds"],
                max_attempts=row["max_attempts"],
                max_retries=row["max_retries"],
                max_parallel_tasks=row["max_parallel_tasks"],
                max_model_spend_usd=row["max_model_spend_usd"] if "max_model_spend_usd" in row.keys() else 100.0,
                max_tokens_total=row["max_tokens_total"] if "max_tokens_total" in row.keys() else 10000000,
                wall_clock_consumed_seconds=row["wall_clock_consumed_seconds"],
                attempts_consumed=row["attempts_consumed"],
                retries_consumed=row["retries_consumed"],
                metrics=metrics,
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
        finally:
            conn.close()

    def get_budget_by_project(self, project_id: str) -> ExecutionBudget | None:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM execution_budgets WHERE project_id = ? ORDER BY created_at DESC LIMIT 1", (project_id,))
            row = cur.fetchone()
            if not row:
                return None
            return self.get_budget(row["id"])
        finally:
            conn.close()

    def record_budget_metric(self, budget_id: str, metric: BudgetMetric) -> BudgetMetric:
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO budget_metrics (id, budget_id, name, value, unit, origin, recorded_at, details_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (metric.id, budget_id, metric.name, metric.value, metric.unit, metric.origin.value, metric.recorded_at, json.dumps(metric.details) if metric.details else None),
            )
            cur.execute("UPDATE execution_budgets SET updated_at = ? WHERE id = ?", (utc_now_iso(), budget_id))
        return metric

    # -------------------------------------------------------------------------
    # Verification Result Operations
    # -------------------------------------------------------------------------

    def create_verification_result(self, result: VerificationResult) -> VerificationResult:
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO verification_results (
                    id, task_id, run_id, passed, status, summary, created_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.id,
                    result.task_id,
                    result.run_id,
                    1 if result.passed else 0,
                    result.status.value,
                    result.summary,
                    result.created_at,
                    json.dumps(result.metadata) if result.metadata is not None else None,
                ),
            )
            for cmd in result.command_results:
                cur.execute(
                    """
                    INSERT INTO verification_command_results (
                        verification_result_id, command, exit_code, stdout, stderr,
                        duration_seconds, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        result.id,
                        cmd.command,
                        cmd.exit_code,
                        cmd.stdout,
                        cmd.stderr,
                        cmd.duration_seconds,
                        cmd.start_time,
                    ),
                )
        return result

    def get_verification_result(self, result_id: str) -> VerificationResult | None:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM verification_results WHERE id = ?", (result_id,))
            row = cur.fetchone()
            if not row:
                return None

            cur.execute("SELECT * FROM verification_command_results WHERE verification_result_id = ?", (result_id,))
            cmd_rows = cur.fetchall()
            command_results = [
                VerificationCommandResult(
                    command=c_row["command"],
                    exit_code=c_row["exit_code"],
                    stdout=c_row["stdout"],
                    stderr=c_row["stderr"],
                    duration_seconds=c_row["duration_seconds"],
                    start_time=c_row["timestamp"],
                    end_time=c_row["timestamp"],
                )
                for c_row in cmd_rows
            ]

            meta_dict = _safe_json_loads(row["metadata_json"], None)
            ev_hash = (meta_dict or {}).get("evidence_hash", "") if meta_dict else ""

            return VerificationResult(
                id=row["id"],
                task_id=row["task_id"],
                run_id=row["run_id"],
                passed=bool(row["passed"]),
                status=VerificationStatus(row["status"]),
                command_results=tuple(command_results),
                summary=row["summary"],
                evidence_hash=ev_hash,
                created_at=row["created_at"],
                metadata=meta_dict,
            )
        finally:
            conn.close()

    def get_latest_verification_result(self, task_id: str) -> VerificationResult | None:
        """Retrieves the most recent verification result for a specific task."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT id FROM verification_results WHERE task_id = ? ORDER BY created_at DESC LIMIT 1",
                (task_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            return self.get_verification_result(row["id"])
        finally:
            conn.close()

    # -------------------------------------------------------------------------
    # Checkpoint Operations
    # -------------------------------------------------------------------------

    def create_checkpoint(self, checkpoint: Checkpoint) -> Checkpoint:
        with self.db.transaction() as conn:
            cur = conn.cursor()
            meta = dict(checkpoint.metadata) if checkpoint.metadata is not None else {}
            if checkpoint.evidence_hash:
                meta["evidence_hash"] = checkpoint.evidence_hash
            cur.execute(
                """
                INSERT INTO checkpoints (
                    id, task_id, run_id, git_commit_sha, git_status, worktree_path,
                    verification_result_id, runtime_version, orchestrator_version,
                    task_state, resume_notes, created_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    checkpoint.id,
                    checkpoint.task_id,
                    checkpoint.run_id,
                    checkpoint.git_commit_sha,
                    checkpoint.git_status,
                    checkpoint.worktree_path,
                    checkpoint.verification_result_id,
                    checkpoint.runtime_version,
                    checkpoint.orchestrator_version,
                    checkpoint.task_state,
                    checkpoint.resume_notes,
                    checkpoint.created_at,
                    json.dumps(meta) if meta else None,
                ),
            )
        return checkpoint

    def get_latest_checkpoint_for_task(self, task_id: str) -> Checkpoint | None:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM checkpoints WHERE task_id = ? ORDER BY created_at DESC LIMIT 1",
                (task_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            meta = _safe_json_loads(row["metadata_json"], {})
            
            ownership_str = meta.get("workspace_ownership", WorkspaceOwnership.PRIMARY_USER_WORKSPACE.value)
            ownership = WorkspaceOwnership(ownership_str)
            
            git_snap_dict = meta.get("git_snapshot", {})
            git_snap = GitSnapshot(
                commit_sha=git_snap_dict.get("commit_sha", row["git_commit_sha"] or ""),
                branch=git_snap_dict.get("branch", ""),
                is_dirty=git_snap_dict.get("is_dirty", row["git_status"] == "dirty"),
                status_porcelain=git_snap_dict.get("status_porcelain", ""),
                staged_diff=git_snap_dict.get("staged_diff", ""),
                unstaged_diff=git_snap_dict.get("unstaged_diff", ""),
                untracked_files=git_snap_dict.get("untracked_files", []),
            )

            return Checkpoint(
                id=row["id"],
                task_id=row["task_id"],
                run_id=row["run_id"],
                task_state=row["task_state"],
                attempt_count=meta.get("attempt_count", 0),
                git_commit_sha=row["git_commit_sha"],
                git_status=row["git_status"],
                worktree_path=row["worktree_path"],
                workspace_path=row["worktree_path"],
                workspace_ownership=ownership,
                git_snapshot=git_snap,
                verification_result_id=row["verification_result_id"],
                evidence_hash=meta.get("evidence_hash"),
                tier_a_available=meta.get("tier_a_available", False),
                budget_snapshot=meta.get("budget_snapshot"),
                runtime_version=row["runtime_version"],
                orchestrator_version=row["orchestrator_version"],
                resume_notes=row["resume_notes"],
                created_at=row["created_at"],
                metadata=meta,
            )
        finally:
            conn.close()

    # -------------------------------------------------------------------------
    # Task Graph & Dependency Operations
    # -------------------------------------------------------------------------

    def create_graph(self, graph: TaskGraph) -> TaskGraph:
        """Persists a complete TaskGraph including its tasks and dependencies in a single atomic transaction."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            
            # Check for duplicate (project_id, version)
            cur.execute(
                "SELECT id FROM task_graphs WHERE project_id = ? AND version = ?",
                (graph.project_id, graph.version),
            )
            if cur.fetchone():
                raise ValueError(
                    f"TaskGraph for project '{graph.project_id}' version {graph.version} already exists."
                )

            # Insert task_graphs record
            cur.execute(
                """
                INSERT INTO task_graphs (id, project_id, version, status, created_at, updated_at, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    graph.id,
                    graph.project_id,
                    graph.version,
                    graph.status.value,
                    graph.created_at,
                    graph.updated_at,
                    json.dumps(graph.metadata) if graph.metadata else None,
                ),
            )

            # Insert all tasks associated with this graph version
            for task in graph.tasks.values():
                cur.execute(
                    """
                    INSERT INTO tasks (
                        id, project_id, graph_version, title, description, status, priority, parent_id,
                        discovery_depth, is_required, discovery_reason,
                        acceptance_criteria_json, verification_commands_json, attempt_count,
                        max_attempts, created_at, updated_at, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (project_id, graph_version, id) DO UPDATE SET
                        title = EXCLUDED.title,
                        description = EXCLUDED.description,
                        status = EXCLUDED.status,
                        priority = EXCLUDED.priority,
                        parent_id = EXCLUDED.parent_id,
                        discovery_depth = EXCLUDED.discovery_depth,
                        is_required = EXCLUDED.is_required,
                        discovery_reason = EXCLUDED.discovery_reason,
                        acceptance_criteria_json = EXCLUDED.acceptance_criteria_json,
                        verification_commands_json = EXCLUDED.verification_commands_json,
                        attempt_count = EXCLUDED.attempt_count,
                        max_attempts = EXCLUDED.max_attempts,
                        created_at = EXCLUDED.created_at,
                        updated_at = EXCLUDED.updated_at,
                        metadata_json = EXCLUDED.metadata_json
                    """,
                    (
                        task.id,
                        graph.project_id,
                        graph.version,
                        task.title,
                        task.description,
                        task.status.value,
                        task.priority.value,
                        task.parent_id,
                        task.discovery_depth,
                        1 if task.is_required else 0,
                        task.discovery_reason,
                        json.dumps(task.acceptance_criteria),
                        json.dumps(task.verification_commands),
                        task.attempt_count,
                        task.max_attempts,
                        task.created_at,
                        task.updated_at,
                        json.dumps(task.metadata) if task.metadata is not None else None,
                    ),
                )


            # Insert all dependencies
            for dep in graph.dependencies:
                if dep.task_id not in graph.tasks or dep.depends_on_task_id not in graph.tasks:
                    raise ValueError(
                        f"Cannot persist dependency ({dep.task_id} -> {dep.depends_on_task_id}): "
                        f"both tasks must exist within graph version {graph.version}."
                    )
                if dep.task_id == dep.depends_on_task_id:
                    raise ValueError(f"Self-dependency rejected: task '{dep.task_id}' cannot depend on itself.")

                cur.execute(
                    """
                    INSERT INTO task_dependencies (
                        project_id, graph_version, task_id, depends_on_task_id, dependency_type, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        graph.project_id,
                        graph.version,
                        dep.task_id,
                        dep.depends_on_task_id,
                        dep.dependency_type.value,
                        dep.created_at,
                    ),
                )

        return graph

    def save_graph(self, graph: TaskGraph) -> TaskGraph:
        """Saves a task graph. If existing, updates tasks and dependencies only if graph is in DRAFT status."""
        existing = self.get_graph(graph.project_id, graph.version)
        if not existing:
            return self.create_graph(graph)

        if existing.status in (GraphStatus.ACTIVE, GraphStatus.ARCHIVED):
            raise InvalidGraphStateError(
                f"Cannot mutate structure of an {existing.status.value} task graph. "
                f"Create a new graph version instead."
            )

        with self.db.transaction() as conn:
            cur = conn.cursor()
            now = utc_now_iso()
            
            # Update task_graphs
            cur.execute(
                """
                UPDATE task_graphs
                SET status = ?, updated_at = ?, metadata_json = ?
                WHERE project_id = ? AND version = ?
                """,
                (
                    graph.status.value,
                    now,
                    json.dumps(graph.metadata) if graph.metadata else None,
                    graph.project_id,
                    graph.version,
                ),
            )

            # Delete old dependencies and tasks for this graph version
            cur.execute(
                "DELETE FROM task_dependencies WHERE project_id = ? AND graph_version = ?",
                (graph.project_id, graph.version),
            )
            cur.execute(
                "DELETE FROM tasks WHERE project_id = ? AND graph_version = ?",
                (graph.project_id, graph.version),
            )

            # Re-insert tasks
            for task in graph.tasks.values():
                cur.execute(
                    """
                    INSERT INTO tasks (
                        id, project_id, graph_version, title, description, status, priority, parent_id,
                        discovery_depth, is_required, discovery_reason,
                        acceptance_criteria_json, verification_commands_json, attempt_count,
                        max_attempts, created_at, updated_at, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (project_id, graph_version, id) DO UPDATE SET
                        title = EXCLUDED.title,
                        description = EXCLUDED.description,
                        status = EXCLUDED.status,
                        priority = EXCLUDED.priority,
                        parent_id = EXCLUDED.parent_id,
                        discovery_depth = EXCLUDED.discovery_depth,
                        is_required = EXCLUDED.is_required,
                        discovery_reason = EXCLUDED.discovery_reason,
                        acceptance_criteria_json = EXCLUDED.acceptance_criteria_json,
                        verification_commands_json = EXCLUDED.verification_commands_json,
                        attempt_count = EXCLUDED.attempt_count,
                        max_attempts = EXCLUDED.max_attempts,
                        created_at = EXCLUDED.created_at,
                        updated_at = EXCLUDED.updated_at,
                        metadata_json = EXCLUDED.metadata_json
                    """,
                    (
                        task.id,
                        graph.project_id,
                        graph.version,
                        task.title,
                        task.description,
                        task.status.value,
                        task.priority.value,
                        task.parent_id,
                        task.discovery_depth,
                        1 if task.is_required else 0,
                        task.discovery_reason,
                        json.dumps(task.acceptance_criteria),
                        json.dumps(task.verification_commands),
                        task.attempt_count,
                        task.max_attempts,
                        task.created_at,
                        task.updated_at,
                        json.dumps(task.metadata) if task.metadata is not None else None,
                    ),
                )

            # Re-insert dependencies
            for dep in graph.dependencies:
                cur.execute(
                    """
                    INSERT INTO task_dependencies (
                        project_id, graph_version, task_id, depends_on_task_id, dependency_type, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        graph.project_id,
                        graph.version,

                        dep.task_id,
                        dep.depends_on_task_id,
                        dep.dependency_type.value,
                        dep.created_at,
                    ),
                )

        return graph

    def get_graph(self, project_id: str, version: int = 1) -> TaskGraph | None:
        """Reconstructs a full TaskGraph from SQLite persistence for a specific project and version."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM task_graphs WHERE project_id = ? AND version = ?",
                (project_id, version),
            )
            g_row = cur.fetchone()
            if not g_row:
                return None

            # Load tasks for this project & graph version
            cur.execute(
                "SELECT * FROM tasks WHERE project_id = ? AND graph_version = ? ORDER BY created_at ASC",
                (project_id, version),
            )
            tasks_dict = {row["id"]: self._row_to_task(row) for row in cur.fetchall()}

            # Load dependencies for this project & graph version
            cur.execute(
                "SELECT * FROM task_dependencies WHERE project_id = ? AND graph_version = ? ORDER BY id ASC",
                (project_id, version),
            )
            deps = [
                TaskDependency(
                    project_id=row["project_id"],
                    graph_version=row["graph_version"],
                    task_id=row["task_id"],
                    depends_on_task_id=row["depends_on_task_id"],
                    dependency_type=DependencyType(row["dependency_type"]),
                    created_at=row["created_at"],
                )
                for row in cur.fetchall()
            ]

            return TaskGraph(
                id=g_row["id"],
                project_id=g_row["project_id"],
                version=g_row["version"],
                status=GraphStatus(g_row["status"]),
                tasks=tasks_dict,
                dependencies=deps,
                created_at=g_row["created_at"],
                updated_at=g_row["updated_at"],
                metadata=_safe_json_loads(g_row["metadata_json"], {}),
            )
        finally:
            conn.close()

    def get_active_graph(self, project_id: str) -> TaskGraph | None:
        """Retrieves the currently ACTIVE TaskGraph for a project."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT version FROM task_graphs WHERE project_id = ? AND status = ?",
                (project_id, GraphStatus.ACTIVE.value),
            )
            row = cur.fetchone()
            if not row:
                return None
            return self.get_graph(project_id, version=row["version"])
        finally:
            conn.close()

    def update_graph_status(self, project_id: str, version: int, target_status: GraphStatus) -> TaskGraph:
        """Atomically updates graph status according to legal lifecycle transitions."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM task_graphs WHERE project_id = ? AND version = ?",
                (project_id, version),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError(f"TaskGraph for project '{project_id}' version {version} not found.")

            current_status = GraphStatus(row["status"])
            allowed = LEGAL_GRAPH_TRANSITIONS.get(current_status, set())
            if target_status not in allowed:
                raise InvalidGraphStateError(
                    f"Invalid graph transition: cannot transition from {current_status.value} to {target_status.value}. "
                    f"Allowed transitions from {current_status.value}: {[s.value for s in allowed]}"
                )

            now = utc_now_iso()

            # If activating, archive any previously ACTIVE graph for the same project
            if target_status == GraphStatus.ACTIVE:
                cur.execute(
                    """
                    UPDATE task_graphs
                    SET status = ?, updated_at = ?
                    WHERE project_id = ? AND status = ? AND version != ?
                    """,
                    (GraphStatus.ARCHIVED.value, now, project_id, GraphStatus.ACTIVE.value, version),
                )

            cur.execute(
                "UPDATE task_graphs SET status = ?, updated_at = ? WHERE project_id = ? AND version = ?",
                (target_status.value, now, project_id, version),
            )

        return self.get_graph(project_id, version)  # type: ignore

    def list_graph_versions(self, project_id: str) -> list[TaskGraph]:
        """Lists all graph versions for a project, sorted by version ascending."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT version FROM task_graphs WHERE project_id = ? ORDER BY version ASC",
                (project_id,),
            )
            versions = [row["version"] for row in cur.fetchall()]
            return [self.get_graph(project_id, v) for v in versions if self.get_graph(project_id, v) is not None]  # type: ignore
        finally:
            conn.close()

    def save_task_dependency(self, dependency: TaskDependency) -> TaskDependency:
        """Saves a single task dependency edge with strict foreign-key and cross-version validation."""
        if dependency.task_id == dependency.depends_on_task_id:
            raise ValueError(
                f"Self-dependency rejected: task '{dependency.task_id}' cannot depend on itself."
            )

        with self.db.transaction() as conn:
            cur = conn.cursor()
            
            # Check graph exists and is not ACTIVE
            cur.execute(
                "SELECT status FROM task_graphs WHERE project_id = ? AND version = ?",
                (dependency.project_id, dependency.graph_version),
            )
            g_row = cur.fetchone()
            if not g_row:
                raise ValueError(
                    f"TaskGraph for project '{dependency.project_id}' version {dependency.graph_version} not found."
                )
            if GraphStatus(g_row["status"]) in (GraphStatus.ACTIVE, GraphStatus.ARCHIVED):
                raise InvalidGraphStateError(
                    f"Cannot add dependency to an {g_row['status']} task graph."
                )

            # Check both tasks exist in the same project and graph version
            cur.execute(
                "SELECT id FROM tasks WHERE project_id = ? AND graph_version = ? AND id = ?",
                (dependency.project_id, dependency.graph_version, dependency.task_id),
            )
            if not cur.fetchone():
                raise ValueError(
                    f"Downstream task '{dependency.task_id}' does not exist in project '{dependency.project_id}' "
                    f"graph version {dependency.graph_version}."
                )

            cur.execute(
                "SELECT id FROM tasks WHERE project_id = ? AND graph_version = ? AND id = ?",
                (dependency.project_id, dependency.graph_version, dependency.depends_on_task_id),
            )
            if not cur.fetchone():
                raise ValueError(
                    f"Prerequisite task '{dependency.depends_on_task_id}' does not exist in project '{dependency.project_id}' "
                    f"graph version {dependency.graph_version}."
                )

            cur.execute(
                """
                INSERT INTO task_dependencies (
                    project_id, graph_version, task_id, depends_on_task_id, dependency_type, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    dependency.project_id,
                    dependency.graph_version,
                    dependency.task_id,
                    dependency.depends_on_task_id,
                    dependency.dependency_type.value,
                    dependency.created_at,
                ),
            )
        return dependency

    def load_graph_dependencies(self, project_id: str, version: int) -> list[TaskDependency]:
        """Loads all task dependencies for a specific project and graph version."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM task_dependencies WHERE project_id = ? AND graph_version = ? ORDER BY id ASC",
                (project_id, version),
            )
            return [
                TaskDependency(
                    project_id=row["project_id"],
                    graph_version=row["graph_version"],
                    task_id=row["task_id"],
                    depends_on_task_id=row["depends_on_task_id"],
                    dependency_type=DependencyType(row["dependency_type"]),
                    created_at=row["created_at"],
                )
                for row in cur.fetchall()
            ]
        finally:
            conn.close()

    def record_approval_event(self, event: PlanApprovalEvent, target_status: GraphStatus) -> TaskGraph:
        """Atomically records a plan approval/review audit event and updates graph status."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM task_graphs WHERE project_id = ? AND version = ?",
                (event.project_id, event.graph_version),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError(
                    f"TaskGraph for project '{event.project_id}' version {event.graph_version} not found."
                )

            current_status = GraphStatus(row["status"])
            allowed = LEGAL_GRAPH_TRANSITIONS.get(current_status, set())
            if target_status not in allowed:
                raise InvalidGraphStateError(
                    f"Invalid graph transition: cannot transition from {current_status.value} to {target_status.value}. "
                    f"Allowed transitions from {current_status.value}: {[s.value for s in allowed]}"
                )

            now = utc_now_iso()

            # If activating, archive any previously ACTIVE graph for the same project
            if target_status == GraphStatus.ACTIVE:
                cur.execute(
                    """
                    UPDATE task_graphs
                    SET status = ?, updated_at = ?
                    WHERE project_id = ? AND status = ? AND version != ?
                    """,
                    (GraphStatus.ARCHIVED.value, now, event.project_id, GraphStatus.ACTIVE.value, event.graph_version),
                )

            # Update graph status
            cur.execute(
                "UPDATE task_graphs SET status = ?, updated_at = ? WHERE project_id = ? AND version = ?",
                (target_status.value, now, event.project_id, event.graph_version),
            )

            # Insert immutable audit event
            meta_json = json.dumps(event.metadata) if event.metadata else None
            cur.execute(
                """
                INSERT INTO plan_approval_events (
                    id, project_id, graph_version, reviewer_id, action, graph_content_hash,
                    previous_status, resulting_status, reason, created_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.id,
                    event.project_id,
                    event.graph_version,
                    event.reviewer_id,
                    event.action.value,
                    event.graph_content_hash,
                    current_status.value,
                    target_status.value,
                    event.reason,
                    event.created_at or now,
                    meta_json,
                ),
            )

        return self.get_graph(event.project_id, event.graph_version)  # type: ignore

    def get_approval_events(self, project_id: str, version: int | None = None) -> list[PlanApprovalEvent]:
        """Retrieves immutable audit history of plan approval events."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            if version is not None:
                cur.execute(
                    "SELECT * FROM plan_approval_events WHERE project_id = ? AND graph_version = ? ORDER BY created_at ASC",
                    (project_id, version),
                )
            else:
                cur.execute(
                    "SELECT * FROM plan_approval_events WHERE project_id = ? ORDER BY created_at ASC",
                    (project_id,),
                )

            events: list[PlanApprovalEvent] = []
            for row in cur.fetchall():
                meta = _safe_json_loads(row["metadata_json"], {})
                events.append(
                    PlanApprovalEvent(
                        id=row["id"],
                        project_id=row["project_id"],
                        graph_version=row["graph_version"],
                        reviewer_id=row["reviewer_id"],
                        action=ReviewAction(row["action"]),
                        graph_content_hash=row["graph_content_hash"],
                        previous_status=row["previous_status"],
                        resulting_status=row["resulting_status"],
                        reason=row["reason"] or "",
                        created_at=row["created_at"],
                        metadata=meta,
                    )
                )
            return events
        finally:
            conn.close()

    def create_failure_record(self, failure: FailureRecord) -> FailureRecord:
        """Persists a new structured failure record in SQLite."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO failures (
                    id, project_id, graph_version, task_id, run_id, verification_result_id,
                    failure_class, error_type, error_message, suspect_files_json, stack_trace_raw,
                    failed_test_name, command, confidence, diagnostic_summary, remediation_status,
                    attempt_number, classification_reason, created_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    failure.id,
                    failure.project_id,
                    failure.graph_version,
                    failure.task_id,
                    failure.run_id,
                    failure.verification_result_id,
                    failure.failure_class.value,
                    failure.diagnostic.error_type,
                    failure.diagnostic.error_message,
                    json.dumps(list(failure.diagnostic.suspect_files)),
                    failure.diagnostic.stack_trace,
                    failure.diagnostic.failed_test_name,
                    failure.diagnostic.command,
                    failure.diagnostic.confidence.value,
                    f"{failure.diagnostic.error_type}: {failure.diagnostic.error_message}",
                    failure.remediation_status.value,
                    failure.attempt_number,
                    failure.classification_reason,
                    failure.created_at,
                    json.dumps(failure.metadata),
                ),
            )
            conn.commit()
            return failure
        finally:
            conn.close()

    def get_failures_for_task(
        self, project_id: str, task_id: str, graph_version: int | None = None
    ) -> list[FailureRecord]:
        """Retrieves structured failure history for a task in creation order."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            if graph_version is not None:
                cur.execute(
                    "SELECT * FROM failures WHERE project_id = ? AND task_id = ? AND graph_version = ? ORDER BY created_at ASC",
                    (project_id, task_id, graph_version),
                )
            else:
                cur.execute(
                    "SELECT * FROM failures WHERE project_id = ? AND task_id = ? ORDER BY created_at ASC",
                    (project_id, task_id),
                )
            records = []
            for row in cur.fetchall():
                suspect_files = _safe_json_loads(row["suspect_files_json"], [])
                meta = _safe_json_loads(row["metadata_json"], {})
                diag = DiagnosticDetail(
                    error_type=row["error_type"],
                    error_message=row["error_message"],
                    suspect_files=tuple(suspect_files),
                    stack_trace=row["stack_trace_raw"] or "",
                    failed_test_name=row["failed_test_name"],
                    command=row["command"] or "",
                    confidence=DiagnosticConfidence(row["confidence"]),
                    matched_signals=tuple(meta.get("matched_signals", [])),
                )
                records.append(
                    FailureRecord(
                        id=row["id"],
                        project_id=row["project_id"],
                        graph_version=row["graph_version"],
                        task_id=row["task_id"],
                        run_id=row["run_id"],
                        verification_result_id=row["verification_result_id"],
                        failure_class=FailureClass(row["failure_class"]),
                        diagnostic=diag,
                        remediation_status=RemediationStatus(row["remediation_status"]),
                        attempt_number=row["attempt_number"],
                        classification_reason=row["classification_reason"],
                        created_at=row["created_at"],
                        metadata=meta,
                    )
                )
            return records
        finally:
            conn.close()

    def get_failure_records_for_project(
        self, project_id: str, graph_version: int | None = None
    ) -> list[FailureRecord]:
        """Retrieves structured failure history for an entire project in creation order."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            if graph_version is not None:
                cur.execute(
                    "SELECT * FROM failures WHERE project_id = ? AND graph_version = ? ORDER BY created_at ASC",
                    (project_id, graph_version),
                )
            else:
                cur.execute(
                    "SELECT * FROM failures WHERE project_id = ? ORDER BY created_at ASC",
                    (project_id,),
                )
            records = []
            for row in cur.fetchall():
                suspect_files = _safe_json_loads(row["suspect_files_json"], [])
                meta = _safe_json_loads(row["metadata_json"], {})
                diag = DiagnosticDetail(
                    error_type=row["error_type"],
                    error_message=row["error_message"],
                    suspect_files=tuple(suspect_files),
                    stack_trace=row["stack_trace_raw"] or "",
                    failed_test_name=row["failed_test_name"],
                    command=row["command"] or "",
                    confidence=DiagnosticConfidence(row["confidence"]),
                    matched_signals=tuple(meta.get("matched_signals", [])),
                )
                records.append(
                    FailureRecord(
                        id=row["id"],
                        project_id=row["project_id"],
                        graph_version=row["graph_version"],
                        task_id=row["task_id"],
                        run_id=row["run_id"],
                        verification_result_id=row["verification_result_id"],
                        failure_class=FailureClass(row["failure_class"]),
                        diagnostic=diag,
                        remediation_status=RemediationStatus(row["remediation_status"]),
                        attempt_number=row["attempt_number"],
                        classification_reason=row["classification_reason"],
                        created_at=row["created_at"],
                        metadata=meta,
                    )
                )
            return records
        finally:
            conn.close()

    def get_latest_failure_for_task(
        self, project_id: str, task_id: str, graph_version: int | None = None
    ) -> FailureRecord | None:
        """Retrieves the most recent failure record for a task."""
        failures = self.get_failures_for_task(project_id, task_id, graph_version)
        return failures[-1] if failures else None

    def update_failure_remediation_status(self, failure_id: str, status: RemediationStatus) -> None:
        """Updates the remediation status of a specific failure record."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT remediation_status FROM failures WHERE id = ?", (failure_id,))
            row = cur.fetchone()
            if not row:
                raise ValueError(f"Failure record '{failure_id}' not found.")
            curr_status = RemediationStatus(row["remediation_status"])
            if status != curr_status and status not in LEGAL_REMEDIATION_TRANSITIONS.get(curr_status, set()):
                raise ValueError(f"Illegal remediation status transition from {curr_status.value} to {status.value}")
            cur.execute("UPDATE failures SET remediation_status = ? WHERE id = ?", (status.value, failure_id))
            conn.commit()
        finally:
            conn.close()

    def mark_task_failures_repaired(self, project_id: str, task_id: str, graph_version: int) -> int:
        """Transitions all unresolved/pending failures for a task to REPAIRED after successful verification."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE failures 
                SET remediation_status = ? 
                WHERE project_id = ? AND task_id = ? AND graph_version = ? 
                  AND remediation_status IN (?, ?)
                """,
                (
                    RemediationStatus.REPAIRED.value,
                    project_id,
                    task_id,
                    graph_version,
                    RemediationStatus.DETECTED.value,
                    RemediationStatus.PENDING_RETRY.value,
                ),
            )
            count = cur.rowcount
            conn.commit()
            return count
        finally:
            conn.close()

    # -------------------------------------------------------------------------
    # Dynamic Task Discovery Operations
    # -------------------------------------------------------------------------

    def get_discovery_audit_by_fingerprint(
        self, project_id: str, graph_version: int, fingerprint: str
    ) -> DiscoveryAuditRecord | None:
        """Retrieves an existing discovery audit record by proposal fingerprint for idempotency."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM task_discoveries
                WHERE project_id = ? AND graph_version = ? AND fingerprint = ?
                """,
                (project_id, graph_version, fingerprint),
            )
            row = cur.fetchone()
            if not row:
                return None
            return DiscoveryAuditRecord(
                id=row["id"],
                project_id=row["project_id"],
                graph_version=row["graph_version"],
                parent_task_id=row["parent_task_id"],
                relationship=row["relationship"],
                fingerprint=row["fingerprint"],
                discovered_task_ids=tuple(_safe_json_loads(row["discovered_task_ids_json"], [])),
                reason=row["reason"],
                created_at=row["created_at"],
                metadata=_safe_json_loads(row["metadata_json"], {}),
            )
        finally:
            conn.close()

    def get_discovery_audits_for_project(
        self, project_id: str, graph_version: int | None = None
    ) -> list[DiscoveryAuditRecord]:
        """Retrieves all discovery audit records for a project, optionally filtered by graph version."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            if graph_version is not None:
                cur.execute(
                    """
                    SELECT * FROM task_discoveries
                    WHERE project_id = ? AND graph_version = ?
                    ORDER BY created_at ASC
                    """,
                    (project_id, graph_version),
                )
            else:
                cur.execute(
                    """
                    SELECT * FROM task_discoveries
                    WHERE project_id = ?
                    ORDER BY created_at ASC
                    """,
                    (project_id,),
                )
            return [
                DiscoveryAuditRecord(
                    id=row["id"],
                    project_id=row["project_id"],
                    graph_version=row["graph_version"],
                    parent_task_id=row["parent_task_id"],
                    relationship=row["relationship"],
                    fingerprint=row["fingerprint"],
                    discovered_task_ids=tuple(_safe_json_loads(row["discovered_task_ids_json"], [])),
                    reason=row["reason"],
                    created_at=row["created_at"],
                    metadata=_safe_json_loads(row["metadata_json"], {}),
                )
                for row in cur.fetchall()
            ]
        finally:
            conn.close()

    def get_discovered_tasks_for_parent(
        self, project_id: str, graph_version: int, parent_task_id: str
    ) -> list[Task]:

        """Retrieves all child tasks discovered under a specific parent task."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM tasks
                WHERE project_id = ? AND graph_version = ? AND parent_id = ?
                ORDER BY created_at ASC
                """,
                (project_id, graph_version, parent_task_id),
            )
            return [self._row_to_task(row) for row in cur.fetchall()]
        finally:
            conn.close()

    def get_all_discovered_tasks_count(self, project_id: str, graph_version: int) -> int:
        """Returns the total count of discovered tasks (discovery_depth > 0) in this graph version."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT COUNT(*) FROM tasks
                WHERE project_id = ? AND graph_version = ? AND discovery_depth > 0
                """,
                (project_id, graph_version),
            )
            row = cur.fetchone()
            return row[0] if row else 0
        finally:
            conn.close()

    def persist_discovered_tasks(
        self,
        proposal: DiscoveryProposal,
        discovered_tasks: list[Task],
        dependencies: list[TaskDependency],
        audit_record: DiscoveryAuditRecord,
    ) -> list[str]:
        """Atomically persists discovered tasks, dependencies, and audit record within a single SQLite transaction."""
        with self.db.transaction() as conn:
            cur = conn.cursor()

            # 1. Check idempotency inside transaction
            cur.execute(
                """
                SELECT discovered_task_ids_json FROM task_discoveries
                WHERE project_id = ? AND graph_version = ? AND fingerprint = ?
                """,
                (proposal.project_id, proposal.graph_version, proposal.fingerprint),
            )
            existing_audit = cur.fetchone()
            if existing_audit:
                # Idempotent replay: return already persisted task IDs
                return _safe_json_loads(existing_audit["discovered_task_ids_json"], [])

            # 2. Insert discovered tasks
            for task in discovered_tasks:
                cur.execute(
                    """
                    INSERT INTO tasks (
                        id, project_id, graph_version, title, description, status, priority, parent_id,
                        discovery_depth, is_required, discovery_reason,
                        acceptance_criteria_json, verification_commands_json, attempt_count,
                        max_attempts, created_at, updated_at, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        task.id,
                        proposal.project_id,
                        proposal.graph_version,
                        task.title,
                        task.description,
                        task.status.value,
                        task.priority.value,
                        task.parent_id,
                        task.discovery_depth,
                        1 if task.is_required else 0,
                        task.discovery_reason,
                        json.dumps(task.acceptance_criteria),
                        json.dumps(task.verification_commands),
                        task.attempt_count,
                        task.max_attempts,
                        task.created_at,
                        task.updated_at,
                        json.dumps(task.metadata) if task.metadata is not None else None,
                    ),
                )

            # 3. Insert dependency edges
            for dep in dependencies:
                cur.execute(
                    """
                    INSERT INTO task_dependencies (
                        project_id, graph_version, task_id, depends_on_task_id, dependency_type, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        proposal.project_id,
                        proposal.graph_version,
                        dep.task_id,
                        dep.depends_on_task_id,
                        dep.dependency_type.value,
                        dep.created_at,
                    ),
                )

            # 4. Insert discovery audit record
            cur.execute(
                """
                INSERT INTO task_discoveries (
                    id, project_id, graph_version, parent_task_id, relationship, fingerprint,
                    discovered_task_ids_json, reason, created_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_record.id,
                    audit_record.project_id,
                    audit_record.graph_version,
                    audit_record.parent_task_id,
                    audit_record.relationship,
                    audit_record.fingerprint,
                    json.dumps(list(audit_record.discovered_task_ids)),
                    audit_record.reason,
                    audit_record.created_at,
                    json.dumps(audit_record.metadata) if audit_record.metadata else None,
                ),
            )

        return [t.id for t in discovered_tasks]

    def create_documentation_audit(self, audit: DocumentationAuditReport) -> DocumentationAuditReport:
        """Persists a documentation audit report to SQLite."""
        findings_json = json.dumps([f.to_dict() for f in audit.findings])
        metadata_json = json.dumps(audit.metadata) if audit.metadata else None

        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO documentation_audits (
                    id, project_id, graph_version, task_id, is_valid, errors_count,
                    warnings_count, findings_json, tested_commands_count, evidence_hash,
                    created_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit.id,
                    audit.project_id,
                    audit.graph_version,
                    audit.task_id,
                    1 if audit.is_valid else 0,
                    audit.errors_count,
                    audit.warnings_count,
                    findings_json,
                    audit.tested_commands_count,
                    audit.evidence_hash,
                    audit.created_at,
                    metadata_json,
                ),
            )
        return audit

    def _row_to_doc_audit(self, row: tuple) -> DocumentationAuditReport:
        """Converts a documentation_audits SQLite row to DocumentationAuditReport."""
        if isinstance(row, dict):
            id_ = row["id"]
            project_id = row["project_id"]
            graph_version = row["graph_version"]
            task_id = row["task_id"]
            is_valid = row["is_valid"]
            errors_count = row["errors_count"]
            warnings_count = row["warnings_count"]
            findings_json = row["findings_json"]
            tested_commands_count = row["tested_commands_count"]
            evidence_hash = row["evidence_hash"]
            created_at = row["created_at"]
            metadata_json = row["metadata_json"]
        else:
            (
                id_, project_id, graph_version, task_id, is_valid, errors_count,
                warnings_count, findings_json, tested_commands_count, evidence_hash,
                created_at, metadata_json
            ) = row

        raw_findings = _safe_json_loads(findings_json, [])
        findings = tuple(DocValidationFinding.from_dict(f) for f in raw_findings)
        metadata = _safe_json_loads(metadata_json, {})

        return DocumentationAuditReport(
            id=id_,
            project_id=project_id,
            graph_version=graph_version,
            task_id=task_id,
            is_valid=bool(is_valid),
            errors_count=errors_count,
            warnings_count=warnings_count,
            findings=findings,
            tested_commands_count=tested_commands_count,
            evidence_hash=evidence_hash,
            created_at=created_at,
            metadata=metadata,
        )

    def get_documentation_audit(self, audit_id: str) -> DocumentationAuditReport | None:
        """Retrieves a single documentation audit report by ID."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, project_id, graph_version, task_id, is_valid, errors_count,
                       warnings_count, findings_json, tested_commands_count, evidence_hash,
                       created_at, metadata_json
                FROM documentation_audits
                WHERE id = ?
                """,
                (audit_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            return self._row_to_doc_audit(row)
        finally:
            conn.close()

    def get_documentation_audits_for_project(
        self, project_id: str, graph_version: int | None = None
    ) -> list[DocumentationAuditReport]:
        """Retrieves all documentation audit reports for a given project, ordered chronologically."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            if graph_version is not None:
                cur.execute(
                    """
                    SELECT id, project_id, graph_version, task_id, is_valid, errors_count,
                           warnings_count, findings_json, tested_commands_count, evidence_hash,
                           created_at, metadata_json
                    FROM documentation_audits
                    WHERE project_id = ? AND graph_version = ?
                    ORDER BY created_at ASC
                    """,
                    (project_id, graph_version),
                )
            else:
                cur.execute(
                    """
                    SELECT id, project_id, graph_version, task_id, is_valid, errors_count,
                           warnings_count, findings_json, tested_commands_count, evidence_hash,
                           created_at, metadata_json
                    FROM documentation_audits
                    WHERE project_id = ?
                    ORDER BY created_at ASC
                    """,
                    (project_id,),
                )
            rows = cur.fetchall()
            return [self._row_to_doc_audit(r) for r in rows]
        finally:
            conn.close()


    def get_latest_documentation_audit(
        self, project_id: str, graph_version: int | None = None
    ) -> DocumentationAuditReport | None:
        """Retrieves the most recent documentation audit report for a project."""
        audits = self.get_documentation_audits_for_project(project_id, graph_version)
        if not audits:
            return None
        return audits[-1]

    # -------------------------------------------------------------------------
    # Raw Evidence Immutability Enforcement
    # -------------------------------------------------------------------------

    def update_verification_result(self, result_id: str, *args: Any, **kwargs: Any) -> None:
        """Prohibits updating authoritative raw verification evidence."""
        raise ImmutableEvidenceViolationError(
            f"Prohibited mutation: VerificationResult '{result_id}' is immutable raw evidence and cannot be updated."
        )

    def delete_verification_result(self, result_id: str, *args: Any, **kwargs: Any) -> None:
        """Prohibits deleting authoritative raw verification evidence."""
        raise ImmutableEvidenceViolationError(
            f"Prohibited deletion: VerificationResult '{result_id}' is immutable raw evidence and cannot be deleted."
        )

    def update_task_failure(self, failure_id: str, *args: Any, **kwargs: Any) -> None:
        """Prohibits updating authoritative raw failure diagnostics."""
        raise ImmutableEvidenceViolationError(
            f"Prohibited mutation: FailureRecord '{failure_id}' is immutable raw evidence and cannot be updated."
        )

    def delete_task_failure(self, failure_id: str, *args: Any, **kwargs: Any) -> None:
        """Prohibits deleting authoritative raw failure diagnostics."""
        raise ImmutableEvidenceViolationError(
            f"Prohibited deletion: FailureRecord '{failure_id}' is immutable raw evidence and cannot be deleted."
        )

    # -------------------------------------------------------------------------
    # Phase 4: Model Invocations & Economics Ledger Operations
    # -------------------------------------------------------------------------

    def create_model_invocation(self, record: ModelInvocationRecord) -> ModelInvocationRecord:
        """Persists an immutable model invocation record in the economics ledger."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO model_invocations (
                    id, project_id, graph_version, task_id, run_id, provider, model, category,
                    input_tokens, output_tokens, estimated_cost_usd, actual_cost_usd, latency_ms,
                    metric_origin, pricing_schedule_version, routing_policy_version, reservation_id,
                    created_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.project_id,
                    record.graph_version,
                    record.task_id,
                    record.run_id,
                    record.provider,
                    record.model,
                    record.category,
                    record.input_tokens,
                    record.output_tokens,
                    record.estimated_cost_usd,
                    record.actual_cost_usd,
                    record.latency_ms,
                    record.metric_origin.value,
                    record.pricing_schedule_version,
                    record.routing_policy_version,
                    record.reservation_id,
                    record.created_at,
                    json.dumps(record.metadata) if record.metadata else None,
                ),
            )
        return record

    def get_model_invocation(self, invocation_id: str) -> ModelInvocationRecord | None:
        """Retrieves a single model invocation record by ID."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM model_invocations WHERE id = ?", (invocation_id,))
            row = cur.fetchone()
            if not row:
                return None
            return self._row_to_model_invocation(row)
        finally:
            conn.close()

    def get_model_invocations_for_project(
        self, project_id: str, graph_version: int | None = None, run_id: str | None = None
    ) -> list[ModelInvocationRecord]:
        """Retrieves all model invocations for a project, optionally filtered by graph_version or run_id."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            query = "SELECT * FROM model_invocations WHERE project_id = ?"
            params: list[Any] = [project_id]

            if graph_version is not None:
                query += " AND graph_version = ?"
                params.append(graph_version)
            if run_id is not None:
                query += " AND run_id = ?"
                params.append(run_id)

            query += " ORDER BY created_at ASC"
            cur.execute(query, tuple(params))
            rows = cur.fetchall()
            return [self._row_to_model_invocation(r) for r in rows]
        finally:
            conn.close()

    def get_model_invocations_for_task(
        self, project_id: str, graph_version: int, task_id: str
    ) -> list[ModelInvocationRecord]:
        """Retrieves all model invocations for a specific task using composite identity."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM model_invocations
                WHERE project_id = ? AND graph_version = ? AND task_id = ?
                ORDER BY created_at ASC
                """,
                (project_id, graph_version, task_id),
            )
            rows = cur.fetchall()
            return [self._row_to_model_invocation(r) for r in rows]
        finally:
            conn.close()

    def get_model_invocations_for_reservation(self, reservation_id: str) -> list[ModelInvocationRecord]:
        """Retrieves model invocations associated with a specific budget reservation."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM model_invocations WHERE reservation_id = ? ORDER BY created_at ASC",
                (reservation_id,),
            )
            rows = cur.fetchall()
            return [self._row_to_model_invocation(r) for r in rows]
        finally:
            conn.close()

    def create_budget_reservation(self, ticket: ReservationTicket) -> ReservationTicket:
        """Persists a new budget reservation ticket."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO budget_reservations (
                    id, project_id, graph_version, task_id, run_id, provider, model,
                    reserved_cost_usd, pricing_schedule_version, status, invocation_id,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ticket.id,
                    ticket.project_id,
                    ticket.graph_version,
                    ticket.task_id,
                    ticket.run_id,
                    ticket.provider,
                    ticket.model,
                    ticket.reserved_cost_usd,
                    ticket.pricing_schedule_version,
                    ticket.status.value,
                    ticket.invocation_id,
                    ticket.created_at,
                    ticket.updated_at,
                ),
            )
        return ticket

    def get_budget_reservation(self, reservation_id: str) -> ReservationTicket | None:
        """Retrieves a budget reservation by ID."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM budget_reservations WHERE id = ?", (reservation_id,))
            row = cur.fetchone()
            if not row:
                return None
            return self._row_to_budget_reservation(row)
        finally:
            conn.close()

    def update_budget_reservation_status(
        self,
        reservation_id: str,
        status: BudgetReservationStatus,
        invocation_id: str | None = None,
    ) -> None:
        """Updates the status and optional invocation_id of a budget reservation."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            if invocation_id is not None:
                cur.execute(
                    """
                    UPDATE budget_reservations
                    SET status = ?, invocation_id = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (status.value, invocation_id, utc_now_iso(), reservation_id),
                )
            else:
                cur.execute(
                    """
                    UPDATE budget_reservations
                    SET status = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (status.value, utc_now_iso(), reservation_id),
                )

    def get_pending_reservations_for_project(self, project_id: str) -> list[ReservationTicket]:
        """Retrieves all active PENDING reservations for a project."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM budget_reservations
                WHERE project_id = ? AND status = ?
                ORDER BY created_at ASC
                """,
                (project_id, BudgetReservationStatus.PENDING.value),
            )
            rows = cur.fetchall()
            return [self._row_to_budget_reservation(r) for r in rows]
        finally:
            conn.close()

    def get_budget_reservations_for_project(self, project_id: str) -> list[ReservationTicket]:
        """Retrieves all budget reservations for a project across all statuses."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM budget_reservations
                WHERE project_id = ?
                ORDER BY created_at ASC
                """,
                (project_id,),
            )
            rows = cur.fetchall()
            return [self._row_to_budget_reservation(r) for r in rows]
        finally:
            conn.close()

    def get_project_total_spend(self, project_id: str) -> float:
        """Calculates the total committed spend in USD for a project across all invocations."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT SUM(COALESCE(actual_cost_usd, estimated_cost_usd)) AS total_spend
                FROM model_invocations
                WHERE project_id = ?
                """,
                (project_id,),
            )
            row = cur.fetchone()
            if row and row["total_spend"] is not None:
                return float(row["total_spend"])
            return 0.0
        finally:
            conn.close()

    def get_project_total_tokens(self, project_id: str) -> int:
        """Calculates total input and output tokens consumed by a project across invocations and ledger."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT SUM(COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)) AS total_tokens
                FROM model_invocations
                WHERE project_id = ?
                """,
                (project_id,),
            )
            row = cur.fetchone()
            inv_tokens = int(row["total_tokens"] or 0) if row else 0
        finally:
            conn.close()
        budget = self.get_budget_by_project(project_id)
        budget_tokens = int(getattr(budget, "tokens_consumed", 0) or 0) if budget else 0
        return max(inv_tokens, budget_tokens)

    def get_project_pending_reserved_spend(self, project_id: str) -> float:
        """Calculates the total pending or reconciliation-holding reserved spend for a project."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT SUM(reserved_cost_usd) AS reserved_spend
                FROM budget_reservations
                WHERE project_id = ? AND status IN (?, ?)
                """,
                (
                    project_id,
                    BudgetReservationStatus.PENDING.value,
                    BudgetReservationStatus.RECONCILIATION_REQUIRED.value,
                ),
            )
            row = cur.fetchone()
            if row and row["reserved_spend"] is not None:
                return float(row["reserved_spend"])
            return 0.0
        finally:
            conn.close()

    def record_budget_limit_mutation(self, mutation: BudgetLimitMutationRecord) -> BudgetLimitMutationRecord:
        """Records an authorized budget limit mutation in the audit ledger and updates execution_budgets."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO budget_limit_mutations (
                    id, project_id, operator_id, previous_max_spend_usd, new_max_spend_usd,
                    previous_max_tokens, new_max_tokens, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mutation.id,
                    mutation.project_id,
                    mutation.operator_id,
                    mutation.previous_max_spend_usd,
                    mutation.new_max_spend_usd,
                    mutation.previous_max_tokens,
                    mutation.new_max_tokens,
                    mutation.reason,
                    mutation.created_at,
                ),
            )
            cur.execute("SELECT id FROM execution_budgets WHERE project_id = ?", (mutation.project_id,))
            existing = cur.fetchone()
            if existing:
                cur.execute(
                    """
                    UPDATE execution_budgets
                    SET max_model_spend_usd = ?,
                        max_tokens_total = COALESCE(?, max_tokens_total),
                        updated_at = ?
                    WHERE project_id = ?
                    """,
                    (
                        mutation.new_max_spend_usd,
                        mutation.new_max_tokens,
                        mutation.created_at,
                        mutation.project_id,
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO execution_budgets (
                        id, project_id, max_wall_clock_seconds, max_attempts, max_retries,
                        max_parallel_tasks, max_model_spend_usd, max_tokens_total,
                        wall_clock_consumed_seconds, attempts_consumed, retries_consumed,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid.uuid4()),
                        mutation.project_id,
                        3600.0,
                        3,
                        3,
                        1,
                        mutation.new_max_spend_usd,
                        mutation.new_max_tokens or 10000000,
                        0.0,
                        0,
                        0,
                        mutation.created_at,
                        mutation.created_at,
                    ),
                )
        return mutation

    def get_budget_limit_mutations(self, project_id: str) -> list[BudgetLimitMutationRecord]:
        """Retrieves all budget limit mutation audit records for a project."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM budget_limit_mutations
                WHERE project_id = ?
                ORDER BY created_at ASC
                """,
                (project_id,),
            )
            rows = cur.fetchall()
            return [
                BudgetLimitMutationRecord(
                    id=r["id"],
                    project_id=r["project_id"],
                    operator_id=r["operator_id"],
                    previous_max_spend_usd=r["previous_max_spend_usd"],
                    new_max_spend_usd=r["new_max_spend_usd"],
                    previous_max_tokens=r["previous_max_tokens"],
                    new_max_tokens=r["new_max_tokens"],
                    reason=r["reason"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]
        finally:
            conn.close()

    def record_reservation_reconciliation(
        self, rec: ReservationReconciliationRecord
    ) -> ReservationReconciliationRecord:
        """Records a reservation reconciliation audit entry."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO reservation_reconciliations (
                    id, reservation_id, operator_id, previous_status, resulting_status,
                    reason, evidence_reference, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id,
                    rec.reservation_id,
                    rec.operator_id,
                    rec.previous_status.value,
                    rec.resulting_status.value,
                    rec.reason,
                    rec.evidence_reference,
                    rec.created_at,
                ),
            )
        return rec

    def get_reservation_reconciliations(self, reservation_id: str) -> list[ReservationReconciliationRecord]:
        """Retrieves all reconciliation audit records for a specific budget reservation."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM reservation_reconciliations
                WHERE reservation_id = ?
                ORDER BY created_at ASC
                """,
                (reservation_id,),
            )
            rows = cur.fetchall()
            return [
                ReservationReconciliationRecord(
                    id=r["id"],
                    reservation_id=r["reservation_id"],
                    operator_id=r["operator_id"],
                    previous_status=BudgetReservationStatus(r["previous_status"]),
                    resulting_status=BudgetReservationStatus(r["resulting_status"]),
                    reason=r["reason"],
                    evidence_reference=r["evidence_reference"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]
        finally:
            conn.close()

    def _row_to_model_invocation(self, row: sqlite3.Row) -> ModelInvocationRecord:
        meta_dict = _safe_json_loads(row["metadata_json"], None)
        return ModelInvocationRecord(
            id=row["id"],
            project_id=row["project_id"],
            graph_version=row["graph_version"],
            task_id=row["task_id"],
            run_id=row["run_id"],
            provider=row["provider"],
            model=row["model"],
            category=row["category"],
            input_tokens=row["input_tokens"],
            output_tokens=row["output_tokens"],
            estimated_cost_usd=row["estimated_cost_usd"],
            actual_cost_usd=row["actual_cost_usd"],
            latency_ms=row["latency_ms"],
            metric_origin=EconMetricOrigin(row["metric_origin"]),
            pricing_schedule_version=row["pricing_schedule_version"],
            routing_policy_version=row["routing_policy_version"],
            reservation_id=row["reservation_id"],
            created_at=row["created_at"],
            metadata=meta_dict,
        )

    def _row_to_budget_reservation(self, row: sqlite3.Row) -> ReservationTicket:
        return ReservationTicket(
            id=row["id"],
            project_id=row["project_id"],
            graph_version=row["graph_version"],
            task_id=row["task_id"],
            run_id=row["run_id"],
            provider=row["provider"],
            model=row["model"],
            reserved_cost_usd=row["reserved_cost_usd"],
            pricing_schedule_version=row["pricing_schedule_version"],
            status=BudgetReservationStatus(row["status"]),
            invocation_id=row["invocation_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    # -------------------------------------------------------------------------
    # Routing Decisions Operations
    # -------------------------------------------------------------------------

    def create_routing_decision(self, decision: RoutingDecision) -> RoutingDecision:
        """Persists a deterministic model routing decision record."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO routing_decisions (
                    id, project_id, graph_version, task_id, run_id, category, risk_level,
                    selected_provider, selected_model, policy_version, decision_reason,
                    is_override, is_fallback, created_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision.id,
                    decision.project_id,
                    decision.graph_version,
                    decision.task_id,
                    decision.run_id,
                    decision.category,
                    decision.risk_level,
                    decision.selected_provider,
                    decision.selected_model,
                    decision.policy_version,
                    decision.decision_reason,
                    1 if decision.is_override else 0,
                    1 if decision.is_fallback else 0,
                    decision.created_at,
                    json.dumps(decision.metadata) if decision.metadata else None,
                ),
            )
        return decision

    def get_routing_decision(self, decision_id: str) -> RoutingDecision | None:
        """Retrieves a routing decision by ID."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM routing_decisions WHERE id = ?", (decision_id,))
            row = cur.fetchone()
            if not row:
                return None
            return self._row_to_routing_decision(row)
        finally:
            conn.close()

    def get_routing_decisions_for_project(
        self, project_id: str, graph_version: int | None = None, run_id: str | None = None
    ) -> list[RoutingDecision]:
        """Retrieves all routing decisions for a project, optionally filtered by graph_version or run_id."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            query = "SELECT * FROM routing_decisions WHERE project_id = ?"
            params: list[Any] = [project_id]

            if graph_version is not None:
                query += " AND graph_version = ?"
                params.append(graph_version)
            if run_id is not None:
                query += " AND run_id = ?"
                params.append(run_id)

            query += " ORDER BY created_at ASC"
            cur.execute(query, tuple(params))
            rows = cur.fetchall()
            return [self._row_to_routing_decision(r) for r in rows]
        finally:
            conn.close()

    def get_routing_decisions_for_task(
        self, project_id: str, graph_version: int, task_id: str
    ) -> list[RoutingDecision]:
        """Retrieves all routing decisions for a task using composite identity."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM routing_decisions
                WHERE project_id = ? AND graph_version = ? AND task_id = ?
                ORDER BY created_at ASC
                """,
                (project_id, graph_version, task_id),
            )
            rows = cur.fetchall()
            return [self._row_to_routing_decision(r) for r in rows]
        finally:
            conn.close()

    def _row_to_routing_decision(self, row: sqlite3.Row) -> RoutingDecision:
        meta_dict = _safe_json_loads(row["metadata_json"], None)
        return RoutingDecision(
            id=row["id"],
            project_id=row["project_id"],
            graph_version=row["graph_version"],
            task_id=row["task_id"],
            run_id=row["run_id"],
            category=row["category"],
            risk_level=row["risk_level"],
            selected_provider=row["selected_provider"],
            selected_model=row["selected_model"],
            policy_version=row["policy_version"],
            decision_reason=row["decision_reason"],
            is_override=bool(row["is_override"]),
            is_fallback=bool(row["is_fallback"]),
            created_at=row["created_at"],
            metadata=meta_dict,
        )

    # -------------------------------------------------------------------------
    # Worktree Operations
    # -------------------------------------------------------------------------

    def save_worktree(self, metadata: WorktreeMetadata) -> WorktreeMetadata:
        """Saves or updates worktree metadata atomically."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO worktrees (
                    task_id, project_id, worktree_path, branch_name, base_commit_sha,
                    head_commit_sha, lifecycle_state, ownership, is_stale,
                    diff_summary, files_changed_json, retained_reason,
                    created_at, updated_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    worktree_path = excluded.worktree_path,
                    branch_name = excluded.branch_name,
                    base_commit_sha = excluded.base_commit_sha,
                    head_commit_sha = excluded.head_commit_sha,
                    lifecycle_state = excluded.lifecycle_state,
                    ownership = excluded.ownership,
                    is_stale = excluded.is_stale,
                    diff_summary = excluded.diff_summary,
                    files_changed_json = excluded.files_changed_json,
                    retained_reason = excluded.retained_reason,
                    updated_at = excluded.updated_at,
                    metadata_json = excluded.metadata_json
                """,
                (
                    metadata.task_id,
                    metadata.project_id,
                    metadata.worktree_path,
                    metadata.branch_name,
                    metadata.base_commit_sha,
                    metadata.head_commit_sha,
                    metadata.lifecycle_state.value if hasattr(metadata.lifecycle_state, "value") else str(metadata.lifecycle_state),
                    metadata.ownership.value if hasattr(metadata.ownership, "value") else str(metadata.ownership),
                    1 if metadata.is_stale else 0,
                    metadata.diff_summary,
                    json.dumps(metadata.files_changed),
                    metadata.retained_reason,
                    metadata.created_at,
                    metadata.updated_at,
                    json.dumps(metadata.metadata) if metadata.metadata else None,
                ),
            )
        return metadata

    def get_worktree(self, task_id: str) -> WorktreeMetadata | None:
        """Retrieves persistent worktree metadata for a task."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM worktrees WHERE task_id = ?", (task_id,))
            row = cur.fetchone()
            if not row:
                return None
            return self._row_to_worktree(row)
        finally:
            conn.close()

    def list_worktrees(self, project_id: str | None = None) -> list[WorktreeMetadata]:
        """Lists worktree metadata records, optionally filtered by project_id."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            if project_id:
                cur.execute("SELECT * FROM worktrees WHERE project_id = ? ORDER BY created_at ASC", (project_id,))
            else:
                cur.execute("SELECT * FROM worktrees ORDER BY created_at ASC")
            rows = cur.fetchall()
            return [self._row_to_worktree(r) for r in rows]
        finally:
            conn.close()

    def delete_worktree(self, task_id: str) -> bool:
        """Deletes a worktree metadata record."""
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM worktrees WHERE task_id = ?", (task_id,))
            return cur.rowcount > 0

    def _row_to_worktree(self, row: sqlite3.Row) -> WorktreeMetadata:
        meta_dict = _safe_json_loads(row["metadata_json"], {})
        files_changed = _safe_json_loads(row["files_changed_json"], []) if "files_changed_json" in row.keys() and row["files_changed_json"] else []
        return WorktreeMetadata(
            task_id=row["task_id"],
            project_id=row["project_id"],
            worktree_path=row["worktree_path"],
            branch_name=row["branch_name"],
            base_commit_sha=row["base_commit_sha"],
            head_commit_sha=row["head_commit_sha"] or "",
            lifecycle_state=WorktreeLifecycleState(row["lifecycle_state"]),
            ownership=WorkspaceOwnership(row["ownership"]),
            is_stale=bool(row["is_stale"]),
            diff_summary=row["diff_summary"] or "",
            files_changed=files_changed,
            retained_reason=row["retained_reason"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            metadata=meta_dict,
        )

    # -------------------------------------------------------------------------
    # Commercial Multi-Tenancy, GitHub OAuth Users, RBAC, API Tokens & SIEM
    # -------------------------------------------------------------------------

    def ensure_default_organization(
        self,
        org_id: str = "org-default",
        name: str = "Default Workspace",
        slug: str = "default",
        monthly_spend_limit_usd: float = 0.0,
    ) -> dict[str, Any]:
        existing = self.get_organization(org_id)
        if existing:
            return existing
        return self.create_organization(
            org_id=org_id,
            name=name,
            slug=slug,
            monthly_spend_limit_usd=monthly_spend_limit_usd,
        )

    def create_organization(
        self,
        *,
        org_id: str | None = None,
        name: str,
        slug: str,
        monthly_spend_limit_usd: float = 0.0,
    ) -> dict[str, Any]:
        oid = org_id or f"ORG-{uuid.uuid4().hex[:8].upper()}"
        now_iso = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO organizations (id, name, slug, monthly_spend_limit_usd, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (id) DO NOTHING
                """,
                (oid, name, slug, float(monthly_spend_limit_usd), now_iso),
            )
        return self.get_organization(oid) or {
            "id": oid,
            "name": name,
            "slug": slug,
            "monthly_spend_limit_usd": float(monthly_spend_limit_usd),
            "created_at": now_iso,
        }

    def get_organization(self, org_id: str) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM organizations WHERE id = ?", (org_id,))
            row = cur.fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "name": row["name"],
                "slug": row["slug"],
                "monthly_spend_limit_usd": float(self._row_get(row, "monthly_spend_limit_usd", 0.0) or 0.0),
                "created_at": row["created_at"],
            }
        finally:
            conn.close()

    def set_org_monthly_spend_limit(self, org_id: str, monthly_spend_limit_usd: float) -> dict[str, Any]:
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                "UPDATE organizations SET monthly_spend_limit_usd = ? WHERE id = ?",
                (float(monthly_spend_limit_usd), org_id),
            )
            if cur.rowcount == 0:
                raise ValueError(f"Organization '{org_id}' not found.")
        return self.get_organization(org_id)  # type: ignore[return-value]

    def upsert_oauth_user(
        self,
        *,
        github_login: str,
        provider_user_id: str,
        provider: str = "github",
        display_name: str = "",
        avatar_url: str = "",
        email: str = "",
        access_token_encrypted: str = "",
    ) -> dict[str, Any]:
        now_iso = utc_now_iso()
        existing = self.get_user_by_github_login(github_login)
        user_id = existing["id"] if existing else f"USR-{uuid.uuid4().hex[:10].upper()}"
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO users (id, github_login, display_name, avatar_url, email, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (github_login) DO UPDATE SET
                    display_name = EXCLUDED.display_name,
                    avatar_url = EXCLUDED.avatar_url,
                    email = EXCLUDED.email
                """,
                (user_id, github_login, display_name or github_login, avatar_url, email, now_iso),
            )
            cur.execute("SELECT id FROM users WHERE github_login = ?", (github_login,))
            u_row = cur.fetchone()
            resolved_uid = u_row["id"] if u_row else user_id
            cur.execute(
                """
                INSERT INTO oauth_identities (id, user_id, provider, provider_user_id, access_token_encrypted, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (provider, provider_user_id) DO UPDATE SET
                    user_id = EXCLUDED.user_id,
                    access_token_encrypted = EXCLUDED.access_token_encrypted,
                    updated_at = EXCLUDED.updated_at
                """,
                (f"OAU-{uuid.uuid4().hex[:10].upper()}", resolved_uid, provider, provider_user_id, access_token_encrypted, now_iso),
            )
        return self.get_user(resolved_uid) or {"id": resolved_uid, "github_login": github_login}

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE id = ?", (user_id,))
            row = cur.fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "github_login": row["github_login"],
                "display_name": self._row_get(row, "display_name") or row["github_login"],
                "avatar_url": self._row_get(row, "avatar_url") or "",
                "email": self._row_get(row, "email") or "",
                "created_at": row["created_at"],
            }
        finally:
            conn.close()

    def get_user_by_github_login(self, github_login: str) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE github_login = ?", (github_login,))
            row = cur.fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "github_login": row["github_login"],
                "display_name": self._row_get(row, "display_name") or row["github_login"],
                "avatar_url": self._row_get(row, "avatar_url") or "",
                "email": self._row_get(row, "email") or "",
                "created_at": row["created_at"],
            }
        finally:
            conn.close()

    def bind_user_role(self, org_id: str, user_id: str, role: str) -> dict[str, Any]:
        role_upper = role.strip().upper()
        if role_upper not in ("ADMIN", "REVIEWER", "OPERATOR", "VIEWER"):
            raise ValueError(f"Unsupported RBAC role '{role}'.")
        now_iso = utc_now_iso()
        rb_id = f"RB-{uuid.uuid4().hex[:10].upper()}"
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO role_bindings (id, org_id, user_id, role, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (org_id, user_id) DO UPDATE SET role = EXCLUDED.role
                """,
                (rb_id, org_id, user_id, role_upper, now_iso),
            )
        return {"org_id": org_id, "user_id": user_id, "role": role_upper, "created_at": now_iso}

    def get_user_role_in_org(self, user_id: str, org_id: str) -> str | None:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT role FROM role_bindings WHERE org_id = ? AND user_id = ?", (org_id, user_id))
            row = cur.fetchone()
            return str(row["role"]) if row else None
        finally:
            conn.close()

    def list_user_orgs(self, user_id: str) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT o.id, o.name, o.slug, o.monthly_spend_limit_usd, rb.role
                FROM organizations o
                JOIN role_bindings rb ON o.id = rb.org_id
                WHERE rb.user_id = ?
                ORDER BY o.created_at ASC
                """,
                (user_id,),
            )
            return [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "slug": r["slug"],
                    "monthly_spend_limit_usd": float(self._row_get(r, "monthly_spend_limit_usd", 0.0) or 0.0),
                    "role": r["role"],
                }
                for r in cur.fetchall()
            ]
        finally:
            conn.close()

    def create_api_token(
        self,
        *,
        user_id: str,
        org_id: str,
        label: str = "cli-token",
        scopes: list[str] | None = None,
    ) -> tuple[str, dict[str, Any]]:
        raw_token = f"aeo_tok_{secrets.token_urlsafe(24)}"
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        tok_id = f"TOK-{uuid.uuid4().hex[:10].upper()}"
        now_iso = utc_now_iso()
        scope_list = scopes or ["read", "write"]
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO api_tokens (id, user_id, org_id, token_hash, label, scopes_json, revoked_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (tok_id, user_id, org_id, token_hash, label, json.dumps(scope_list), now_iso),
            )
        return raw_token, {
            "id": tok_id,
            "user_id": user_id,
            "org_id": org_id,
            "label": label,
            "scopes": scope_list,
            "created_at": now_iso,
            "revoked_at": None,
        }

    def resolve_api_token(self, raw_token: str) -> dict[str, Any] | None:
        if not raw_token:
            return None
        token_hash = hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM api_tokens WHERE token_hash = ? AND revoked_at IS NULL", (token_hash,))
            row = cur.fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "user_id": row["user_id"],
                "org_id": row["org_id"],
                "label": self._row_get(row, "label") or "",
                "scopes": _safe_json_loads(row["scopes_json"], []),
                "created_at": row["created_at"],
            }
        finally:
            conn.close()

    def list_api_tokens(self, org_id: str, user_id: str | None = None) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            if user_id:
                cur.execute(
                    "SELECT id, user_id, org_id, label, scopes_json, revoked_at, created_at FROM api_tokens WHERE org_id = ? AND user_id = ? ORDER BY created_at DESC",
                    (org_id, user_id),
                )
            else:
                cur.execute(
                    "SELECT id, user_id, org_id, label, scopes_json, revoked_at, created_at FROM api_tokens WHERE org_id = ? ORDER BY created_at DESC",
                    (org_id,),
                )
            return [
                {
                    "id": r["id"],
                    "user_id": r["user_id"],
                    "org_id": r["org_id"],
                    "label": self._row_get(r, "label") or "",
                    "scopes": _safe_json_loads(r["scopes_json"], []),
                    "revoked_at": self._row_get(r, "revoked_at"),
                    "created_at": r["created_at"],
                }
                for r in cur.fetchall()
            ]
        finally:
            conn.close()

    def revoke_api_token(self, token_id: str, org_id: str | None = None, user_id: str | None = None) -> bool:
        now_iso = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.cursor()
            clauses = ["id = ?", "revoked_at IS NULL"]
            params: list[Any] = [now_iso, token_id]
            if org_id:
                clauses.append("org_id = ?")
                params.append(org_id)
            if user_id:
                clauses.append("user_id = ?")
                params.append(user_id)
            cur.execute(
                f"UPDATE api_tokens SET revoked_at = ? WHERE {' AND '.join(clauses)}",
                tuple(params),
            )
            return cur.rowcount > 0

    def record_audit_log(
        self,
        *,
        org_id: str,
        actor_user_id: str | None,
        action: str,
        target_type: str = "",
        target_id: str = "",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        log_id = f"AUD-{uuid.uuid4().hex[:12].upper()}"
        now_iso = utc_now_iso()
        payload_dict = payload or {}
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO audit_logs (id, org_id, actor_user_id, action, target_type, target_id, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (log_id, org_id, actor_user_id, action, target_type, target_id, json.dumps(payload_dict), now_iso),
            )
        return {
            "id": log_id,
            "org_id": org_id,
            "actor_user_id": actor_user_id,
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "payload": payload_dict,
            "created_at": now_iso,
        }

    def list_audit_logs(self, org_id: str, limit: int = 200) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM audit_logs WHERE org_id = ? ORDER BY created_at DESC LIMIT ?",
                (org_id, max(1, int(limit))),
            )
            return [
                {
                    "id": r["id"],
                    "org_id": r["org_id"],
                    "actor_user_id": self._row_get(r, "actor_user_id"),
                    "action": r["action"],
                    "target_type": self._row_get(r, "target_type") or "",
                    "target_id": self._row_get(r, "target_id") or "",
                    "payload": _safe_json_loads(r["payload_json"], {}),
                    "created_at": r["created_at"],
                }
                for r in cur.fetchall()
            ]
        finally:
            conn.close()

    def get_org_monthly_spend(self, org_id: str, month_prefix: str | None = None) -> float:
        prefix = month_prefix or utc_now_iso()[:7]
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT COALESCE(SUM(COALESCE(mi.actual_cost_usd, mi.estimated_cost_usd, 0.0)), 0.0) AS total_usd
                FROM model_invocations mi
                JOIN projects p ON mi.project_id = p.id
                WHERE p.org_id = ? AND mi.created_at LIKE ?
                """,
                (org_id, f"{prefix}%"),
            )
            row = cur.fetchone()
            if not row:
                return 0.0
            val = self._row_get(row, "total_usd", None)
            if val is None:
                val = row[0]
            return float(val or 0.0)
        finally:
            conn.close()

    def list_organizations(self) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, name, slug, monthly_spend_limit_usd, created_at
                FROM organizations
                ORDER BY created_at ASC
                """
            )
            return [
                {
                    "id": self._row_get(r, "id", r[0]),
                    "name": self._row_get(r, "name", r[1]),
                    "slug": self._row_get(r, "slug", r[2]),
                    "monthly_spend_limit_usd": float(self._row_get(r, "monthly_spend_limit_usd", r[3]) or 0.0),
                    "created_at": self._row_get(r, "created_at", r[4]),
                }
                for r in cur.fetchall()
            ]
        finally:
            conn.close()

    def list_org_members(self, org_id: str) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT rb.user_id, u.github_login, u.display_name, u.avatar_url, u.email, rb.role, rb.created_at
                FROM role_bindings rb
                JOIN users u ON u.id = rb.user_id
                WHERE rb.org_id = ?
                ORDER BY rb.created_at ASC
                """,
                (org_id,),
            )
            return [
                {
                    "user_id": self._row_get(r, "user_id", r[0]),
                    "github_login": self._row_get(r, "github_login", r[1]),
                    "display_name": self._row_get(r, "display_name", r[2]) or "",
                    "avatar_url": self._row_get(r, "avatar_url", r[3]) or "",
                    "email": self._row_get(r, "email", r[4]) or "",
                    "role": self._row_get(r, "role", r[5]),
                    "bound_at": self._row_get(r, "created_at", r[6]),
                }
                for r in cur.fetchall()
            ]
        finally:
            conn.close()

    def revoke_session_jti(self, jti: str, expires_at: int) -> None:
        """Persists a revoked session cookie JTI until expiry to defeat stolen-cookie reuse after logout."""
        clean_jti = (jti or "").strip()
        if not clean_jti:
            return
        now_iso = utc_now_iso()
        now_epoch = int(utc_now_dt().timestamp()) if "utc_now_dt" in globals() else 0
        with self.db.transaction() as conn:
            cur = conn.cursor()
            if now_epoch > 0:
                cur.execute("DELETE FROM revoked_sessions WHERE expires_at < ?", (now_epoch,))
            cur.execute(
                """
                INSERT INTO revoked_sessions (jti, expires_at, revoked_at)
                VALUES (?, ?, ?)
                ON CONFLICT (jti) DO NOTHING
                """,
                (clean_jti, int(expires_at), now_iso),
            )

    def is_session_jti_revoked(self, jti: str) -> bool:
        """Returns True when a session JTI has been explicitly revoked."""
        clean_jti = (jti or "").strip()
        if not clean_jti:
            return False
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT 1 FROM revoked_sessions WHERE jti = ?", (clean_jti,))
            return cur.fetchone() is not None
        finally:
            conn.close()

    def record_webhook_delivery(self, delivery_id: str, source: str = "github") -> bool:
        """Atomically records a webhook delivery ID. Returns False if replayed (already seen)."""
        clean_id = (delivery_id or "").strip()
        if not clean_id:
            return False
        now_iso = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO webhook_deliveries (delivery_id, source, received_at)
                VALUES (?, ?, ?)
                ON CONFLICT (delivery_id) DO NOTHING
                """,
                (clean_id, source, now_iso),
            )
            return cur.rowcount > 0







