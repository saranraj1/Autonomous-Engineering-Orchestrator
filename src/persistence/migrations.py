"""Schema migrations definition and runner."""

import sqlite3
import threading
from typing import Callable

# Versioned list of migration functions
MIGRATIONS: list[tuple[int, str, Callable[[sqlite3.Connection], None]]] = []
_MIGRATION_LOCK = threading.RLock()


def migration(version: int, description: str):
    """Decorator to register a schema migration."""
    def decorator(func: Callable[[sqlite3.Connection], None]):
        MIGRATIONS.append((version, description, func))
        return func
    return decorator


@migration(1, "Initial schema with projects, tasks, runs, budgets, verifications, checkpoints")
def migration_v1(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()

    # 1. Projects Table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            root_path TEXT NOT NULL,
            specification TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            metadata_json TEXT
        );
    """)

    # 2. Tasks Table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            status TEXT NOT NULL,
            priority TEXT NOT NULL,
            parent_id TEXT,
            acceptance_criteria_json TEXT,
            verification_commands_json TEXT,
            attempt_count INTEGER DEFAULT 0,
            max_attempts INTEGER DEFAULT 3,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            FOREIGN KEY (parent_id) REFERENCES tasks(id) ON DELETE SET NULL
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_project_status ON tasks(project_id, status);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);")

    # 3. Runs Table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            status TEXT NOT NULL,
            target_task_id TEXT,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            exit_reason TEXT,
            worktree_path TEXT,
            baseline_commit_sha TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            FOREIGN KEY (target_task_id) REFERENCES tasks(id) ON DELETE SET NULL
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_runs_project_id ON runs(project_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);")

    # 4. Execution Budgets Table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS execution_budgets (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            run_id TEXT,
            task_id TEXT,
            max_wall_clock_seconds REAL NOT NULL,
            max_attempts INTEGER NOT NULL,
            max_retries INTEGER NOT NULL,
            max_parallel_tasks INTEGER NOT NULL,
            wall_clock_consumed_seconds REAL DEFAULT 0.0,
            attempts_consumed INTEGER DEFAULT 0,
            retries_consumed INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL,
            FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE SET NULL
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_budgets_task_id ON execution_budgets(task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_budgets_run_id ON execution_budgets(run_id);")

    # 5. Budget Metrics Table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS budget_metrics (
            id TEXT PRIMARY KEY,
            budget_id TEXT NOT NULL,
            name TEXT NOT NULL,
            value REAL NOT NULL,
            unit TEXT NOT NULL,
            origin TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            details_json TEXT,
            FOREIGN KEY (budget_id) REFERENCES execution_budgets(id) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_metrics_budget_id ON budget_metrics(budget_id);")

    # 6. Verification Results Table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS verification_results (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            run_id TEXT,
            passed INTEGER NOT NULL,
            status TEXT NOT NULL,
            summary TEXT NOT NULL,
            created_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
            FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_verif_task_id ON verification_results(task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_verif_run_id ON verification_results(run_id);")

    # 7. Verification Command Results Table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS verification_command_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            verification_result_id TEXT NOT NULL,
            command TEXT NOT NULL,
            exit_code INTEGER NOT NULL,
            stdout TEXT NOT NULL,
            stderr TEXT NOT NULL,
            duration_seconds REAL NOT NULL,
            timestamp TEXT NOT NULL,
            FOREIGN KEY (verification_result_id) REFERENCES verification_results(id) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cmd_res_verif_id ON verification_command_results(verification_result_id);")

    # 8. Checkpoints Table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS checkpoints (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            run_id TEXT,
            git_commit_sha TEXT NOT NULL,
            git_status TEXT NOT NULL,
            worktree_path TEXT NOT NULL,
            verification_result_id TEXT,
            runtime_version TEXT NOT NULL,
            orchestrator_version TEXT NOT NULL,
            task_state TEXT NOT NULL,
            resume_notes TEXT NOT NULL,
            created_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
            FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL,
            FOREIGN KEY (verification_result_id) REFERENCES verification_results(id) ON DELETE SET NULL
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_checkpoints_task_id ON checkpoints(task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_checkpoints_run_id ON checkpoints(run_id);")


@migration(2, "Task graph versions, task graph dependencies, and versioned task identity")
def migration_v2(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()

    # 1. Recreate checkpoints table first (child table)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS checkpoints_v2 (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            run_id TEXT,
            git_commit_sha TEXT NOT NULL,
            git_status TEXT NOT NULL,
            worktree_path TEXT NOT NULL,
            verification_result_id TEXT,
            runtime_version TEXT NOT NULL,
            orchestrator_version TEXT NOT NULL,
            task_state TEXT NOT NULL,
            resume_notes TEXT NOT NULL,
            created_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL,
            FOREIGN KEY (verification_result_id) REFERENCES verification_results(id) ON DELETE SET NULL
        );
    """)
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='checkpoints';")
    if cur.fetchone():
        cur.execute("INSERT OR IGNORE INTO checkpoints_v2 SELECT * FROM checkpoints;")
        cur.execute("DROP TABLE checkpoints;")
        cur.execute("ALTER TABLE checkpoints_v2 RENAME TO checkpoints;")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_checkpoints_task_id ON checkpoints(task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_checkpoints_run_id ON checkpoints(run_id);")

    # 2. Recreate verification_results table (child table)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS verification_results_v2 (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            run_id TEXT,
            passed INTEGER NOT NULL,
            status TEXT NOT NULL,
            summary TEXT NOT NULL,
            created_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL
        );
    """)
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='verification_results';")
    if cur.fetchone():
        cur.execute("INSERT OR IGNORE INTO verification_results_v2 SELECT * FROM verification_results;")
        cur.execute("DROP TABLE verification_results;")
        cur.execute("ALTER TABLE verification_results_v2 RENAME TO verification_results;")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_verif_task_id ON verification_results(task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_verif_run_id ON verification_results(run_id);")

    # 3. Recreate execution_budgets table (child table)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS execution_budgets_v2 (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            run_id TEXT,
            task_id TEXT,
            max_wall_clock_seconds REAL NOT NULL,
            max_attempts INTEGER NOT NULL,
            max_retries INTEGER NOT NULL,
            max_parallel_tasks INTEGER NOT NULL,
            wall_clock_consumed_seconds REAL DEFAULT 0.0,
            attempts_consumed INTEGER DEFAULT 0,
            retries_consumed INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL
        );
    """)
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='execution_budgets';")
    if cur.fetchone():
        cur.execute("INSERT OR IGNORE INTO execution_budgets_v2 SELECT * FROM execution_budgets;")
        cur.execute("DROP TABLE execution_budgets;")
        cur.execute("ALTER TABLE execution_budgets_v2 RENAME TO execution_budgets;")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_budgets_task_id ON execution_budgets(task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_budgets_run_id ON execution_budgets(run_id);")

    # 4. Recreate runs table to cleanly reference project without FK mismatch on tasks
    cur.execute("""
        CREATE TABLE IF NOT EXISTS runs_v2 (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            status TEXT NOT NULL,
            target_task_id TEXT,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            exit_reason TEXT,
            worktree_path TEXT,
            baseline_commit_sha TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
        );
    """)
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='runs';")
    if cur.fetchone():
        cur.execute("INSERT OR IGNORE INTO runs_v2 SELECT * FROM runs;")
        cur.execute("DROP TABLE runs;")
        cur.execute("ALTER TABLE runs_v2 RENAME TO runs;")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_runs_project_id ON runs(project_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);")

    # 5. Recreate tasks table with compound PRIMARY KEY (project_id, graph_version, id)
    cur.execute("PRAGMA table_info(tasks);")
    existing_cols = {row[1] for row in cur.fetchall()}

    cur.execute("""
        CREATE TABLE IF NOT EXISTS tasks_v2 (
            id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            graph_version INTEGER NOT NULL DEFAULT 1,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            status TEXT NOT NULL,
            priority TEXT NOT NULL,
            parent_id TEXT,
            acceptance_criteria_json TEXT,
            verification_commands_json TEXT,
            attempt_count INTEGER DEFAULT 0,
            max_attempts INTEGER DEFAULT 3,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            metadata_json TEXT,
            PRIMARY KEY (project_id, graph_version, id),
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
        );
    """)

    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='tasks';")
    if cur.fetchone():
        if "graph_version" in existing_cols:
            cur.execute("""
                INSERT OR IGNORE INTO tasks_v2 (
                    id, project_id, graph_version, title, description, status, priority, parent_id,
                    acceptance_criteria_json, verification_commands_json, attempt_count,
                    max_attempts, created_at, updated_at, metadata_json
                ) SELECT id, project_id, graph_version, title, description, status, priority, parent_id,
                         acceptance_criteria_json, verification_commands_json, attempt_count,
                         max_attempts, created_at, updated_at, metadata_json FROM tasks;
            """)
        else:
            cur.execute("""
                INSERT OR IGNORE INTO tasks_v2 (
                    id, project_id, graph_version, title, description, status, priority, parent_id,
                    acceptance_criteria_json, verification_commands_json, attempt_count,
                    max_attempts, created_at, updated_at, metadata_json
                ) SELECT id, project_id, 1, title, description, status, priority, parent_id,
                         acceptance_criteria_json, verification_commands_json, attempt_count,
                         max_attempts, created_at, updated_at, metadata_json FROM tasks;
            """)
        cur.execute("DROP TABLE tasks;")
        cur.execute("ALTER TABLE tasks_v2 RENAME TO tasks;")

    cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_project_status ON tasks(project_id, status);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_project_version ON tasks(project_id, graph_version);")

    # 6. Task Graphs Table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS task_graphs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'DRAFT',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            UNIQUE(project_id, version)
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_task_graphs_project_ver ON task_graphs(project_id, version);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_task_graphs_status ON task_graphs(status);")

    # 7. Task Dependencies Table (strict relational constraints with compound foreign keys)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS task_dependencies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT NOT NULL,
            graph_version INTEGER NOT NULL DEFAULT 1,
            task_id TEXT NOT NULL,
            depends_on_task_id TEXT NOT NULL,
            dependency_type TEXT NOT NULL DEFAULT 'BLOCKING',
            created_at TEXT NOT NULL,
            CHECK (task_id <> depends_on_task_id),
            CHECK (dependency_type = 'BLOCKING'),
            FOREIGN KEY (project_id, graph_version) REFERENCES task_graphs(project_id, version) ON DELETE CASCADE,
            FOREIGN KEY (project_id, graph_version, task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE,
            FOREIGN KEY (project_id, graph_version, depends_on_task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE,
            UNIQUE(project_id, graph_version, task_id, depends_on_task_id)
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_task_dep_task ON task_dependencies(project_id, graph_version, task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_task_dep_depends_on ON task_dependencies(project_id, graph_version, depends_on_task_id);")


@migration(3, "Plan approval events audit trail for human-in-the-loop review")
def migration_v3(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS plan_approval_events (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            graph_version INTEGER NOT NULL,
            reviewer_id TEXT NOT NULL,
            action TEXT NOT NULL,
            graph_content_hash TEXT NOT NULL,
            previous_status TEXT NOT NULL,
            resulting_status TEXT NOT NULL,
            reason TEXT,
            created_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (project_id, graph_version) REFERENCES task_graphs(project_id, version) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_approval_proj_ver ON plan_approval_events(project_id, graph_version);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_approval_action ON plan_approval_events(action);")


@migration(4, "Failures and structured diagnostic intelligence ledger")
def migration_v4(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS failures (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            graph_version INTEGER NOT NULL DEFAULT 1,
            task_id TEXT NOT NULL,
            run_id TEXT,
            verification_result_id TEXT,
            failure_class TEXT NOT NULL,
            error_type TEXT NOT NULL,
            error_message TEXT NOT NULL,
            suspect_files_json TEXT,
            stack_trace_raw TEXT,
            failed_test_name TEXT,
            command TEXT,
            confidence TEXT NOT NULL,
            diagnostic_summary TEXT NOT NULL,
            remediation_status TEXT NOT NULL,
            attempt_number INTEGER NOT NULL,
            classification_reason TEXT NOT NULL,
            created_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (project_id, graph_version, task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL,
            FOREIGN KEY (verification_result_id) REFERENCES verification_results(id) ON DELETE SET NULL
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_failures_scoped_task ON failures(project_id, graph_version, task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_failures_task_id ON failures(task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_failures_class ON failures(failure_class);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_failures_remediation ON failures(remediation_status);")


@migration(5, "Dynamic task discovery metadata and task_discoveries audit ledger")
def migration_v5(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()

    # 1. Add discovery metadata columns to tasks table if not already present
    cur.execute("PRAGMA table_info(tasks);")
    existing_cols = {row[1] for row in cur.fetchall()}

    if "discovery_depth" not in existing_cols:
        cur.execute("ALTER TABLE tasks ADD COLUMN discovery_depth INTEGER DEFAULT 0;")
    if "is_required" not in existing_cols:
        cur.execute("ALTER TABLE tasks ADD COLUMN is_required INTEGER DEFAULT 1;")
    if "discovery_reason" not in existing_cols:
        cur.execute("ALTER TABLE tasks ADD COLUMN discovery_reason TEXT DEFAULT '';")

    # 2. Create task_discoveries audit and idempotency table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS task_discoveries (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            graph_version INTEGER NOT NULL DEFAULT 1,
            parent_task_id TEXT NOT NULL,
            relationship TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            discovered_task_ids_json TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            FOREIGN KEY (project_id, graph_version, parent_task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_task_discoveries_parent ON task_discoveries(project_id, graph_version, parent_task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_task_discoveries_fingerprint ON task_discoveries(project_id, graph_version, fingerprint);")


@migration(6, "Documentation audits and ground-truth verification ledger")
def migration_v6(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS documentation_audits (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            graph_version INTEGER NOT NULL DEFAULT 1,
            task_id TEXT,
            is_valid INTEGER NOT NULL,
            errors_count INTEGER NOT NULL,
            warnings_count INTEGER NOT NULL,
            findings_json TEXT NOT NULL,
            tested_commands_count INTEGER NOT NULL,
            evidence_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            FOREIGN KEY (project_id, graph_version, task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE SET NULL
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_doc_audits_project ON documentation_audits(project_id, graph_version);")

@migration(7, "Model invocations, budget reservations, routing decisions, and economics ledgers")
def migration_v7(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()

    # 1. Ensure execution_budgets has max_model_spend_usd and max_tokens_total
    cur.execute("PRAGMA table_info(execution_budgets);")
    existing_cols = {row[1] for row in cur.fetchall()}
    if "max_model_spend_usd" not in existing_cols:
        cur.execute("ALTER TABLE execution_budgets ADD COLUMN max_model_spend_usd REAL DEFAULT 100.0;")
    if "max_tokens_total" not in existing_cols:
        cur.execute("ALTER TABLE execution_budgets ADD COLUMN max_tokens_total INTEGER DEFAULT 10000000;")

    # 2. model_invocations ledger table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS model_invocations (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            graph_version INTEGER NOT NULL,
            task_id TEXT,
            run_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            category TEXT NOT NULL,
            input_tokens INTEGER NOT NULL,
            output_tokens INTEGER NOT NULL,
            estimated_cost_usd REAL NOT NULL,
            actual_cost_usd REAL,
            latency_ms REAL NOT NULL,
            metric_origin TEXT NOT NULL,
            pricing_schedule_version TEXT NOT NULL,
            routing_policy_version TEXT NOT NULL,
            reservation_id TEXT,
            created_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            FOREIGN KEY (project_id, graph_version, task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_model_invocations_project ON model_invocations(project_id, graph_version);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_model_invocations_task ON model_invocations(project_id, graph_version, task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_model_invocations_run ON model_invocations(run_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_model_invocations_created ON model_invocations(created_at);")

    # 3. routing_decisions audit table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS routing_decisions (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            graph_version INTEGER NOT NULL,
            task_id TEXT,
            run_id TEXT NOT NULL,
            category TEXT NOT NULL,
            risk_level TEXT NOT NULL,
            selected_provider TEXT NOT NULL,
            selected_model TEXT NOT NULL,
            policy_version TEXT NOT NULL,
            decision_reason TEXT NOT NULL,
            is_override INTEGER NOT NULL DEFAULT 0,
            is_fallback INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            FOREIGN KEY (project_id, graph_version, task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_routing_decisions_task ON routing_decisions(project_id, graph_version, task_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_routing_decisions_run ON routing_decisions(run_id);")

    # 4. budget_reservations table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS budget_reservations (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            graph_version INTEGER NOT NULL,
            task_id TEXT,
            run_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            reserved_cost_usd REAL NOT NULL,
            pricing_schedule_version TEXT NOT NULL,
            status TEXT NOT NULL,
            invocation_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            FOREIGN KEY (project_id, graph_version, task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_budget_reservations_project ON budget_reservations(project_id, graph_version);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_budget_reservations_status ON budget_reservations(status);")

    # 5. budget_limit_mutations audit table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS budget_limit_mutations (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            operator_id TEXT NOT NULL,
            previous_max_spend_usd REAL,
            new_max_spend_usd REAL NOT NULL,
            previous_max_tokens INTEGER,
            new_max_tokens INTEGER,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_budget_mutations_project ON budget_limit_mutations(project_id, created_at);")

    # 6. reservation_reconciliations audit table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS reservation_reconciliations (
            id TEXT PRIMARY KEY,
            reservation_id TEXT NOT NULL,
            operator_id TEXT NOT NULL,
            previous_status TEXT NOT NULL,
            resulting_status TEXT NOT NULL,
            reason TEXT NOT NULL,
            evidence_reference TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (reservation_id) REFERENCES budget_reservations(id) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_res_reconciliations ON reservation_reconciliations(reservation_id);")


@migration(8, "Worktree tracking ledger for isolated workspace management")
def migration_v8(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS worktrees (
            task_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            worktree_path TEXT NOT NULL,
            branch_name TEXT NOT NULL,
            base_commit_sha TEXT NOT NULL,
            head_commit_sha TEXT,
            lifecycle_state TEXT NOT NULL,
            ownership TEXT NOT NULL,
            is_stale INTEGER NOT NULL DEFAULT 0,
            diff_summary TEXT,
            files_changed_json TEXT,
            retained_reason TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            metadata_json TEXT,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_worktrees_project ON worktrees(project_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_worktrees_lifecycle ON worktrees(lifecycle_state);")


@migration(9, "Commercial multi-tenancy, GitHub OAuth users, RBAC bindings, API tokens, and SIEM audit logs")
def migration_v9(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()

    cur.execute("PRAGMA table_info(projects);")
    project_cols = {row[1] for row in cur.fetchall()}
    if "org_id" not in project_cols:
        try:
            cur.execute("ALTER TABLE projects ADD COLUMN org_id TEXT;")
        except sqlite3.OperationalError as exc:
            if "duplicate column" not in str(exc).lower():
                raise
    cur.execute("CREATE INDEX IF NOT EXISTS idx_projects_org ON projects(org_id);")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS organizations (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            slug TEXT UNIQUE NOT NULL,
            monthly_spend_limit_usd REAL NOT NULL DEFAULT 0.0,
            created_at TEXT NOT NULL
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            github_login TEXT UNIQUE NOT NULL,
            display_name TEXT,
            avatar_url TEXT,
            email TEXT,
            created_at TEXT NOT NULL
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS oauth_identities (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            provider_user_id TEXT NOT NULL,
            access_token_encrypted TEXT,
            updated_at TEXT NOT NULL,
            UNIQUE(provider, provider_user_id),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS api_tokens (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            token_hash TEXT UNIQUE NOT NULL,
            label TEXT,
            scopes_json TEXT NOT NULL,
            revoked_at TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (org_id) REFERENCES organizations(id) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_api_tokens_hash ON api_tokens(token_hash);")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS role_bindings (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(org_id, user_id),
            FOREIGN KEY (org_id) REFERENCES organizations(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_role_bindings_org_user ON role_bindings(org_id, user_id);")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            actor_user_id TEXT,
            action TEXT NOT NULL,
            target_type TEXT,
            target_id TEXT,
            payload_json TEXT,
            created_at TEXT NOT NULL
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_logs_org_created ON audit_logs(org_id, created_at);")


@migration(10, "Session JTI revocation and webhook delivery replay deduplication")
def migration_v10(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS revoked_sessions (
            jti TEXT PRIMARY KEY,
            expires_at INTEGER NOT NULL,
            revoked_at TEXT NOT NULL
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_revoked_sessions_exp ON revoked_sessions(expires_at);")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS webhook_deliveries (
            delivery_id TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            received_at TEXT NOT NULL
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_src ON webhook_deliveries(source, received_at);")


def apply_migrations(conn: sqlite3.Connection) -> None:
    """Applies all pending migrations within an explicit thread-safe lock."""
    with _MIGRATION_LOCK:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS schema_versions (
                version INTEGER PRIMARY KEY,
                description TEXT NOT NULL,
                applied_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)

        cur.execute("SELECT version FROM schema_versions")
        applied_versions = {row[0] for row in cur.fetchall()}

        # Sort migrations by version ascending
        sorted_migrations = sorted(MIGRATIONS, key=lambda m: m[0])
        for version, description, func in sorted_migrations:
            if version not in applied_versions:
                func(conn)
                cur.execute(
                    "INSERT OR IGNORE INTO schema_versions (version, description) VALUES (?, ?)",
                    (version, description),
                )
