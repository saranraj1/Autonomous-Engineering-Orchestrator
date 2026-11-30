export type WorkbenchRoute =
  | 'overview'
  | 'plan'
  | 'execution'
  | 'diffs'
  | 'diagnostics'
  | 'models'
  | 'cluster'
  | 'team'
  | 'docs'
  | 'report'
  | 'settings';

export interface ProjectSummary {
  project_id: string;
  name: string;
  root_path: string;
  specification: string;
  status: string;
  active_graph_version: number | null;
  graph_status: string | null;
  tasks_total: number;
  tasks_completed: number;
  tasks_failed: number;
  tasks_paused: number;
  tasks_pending: number;
  created_at: string;
  updated_at: string;
  metadata: Record<string, unknown>;
}

export interface PreflightCheck {
  id: string;
  label: string;
  detail?: string;
  status: string;
  ok: boolean;
}

export interface EndpointSummary {
  name: string;
  provider: string;
  model_id: string;
  base_url: string | null;
  key_count: number;
  masked_keys: string[];
  temperature: number;
  max_tokens: number;
  timeout_seconds: number;
}

export interface HealthResponse {
  ok: boolean;
  db_type: string;
  db_target: string;
  db_size_bytes: number;
  projects_count: number;
  runtime_mode: string;
  default_integration_policy: string;
  preflight_checks: PreflightCheck[];
  endpoints: EndpointSummary[];
  docker_sandbox?: {
    available: boolean;
    docker_binary?: string | null;
    detail?: string;
    default_image?: string;
  };
  distributed_gate?: {
    enabled: boolean;
    reason?: string;
    backend_type?: string;
    free_ram_mb?: number;
    cpu_count?: number;
    details?: Record<string, unknown>;
  } | null;
  distributed_enabled?: boolean;
  team_auth_enabled?: boolean;
  isolation_matrix?: Record<string, IsolationTierStatus>;
}

export interface RepoInspectResult {
  project_id: string;
  root_path: string;
  exists: boolean;
  is_git_repository?: boolean;
  current_branch?: string | null;
  total_files?: number;
  files: string[];
  test_files: string[];
  test_framework: string | null;
  observed_facts: Record<string, unknown>;
  inferred_assumptions: Record<string, unknown>;
  summary?: string;
}

export interface TaskNodeData {
  id: string;
  project_id: string;
  graph_version: number;
  title: string;
  description: string;
  status: string;
  priority: string;
  dependencies: string[];
  tier: number;
  attempt_count: number;
  discovery_depth: number;
  discovery_reason?: string | null;
  expected_files?: string[];
  verification_commands?: string[];
  metadata?: Record<string, unknown>;
}

export interface TaskGraphPayload {
  project_id: string;
  version: number;
  status: string;
  created_at: string;
  updated_at: string;
  metadata: Record<string, unknown>;
  tasks: TaskNodeData[];
  edges: Array<{ source: string; target: string }>;
  metrics: {
    tasks_count: number;
    max_depth: number;
    max_fanout: number;
  };
}

export interface ReviewPresentation {
  project_id: string;
  project_name: string;
  specification: string;
  graph_version: number;
  graph_status: string;
  content_hash: string;
  tasks_count: number;
  source?: string;
  model?: string;
  quality_warnings?: Array<Record<string, unknown>>;
}

export interface ConstitutionAudit {
  project_id: string;
  project_name: string;
  constitution_version: string;
  constitution_checksum: string;
  rules_count: number;
  policies_count: number;
  compliant: boolean;
  is_compliant: boolean;
  risk_level: string;
  critical_violations_count: number;
  findings_count: number;
  findings: Array<{
    rule_id: string;
    severity: string;
    message: string;
    matched_pattern?: string | null;
  }>;
  audited_at: string;
}

