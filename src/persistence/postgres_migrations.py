"""PostgreSQL schema migrations and DDL definitions for AEO."""

from __future__ import annotations

from typing import Any

POSTGRES_SCHEMA_DDL = """
-- 1. Projects Table
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    root_path TEXT NOT NULL,
    specification TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata_json JSONB
);

-- 2. Tasks Table (compound key matching SQLite v2+ schema)
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    graph_version INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL,
    priority TEXT NOT NULL,
    parent_id TEXT,
    discovery_depth INTEGER DEFAULT 0,
    is_required INTEGER DEFAULT 1,
    discovery_reason TEXT DEFAULT '',
    acceptance_criteria_json JSONB,
    verification_commands_json JSONB,
    attempt_count INTEGER DEFAULT 0,
    max_attempts INTEGER DEFAULT 3,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata_json JSONB,
    category TEXT DEFAULT 'BACKEND',
    risk_level TEXT DEFAULT 'LOW',
    assigned_model TEXT DEFAULT 'gemini-2.5-pro',
    model_provider TEXT DEFAULT 'google',
    assigned_role TEXT DEFAULT 'backend_engineer',
    allowed_roles_json JSONB,
    routing_rationale TEXT,
    complexity_score DOUBLE PRECISION DEFAULT 1.0,
    estimated_tokens INTEGER DEFAULT 2000,
    is_discovered BOOLEAN DEFAULT FALSE,
    PRIMARY KEY (project_id, graph_version, id),
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_tasks_project_status ON tasks(project_id, status);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_project_version ON tasks(project_id, graph_version);
CREATE INDEX IF NOT EXISTS idx_tasks_priority_queue ON tasks(status, priority, created_at);

-- 3. Task Graphs Table
CREATE TABLE IF NOT EXISTS task_graphs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata_json JSONB,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
    UNIQUE(project_id, version)
);
CREATE INDEX IF NOT EXISTS idx_task_graphs_project_ver ON task_graphs(project_id, version);
CREATE INDEX IF NOT EXISTS idx_task_graphs_status ON task_graphs(status);

-- 4. Task Dependencies Table
CREATE TABLE IF NOT EXISTS task_dependencies (
    id SERIAL PRIMARY KEY,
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
CREATE INDEX IF NOT EXISTS idx_task_dep_task ON task_dependencies(project_id, graph_version, task_id);
CREATE INDEX IF NOT EXISTS idx_task_dep_depends_on ON task_dependencies(project_id, graph_version, depends_on_task_id);

-- 5. Runs Table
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
    metadata_json JSONB,
    model_router_policy_version TEXT DEFAULT 'v1',
    execution_role TEXT DEFAULT 'primary_engineer',
    role_authority_signature TEXT,
    budget_limit_usd DOUBLE PRECISION DEFAULT 50.0,
    budget_consumed_usd DOUBLE PRECISION DEFAULT 0.0,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_runs_project_id ON runs(project_id);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);

-- 6. Execution Budgets Table
CREATE TABLE IF NOT EXISTS execution_budgets (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    run_id TEXT,
    task_id TEXT,
    max_wall_clock_seconds DOUBLE PRECISION NOT NULL,
    max_attempts INTEGER NOT NULL,
    max_retries INTEGER NOT NULL,
    max_parallel_tasks INTEGER NOT NULL,
    wall_clock_consumed_seconds DOUBLE PRECISION DEFAULT 0.0,
    attempts_consumed INTEGER DEFAULT 0,
    retries_consumed INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    max_model_spend_usd DOUBLE PRECISION DEFAULT 100.0,
    max_tokens_total INTEGER DEFAULT 10000000,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_budgets_task_id ON execution_budgets(task_id);
CREATE INDEX IF NOT EXISTS idx_budgets_run_id ON execution_budgets(run_id);

-- 7. Budget Metrics Table
CREATE TABLE IF NOT EXISTS budget_metrics (
    id TEXT PRIMARY KEY,
    budget_id TEXT NOT NULL,
    name TEXT NOT NULL,
    value DOUBLE PRECISION NOT NULL,
    unit TEXT NOT NULL,
    origin TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    details_json JSONB,
    FOREIGN KEY (budget_id) REFERENCES execution_budgets(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_metrics_budget_id ON budget_metrics(budget_id);

-- 8. Verification Results Table
CREATE TABLE IF NOT EXISTS verification_results (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    run_id TEXT,
    passed INTEGER NOT NULL,
    status TEXT NOT NULL,
    summary TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json JSONB,
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_verif_task_id ON verification_results(task_id);
CREATE INDEX IF NOT EXISTS idx_verif_run_id ON verification_results(run_id);

-- 9. Verification Command Results Table
CREATE TABLE IF NOT EXISTS verification_command_results (
    id SERIAL PRIMARY KEY,
    verification_result_id TEXT NOT NULL,
    command TEXT NOT NULL,
    exit_code INTEGER NOT NULL,
    stdout TEXT NOT NULL,
    stderr TEXT NOT NULL,
    duration_seconds DOUBLE PRECISION NOT NULL,
    timestamp TEXT NOT NULL,
    FOREIGN KEY (verification_result_id) REFERENCES verification_results(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_cmd_res_verif_id ON verification_command_results(verification_result_id);

-- 10. Checkpoints Table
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
    metadata_json JSONB,
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL,
    FOREIGN KEY (verification_result_id) REFERENCES verification_results(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_checkpoints_task_id ON checkpoints(task_id);
CREATE INDEX IF NOT EXISTS idx_checkpoints_run_id ON checkpoints(run_id);

-- 11. Plan Approval Events Table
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
    metadata_json JSONB,
    FOREIGN KEY (project_id, graph_version) REFERENCES task_graphs(project_id, version) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_approval_proj_ver ON plan_approval_events(project_id, graph_version);
CREATE INDEX IF NOT EXISTS idx_approval_action ON plan_approval_events(action);

-- 12. Failures Table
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
    suspect_files_json JSONB,
    stack_trace_raw TEXT,
    failed_test_name TEXT,
    command TEXT,
    confidence TEXT NOT NULL,
    diagnostic_summary TEXT NOT NULL,
    remediation_status TEXT NOT NULL,
    attempt_number INTEGER NOT NULL,
    classification_reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json JSONB,
    FOREIGN KEY (project_id, graph_version, task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL,
    FOREIGN KEY (verification_result_id) REFERENCES verification_results(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_failures_scoped_task ON failures(project_id, graph_version, task_id);
CREATE INDEX IF NOT EXISTS idx_failures_task_id ON failures(task_id);
CREATE INDEX IF NOT EXISTS idx_failures_class ON failures(failure_class);
CREATE INDEX IF NOT EXISTS idx_failures_remediation ON failures(remediation_status);

-- 13. Task Discoveries Table
CREATE TABLE IF NOT EXISTS task_discoveries (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    graph_version INTEGER NOT NULL DEFAULT 1,
    parent_task_id TEXT NOT NULL,
    relationship TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    discovered_task_ids_json JSONB NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json JSONB,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, graph_version, parent_task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_task_discoveries_parent ON task_discoveries(project_id, graph_version, parent_task_id);
CREATE INDEX IF NOT EXISTS idx_task_discoveries_fingerprint ON task_discoveries(project_id, graph_version, fingerprint);

-- 14. Documentation Audits Table
CREATE TABLE IF NOT EXISTS documentation_audits (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    graph_version INTEGER NOT NULL DEFAULT 1,
    task_id TEXT,
    is_valid INTEGER NOT NULL,
    errors_count INTEGER NOT NULL,
    warnings_count INTEGER NOT NULL,
    findings_json JSONB NOT NULL,
    tested_commands_count INTEGER NOT NULL,
    evidence_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json JSONB,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, graph_version, task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_doc_audits_project ON documentation_audits(project_id, graph_version);

-- 15. Model Invocations Table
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
    estimated_cost_usd DOUBLE PRECISION NOT NULL,
    actual_cost_usd DOUBLE PRECISION,
    latency_ms DOUBLE PRECISION NOT NULL,
    metric_origin TEXT NOT NULL,
    pricing_schedule_version TEXT NOT NULL,
    routing_policy_version TEXT NOT NULL,
    reservation_id TEXT,
    created_at TEXT NOT NULL,
    metadata_json JSONB,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, graph_version, task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_model_invocations_project ON model_invocations(project_id, graph_version);
CREATE INDEX IF NOT EXISTS idx_model_invocations_task ON model_invocations(project_id, graph_version, task_id);
CREATE INDEX IF NOT EXISTS idx_model_invocations_run ON model_invocations(run_id);

-- 16. Routing Decisions Table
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
    metadata_json JSONB,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, graph_version, task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_routing_decisions_task ON routing_decisions(project_id, graph_version, task_id);
CREATE INDEX IF NOT EXISTS idx_routing_decisions_run ON routing_decisions(run_id);

-- 17. Budget Reservations Table
CREATE TABLE IF NOT EXISTS budget_reservations (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    graph_version INTEGER NOT NULL,
    task_id TEXT,
    run_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    reserved_cost_usd DOUBLE PRECISION NOT NULL,
    pricing_schedule_version TEXT NOT NULL,
    status TEXT NOT NULL,
    invocation_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, graph_version, task_id) REFERENCES tasks(project_id, graph_version, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_budget_reservations_project ON budget_reservations(project_id, graph_version);
CREATE INDEX IF NOT EXISTS idx_budget_reservations_status ON budget_reservations(status);

-- 18. Budget Limit Mutations Table
CREATE TABLE IF NOT EXISTS budget_limit_mutations (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    operator_id TEXT NOT NULL,
    previous_max_spend_usd DOUBLE PRECISION,
    new_max_spend_usd DOUBLE PRECISION NOT NULL,
    previous_max_tokens INTEGER,
    new_max_tokens INTEGER,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_budget_mutations_project ON budget_limit_mutations(project_id, created_at);

-- 19. Reservation Reconciliations Table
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
CREATE INDEX IF NOT EXISTS idx_res_reconciliations ON reservation_reconciliations(reservation_id);

-- 20. Worktrees Table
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
    files_changed_json JSONB,
    retained_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata_json JSONB,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_worktrees_project ON worktrees(project_id);
CREATE INDEX IF NOT EXISTS idx_worktrees_lifecycle ON worktrees(lifecycle_state);

-- 21. Schema Versions Table
CREATE TABLE IF NOT EXISTS schema_versions (
    version INTEGER PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

-- 22. Multi-Tenancy Project Org Binding
ALTER TABLE projects ADD COLUMN IF NOT EXISTS org_id TEXT;
CREATE INDEX IF NOT EXISTS idx_projects_org ON projects(org_id);

-- 23. Organizations Table
CREATE TABLE IF NOT EXISTS organizations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    monthly_spend_limit_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL
);

-- 24. Users Table (GitHub OAuth SSO)
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    github_login TEXT UNIQUE NOT NULL,
    display_name TEXT,
    avatar_url TEXT,
    email TEXT,
    created_at TEXT NOT NULL
);

-- 25. OAuth Identities Table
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

-- 26. API Tokens Table
CREATE TABLE IF NOT EXISTS api_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    org_id TEXT NOT NULL,
    token_hash TEXT UNIQUE NOT NULL,
    label TEXT,
    scopes_json JSONB NOT NULL,
    revoked_at TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (org_id) REFERENCES organizations(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_api_tokens_hash ON api_tokens(token_hash);

-- 27. Role Bindings Table (PostgreSQL RBAC)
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
CREATE INDEX IF NOT EXISTS idx_role_bindings_org_user ON role_bindings(org_id, user_id);

-- 28. SIEM Audit Logs Table
CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    actor_user_id TEXT,
    action TEXT NOT NULL,
    target_type TEXT,
    target_id TEXT,
    payload_json JSONB,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_logs_org_created ON audit_logs(org_id, created_at);

-- 29. Revoked Session JTIs Table
CREATE TABLE IF NOT EXISTS revoked_sessions (
    jti TEXT PRIMARY KEY,
    expires_at BIGINT NOT NULL,
    revoked_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_revoked_sessions_exp ON revoked_sessions(expires_at);

-- 30. Webhook Delivery Replay Deduplication Table
CREATE TABLE IF NOT EXISTS webhook_deliveries (
    delivery_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    received_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_src ON webhook_deliveries(source, received_at);
"""


def apply_postgres_migrations(conn: Any) -> None:
    """Applies PostgreSQL migrations inside a transaction."""
    import datetime
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with conn.cursor() as cur:
        cur.execute(POSTGRES_SCHEMA_DDL)
        cur.execute(
            """
            INSERT INTO schema_versions (version, description, applied_at)
            VALUES (1, 'Initial enterprise PostgreSQL schema', %s)
            ON CONFLICT (version) DO NOTHING;
            """,
            (now_iso,),
        )
        cur.execute(
            """
            INSERT INTO schema_versions (version, description, applied_at)
            VALUES (9, 'Commercial multi-tenancy, GitHub OAuth RBAC, API tokens, and SIEM audit logs', %s)
            ON CONFLICT (version) DO NOTHING;
            """,
            (now_iso,),
        )
        cur.execute(
            """
            INSERT INTO schema_versions (version, description, applied_at)
            VALUES (10, 'Session JTI revocation and webhook delivery replay deduplication', %s)
            ON CONFLICT (version) DO NOTHING;
            """,
            (now_iso,),
        )
    conn.commit()