export interface RunState {
  project_id: string;
  mode: string | null;
  is_running: boolean;
  pause_requested: boolean;
  cancel_requested: boolean;
  started_at: string | null;
  elapsed_seconds: number;
  terminal_status: string | null;
  reason: string | null;
}

export interface OrchestrationStreamEvent {
  event_id: number;
  project_id: string;
  event_type: string;
  task_id: string;
  run_id: string | null;
  timestamp: string;
  payload: Record<string, unknown>;
}

export interface EconomicsSummary {
  project_id: string;
  graph_version: number;
  budget_limit_usd: number;
  max_tokens_total: number;
  total_estimated_spend_usd: number;
  total_actual_spend_usd: number | null;
  pending_reserved_usd: number;
  remaining_budget_usd: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_tokens: number;
  total_invocations: number;
  total_reservations: number;
  reservations_by_status: Record<string, number>;
}

export interface TaskDiffEntry {
  task_id: string;
  title: string;
  task_status: string;
  branch?: string | null;
  worktree_path?: string | null;
  worktree_exists?: boolean;
  changed_files?: string[];
  files?: string[];
  diff?: string;
  patch?: string;
  verification_passed?: boolean | null;
  verification?: {
    status: string;
    passed: boolean;
    evidence_hash?: string | null;
    stdout?: string;
    stderr?: string;
    commands?: string[];
    command_results?: Array<{
      command: string;
      exit_code: number;
      stdout?: string;
      stderr?: string;
      duration_seconds?: number;
    }>;
  } | null;
}

export interface FailureRecordItem {
  id: string;
  project_id: string;
  task_id: string;
  graph_version: number;
  run_id?: string | null;
  failure_class: string;
  remediation_status: string;
  attempt_number: number;
  classification_reason?: string;
  diagnostic: {
    error_type: string;
    error_message: string;
    suspect_files: string[];
    stack_trace: string;
    failed_test_name?: string | null;
    command: string;
    confidence: string;
  };
  metadata?: Record<string, unknown>;
  created_at: string;
}

export interface DocAuditReport {
  id: string;
  project_id: string;
  graph_version: number;
  is_valid: boolean;
  errors_count: number;
  warnings_count: number;
  evidence_hash: string;
  created_at: string;
  findings: Array<{
    finding_type: string;
    severity: string;
    message: string;
    file_path?: string | null;
    line_number?: number | null;
  }>;
  doctest_report?: {
    total_snippets: number;
    passed_count: number;
    failed_count: number;
    is_successful: boolean;
    results: Array<{
      passed: boolean;
      output: string;
      error?: string | null;
      execution_time_ms: number;
      snippet: {
        file_path: string;
        line_number: number;
        code: string;
      };
    }>;
  } | null;
}

export interface EnvEntry {
  key: string;
  group: string;
  secret: boolean;
  multi: boolean;
  default: string;
  description: string;
  is_set: boolean;
  source: string;
  value: string | null;
  masked_preview: string;
  key_pool_masked: string[];
  key_count: number;
}

export interface ClusterNodeItem {
  node_id: string;
  address: string;
  port: number;
  status: string;
  active_task_id?: string | null;
  last_heartbeat?: string | null;
  lease_expires_at?: string | null;
  capabilities?: {
    cpu_cores: number;
    ram_mb: number;
    gpu_available?: boolean;
    os_platform: string;
    runtimes: string[];
  };
}

export interface ClusterLeaseItem {
  lease_id: string;
  task_id: string;
  node_id: string;
  duration_seconds: number;
  expires_at: string;
  granted_at: string;
}

export interface IsolationTierStatus {
  available: boolean;
  detail: string;
  security_profile: string;
}

export interface AuthStatusResponse {
  team_auth_enabled: boolean;
  authenticated: boolean;
  login_url?: string;
  actor: {
    user_id: string;
    github_login: string;
    display_name: string;
    org_id: string | null;
    role: string;
    auth_method: string;
    avatar_url?: string;
  } | null;
  orgs: Array<{ id: string; name: string; slug: string; role: string; monthly_spend_limit_usd: number }>;
}

export type OrgRole = 'ADMIN' | 'REVIEWER' | 'OPERATOR' | 'VIEWER';

export interface OrgSummary {
  id: string;
  name: string;
  slug: string;
  monthly_spend_limit_usd: number;
  monthly_spend_usd?: number;
  projects_count?: number;
  members_count?: number;
  created_at: string;
  role?: string;
}

export interface OrgMemberItem {
  user_id: string;
  github_login: string;
  display_name: string;
  avatar_url?: string;
  email?: string;
  role: OrgRole;
  bound_at?: string;
}

export interface ApiTokenRecord {
  id: string;
  user_id: string;
  org_id: string;
  label: string;
  scopes: string[];
  revoked_at?: string | null;
  created_at: string;
}

export interface AuditLogItem {
  id: string;
  org_id: string;
  actor_user_id: string;
  action: string;
  target_type: string;
  target_id: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface BillingSyncResponse {
  ok: boolean;
  signature_mode: string;
  payload_sha256: string;
  usage: {
    org_id: string;
    org_name: string;
    slug: string;
    projects_count: number;
    monthly_spend_usd: number;
    monthly_spend_limit_usd: number;
    utilization_pct: number;
    over_budget: boolean;
    synced_at: string;
  };
}

export interface DossierTaskCard {
  task_id: string;
  title: string;
  description: string;
  objective: string;
  status: string;
  priority: string;
  tier: number;
  dependencies: string[];
  acceptance_criteria: string[];
  verification_commands: string[];
  attempt_count: number;
  max_attempts: number;
  repair_attempts: number;
  was_repaired: boolean;
  verification_status: string;
  verification_passed: boolean;
  verification_exit_code: number | null;
  verification_evidence_hash: string;
  verification_stdout: string;
  worktree_branch: string;
  commit_sha: string;
  changed_files: string[];
  insertions: number;
  deletions: number;
  diff_stat: string;
  diff_excerpt: string;
  model_used: string;
  provider_used: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  latency_ms: number;
  failures: Array<Record<string, unknown>>;
}

export interface MorningDossierPayload {
  generated_at: string;
  project: {
    id: string;
    name: string;
    root_path: string;
    specification: string;
    status: string;
    target_branch: string;
    integration_policy: string;
    execution_sandbox: string;
    execution_strategy: string;
  };
  graph: {
    version: number;
    status: string;
    content_hash: string;
    planner_provider: string;
    planner_model: string;
    planner_source: string;
    summary: string;
    edges: Array<{ source: string; target: string }>;
  };
  metrics: {
    tasks_total: number;
    tasks_completed: number;
    tasks_failed: number;
    first_pass_tasks: number;
    self_repaired_tasks: number;
    total_attempts: number;
    failures_recorded: number;
    failures_repaired: number;
    failures_unresolved: number;
    files_touched_count: number;
    insertions: number;
    deletions: number;
    total_input_tokens: number;
    total_output_tokens: number;
    total_tokens: number;
    actual_spend_usd: number;
    budget_limit_usd: number;
    model_latency_seconds: number;
  };
  tldr_points: string[];
  diagrams: {
    dag_mermaid: string;
    repair_sequence_mermaid: string;
    cost_chart_mermaid: string;
  };
  files_inventory: Array<{ path: string; tasks: string[]; status: string }>;
  tasks: DossierTaskCard[];
  failures: Array<Record<string, unknown>>;
  routing_decisions_count: number;
  review_checklist: Array<{ id: string; label: string; checked: boolean; detail: string }>;
  doc_audit: Record<string, unknown> | null;
}

export interface MorningReportResponse {
  project_id: string;
  filename: string;
  html_filename?: string;
  markdown: string;
  html?: string;
  dossier?: MorningDossierPayload;
}
