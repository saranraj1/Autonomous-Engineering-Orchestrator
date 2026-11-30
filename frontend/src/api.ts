const BASE = '';

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers || {}),
    },
    ...init,
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    const rawText = await res.text();
    if (rawText) {
      try {
        const payload = JSON.parse(rawText);
        detail = payload?.detail ? String(payload.detail) : rawText;
      } catch {
        detail = rawText;
      }
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<import('./types').HealthResponse>('/api/health'),
  listProjects: () => request<{ projects: import('./types').ProjectSummary[] }>('/api/projects'),
  createProject: (body: {
    name: string;
    root_path: string;
    specification: string;
    target_branch: string;
    integration_policy: 'MANUAL_REVIEW' | 'DIRECT_MERGE';
    execution_strategy?: 'single' | 'adaptive' | 'squad';
    budget_strategy?: 'downgrade_then_pivot' | 'pivot_only' | 'strict_halt';
    execution_sandbox?: 'worktree_local' | 'docker_container' | 'auto';
    docker_image?: string;
    docker_network?: 'none' | 'bridge';
  }) => request<{ project: import('./types').ProjectSummary }>('/api/projects', { method: 'POST', body: JSON.stringify(body) }),
  updateProjectSettings: (
    id: string,
    body: {
      execution_strategy?: 'single' | 'adaptive' | 'squad';
      budget_strategy?: 'downgrade_then_pivot' | 'pivot_only' | 'strict_halt';
      execution_sandbox?: 'worktree_local' | 'docker_container' | 'auto';
      integration_policy?: 'MANUAL_REVIEW' | 'DIRECT_MERGE';
      docker_image?: string;
      docker_network?: 'none' | 'bridge';
      target_branch?: string;
      repo_memory_enabled?: boolean;
    }
  ) =>
    request<{ project: import('./types').ProjectSummary }>(`/api/projects/${encodeURIComponent(id)}/settings`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  getProjectDetail: (id: string) => request<{
    execution_status: {
      summary: import('./types').ProjectSummary;
      tasks: Record<string, Record<string, unknown>>;
      latest_documentation_audit: Record<string, unknown> | null;
    };
    economics: import('./types').EconomicsSummary;
    run_state: import('./types').RunState;
    integration_policy: string;
  }>(`/api/projects/${encodeURIComponent(id)}`),
  inspectRepo: (id: string) =>
    request<import('./types').RepoInspectResult>(`/api/projects/${encodeURIComponent(id)}/inspect`, { method: 'POST' }),

  // Plan & DAG Gate
  generatePlan: (id: string) =>
    request<{
      graph: import('./types').TaskGraphPayload;
      review: import('./types').ReviewPresentation;
      constitution_audit: import('./types').ConstitutionAudit;
    }>(`/api/projects/${encodeURIComponent(id)}/plan`, { method: 'POST' }),
  getPlanReview: (id: string) =>
    request<{
      graph: import('./types').TaskGraphPayload;
      review: import('./types').ReviewPresentation;
      constitution_audit: import('./types').ConstitutionAudit;
      approval_events: Array<Record<string, unknown>>;
    }>(`/api/projects/${encodeURIComponent(id)}/plan/review`),
  approvePlan: (id: string, body: { expected_content_hash: string; notes: string; reviewer_name?: string }) =>
    request<{ graph: import('./types').TaskGraphPayload }>(`/api/projects/${encodeURIComponent(id)}/plan/approve`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  requestPlanChanges: (id: string, body: { expected_content_hash?: string; feedback: string }) =>
    request<{ graph: import('./types').TaskGraphPayload }>(
      `/api/projects/${encodeURIComponent(id)}/plan/request-changes`,
      { method: 'POST', body: JSON.stringify(body) }
    ),
  rejectPlan: (id: string, body: { expected_content_hash?: string; reason: string }) =>
    request<{ graph: import('./types').TaskGraphPayload }>(`/api/projects/${encodeURIComponent(id)}/plan/reject`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Execution & SSE
  executeProject: (id: string) =>
    request<{ run_state: import('./types').RunState }>(`/api/projects/${encodeURIComponent(id)}/execute`, {
      method: 'POST',
      body: JSON.stringify({}),
    }),
  resumeProject: (id: string) =>
    request<{ run_state: import('./types').RunState }>(`/api/projects/${encodeURIComponent(id)}/resume`, {
      method: 'POST',
      body: JSON.stringify({}),
    }),
  pauseProject: (id: string) =>
    request<{ run_state: import('./types').RunState }>(`/api/projects/${encodeURIComponent(id)}/pause`, {
      method: 'POST',
    }),
  cancelProject: (id: string) =>
    request<{ run_state: import('./types').RunState }>(`/api/projects/${encodeURIComponent(id)}/cancel`, {
      method: 'POST',
    }),
  getEventHistory: (id: string, after = 0) =>
    request<{ events: import('./types').OrchestrationStreamEvent[]; run_state: import('./types').RunState }>(
      `/api/projects/${encodeURIComponent(id)}/events/history?after=${after}`
    ),

  // Worktree Diffs & Merge
  getDiffs: (id: string) =>
    request<{
      project_id: string;
      target_branch: string;
      integration_policy: string;
      tasks: Record<string, import('./types').TaskDiffEntry>;
      diffs: import('./types').TaskDiffEntry[];
    }>(`/api/projects/${encodeURIComponent(id)}/diffs`),
  integrateProject: (id: string, body: { task_id?: string; policy?: string; target_branch?: string }) =>
    request<Record<string, unknown>>(`/api/projects/${encodeURIComponent(id)}/integrate`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  retainWorktree: (id: string, taskId: string) =>
    request<Record<string, unknown>>(
      `/api/projects/${encodeURIComponent(id)}/worktrees/${encodeURIComponent(taskId)}/retain`,
      { method: 'POST' }
    ),
  listWorktreeFiles: (id: string, taskId: string) =>
    request<{ project_id: string; task_id: string; worktree_path: string; files: Array<{ path: string; size_bytes: number }> }>(
      `/api/projects/${encodeURIComponent(id)}/worktrees/${encodeURIComponent(taskId)}/files`
    ),
  readWorktreeFile: (id: string, taskId: string, path: string) =>
    request<{ project_id: string; task_id: string; path: string; truncated: boolean; content: string }>(
      `/api/projects/${encodeURIComponent(id)}/worktrees/${encodeURIComponent(taskId)}/files?path=${encodeURIComponent(path)}`
    ),
  openWorktreePR: (id: string, taskId: string, body?: { title?: string; body?: string; target_branch?: string; draft?: boolean }) =>
    request<{ ok: boolean; branch: string; base: string; pr_url: string; draft: boolean }>(
      `/api/projects/${encodeURIComponent(id)}/worktrees/${encodeURIComponent(taskId)}/open-pr`,
      { method: 'POST', body: JSON.stringify(body || {}) }
    ),

  // Diagnostics & Repairs
  getFailures: (id: string) =>
    request<{
      project_id: string;
      failures: import('./types').FailureRecordItem[];
      tasks: Record<string, Record<string, unknown>>;
      budget: Record<string, unknown> | null;
    }>(`/api/projects/${encodeURIComponent(id)}/failures`),
  retryTask: (id: string, taskId: string, body: { hint?: string; override_verification_cmd?: string }) =>
    request<{ task: Record<string, unknown>; summary: import('./types').ProjectSummary }>(
      `/api/projects/${encodeURIComponent(id)}/tasks/${encodeURIComponent(taskId)}/retry`,
      { method: 'POST', body: JSON.stringify(body) }
    ),

  // GitHub `gh` CLI Bridge
  getGithubStatus: () =>
    request<{ gh_installed: boolean; authenticated: boolean; account: string; detail: string }>('/api/github/status'),
  fetchGithubIssue: (body: { issue_ref: string; repo_path?: string }) =>
    request<{ number: number | string; title: string; body: string; url: string; labels: string[]; suggested_project_name: string; specification: string }>(
      '/api/github/issue',
      { method: 'POST', body: JSON.stringify(body) }
    ),

  // Docs & Audit
  getDocAudit: (id: string) =>
    request<{
      latest: import('./types').DocAuditReport | null;
      history: import('./types').DocAuditReport[];
      release_gate: Record<string, unknown>;
    }>(`/api/projects/${encodeURIComponent(id)}/docs/audit`),
  runDocAudit: (id: string, executeSnippets: boolean) =>
    request<{ report: import('./types').DocAuditReport; release_gate: Record<string, unknown> }>(
      `/api/projects/${encodeURIComponent(id)}/docs/audit`,
      { method: 'POST', body: JSON.stringify({ execute_snippets: executeSnippets }) }
    ),
  getMorningReport: (id: string) =>
    request<import('./types').MorningReportResponse>(
      `/api/projects/${encodeURIComponent(id)}/morning-report`
    ),

  // Models, Dry-Run, Economics, Policies
  getModels: () =>
    request<{ primary_runtime: Record<string, unknown>; endpoints: import('./types').EndpointSummary[] }>('/api/models'),
  pingModel: (name: string) =>
    request<{ provider: string; status: string; reachable: boolean; latency_ms: number; detail: string }>(
      `/api/models/${encodeURIComponent(name)}/ping`,
      { method: 'POST' }
    ),
  dryRunRouter: (body: { task_title: string; task_description?: string; project_id?: string }) =>
    request<Record<string, unknown>>('/api/models/dry-run', { method: 'POST', body: JSON.stringify(body) }),
  getEconomics: (id: string) =>
    request<{ economics: import('./types').EconomicsSummary; mutations: Array<Record<string, unknown>> }>(
      `/api/projects/${encodeURIComponent(id)}/economics`
    ),
  getBudgetAdmissionPreview: (id: string, version?: number) =>
    request<import('./budgetTypes').BudgetAdmissionPreviewResponse>(
      `/api/projects/${encodeURIComponent(id)}/budget/admission-preview${
        version !== undefined ? `?version=${version}` : ''
      }`
    ),
  mutateBudget: (id: string, body: { new_max_spend_usd: number; reason: string }) =>
    request<{ economics: import('./types').EconomicsSummary }>(`/api/projects/${encodeURIComponent(id)}/budget`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  getIntelligence: (id: string) =>
    request<Record<string, unknown>>(`/api/projects/${encodeURIComponent(id)}/intelligence`),
  getPolicies: () => request<{ active_policy: Record<string, unknown>; scorecards: Array<Record<string, unknown>> }>('/api/policies'),
  rollbackPolicy: (body: { target_version: string; reason: string }) =>
    request<Record<string, unknown>>('/api/policies/rollback', { method: 'POST', body: JSON.stringify(body) }),

  // Settings, Constitution & .env Key Rotation
  getConstitution: (id: string) =>
    request<{ spec: Record<string, unknown>; audit: import('./types').ConstitutionAudit }>(
      `/api/projects/${encodeURIComponent(id)}/constitution`
    ),
  getEnvSettings: () =>
    request<{
      env_path: string;
      env_exists: boolean;
      models_config_path: string;
      models_config_exists: boolean;
      entries: import('./types').EnvEntry[];
    }>('/api/settings/env'),
  updateEnvSettings: (updates: Array<{
    key: string;
    value?: string | null;
    add_keys?: string[];
    remove_masked_indices?: number[];
    clear?: boolean;
  }>) =>
    request<{ updated_keys: string[]; status: { entries: import('./types').EnvEntry[] } }>('/api/settings/env', {
      method: 'PUT',
      body: JSON.stringify({ updates }),
    }),
  updateModelsConfig: (body: { endpoints: Array<Record<string, unknown>>; remove_names?: string[] }) =>
    request<{ ok: boolean; endpoints: import('./types').EndpointSummary[] }>('/api/settings/models', {
      method: 'PUT',
      body: JSON.stringify(body),
    }),

  // Plan 2: Cluster Workers, Isolation Matrix & Team Auth
  getClusterNodes: () =>
    request<{
      distributed_enabled: boolean;
      gate: Record<string, unknown> | null;
      nodes: import('./types').ClusterNodeItem[];
    }>('/api/cluster/nodes'),
  getClusterLeases: () =>
    request<{ leases: import('./types').ClusterLeaseItem[] }>('/api/cluster/leases'),
  drainClusterNode: (nodeId: string) =>
    request<{ ok: boolean; node: import('./types').ClusterNodeItem }>(
      `/api/cluster/drain/${encodeURIComponent(nodeId)}`,
      { method: 'POST' }
    ),
  getIsolationMatrix: () =>
    request<{
      recommended_tier: string;
      matrix: Record<string, import('./types').IsolationTierStatus>;
    }>('/api/cluster/isolation-matrix'),
  getAuthMe: () => request<import('./types').AuthStatusResponse>('/api/auth/me'),
  getGithubLoginUrl: () => request<{ authorize_url: string; state: string }>('/api/auth/github/login'),
  logout: () => request<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),
  listApiTokens: (orgId?: string) =>
    request<{ tokens: import('./types').ApiTokenRecord[] }>(
      orgId ? `/api/auth/tokens?org_id=${encodeURIComponent(orgId)}` : '/api/auth/tokens'
    ),
  createApiToken: (body: { org_id?: string; label: string; scopes?: string[] }) =>
    request<{ token: string; record: import('./types').ApiTokenRecord }>('/api/auth/tokens', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  revokeApiToken: (tokenId: string) =>
    request<{ ok: boolean }>(`/api/auth/tokens/${encodeURIComponent(tokenId)}`, { method: 'DELETE' }),

  // Direction A: Team Governance, RBAC Members, SIEM Audit & Stripe Billing
  listOrgs: () => request<{ orgs: import('./types').OrgSummary[] }>('/api/orgs'),
  createOrg: (body: { name: string; slug: string; monthly_spend_limit_usd: number }) =>
    request<{ organization: import('./types').OrgSummary }>('/api/orgs', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  listOrgMembers: (orgId: string) =>
    request<{ org_id: string; members: import('./types').OrgMemberItem[] }>(
      `/api/orgs/${encodeURIComponent(orgId)}/members`
    ),
  bindOrgMember: (
    orgId: string,
    body: {
      user_id?: string;
      github_login?: string;
      display_name?: string;
      role: 'ADMIN' | 'REVIEWER' | 'OPERATOR' | 'VIEWER';
    }
  ) =>
    request<{ org_id: string; binding: Record<string, unknown>; member: import('./types').OrgMemberItem }>(
      `/api/orgs/${encodeURIComponent(orgId)}/members`,
      {
        method: 'POST',
        body: JSON.stringify(body),
      }
    ),
  updateOrgBudget: (orgId: string, monthly_spend_limit_usd: number) =>
    request<{ org: import('./types').OrgSummary }>(
      `/api/orgs/${encodeURIComponent(orgId)}/budget`,
      {
        method: 'PUT',
        body: JSON.stringify({ monthly_spend_limit_usd }),
      }
    ),
  getOrgAuditLogs: (orgId: string, limit = 100) =>
    request<{ org_id: string; logs: import('./types').AuditLogItem[] }>(
      `/api/orgs/${encodeURIComponent(orgId)}/audit-logs?limit=${limit}`
    ),
  getOrgAuditJsonlUrl: (orgId: string, limit = 200) =>
    `/api/orgs/${encodeURIComponent(orgId)}/audit-logs?format=jsonl&limit=${limit}`,
  getOrgBillingCsvUrl: (orgId: string) =>
    `/api/orgs/${encodeURIComponent(orgId)}/billing/export?format=csv`,
  syncOrgBillingUsage: (orgId: string) =>
    request<import('./types').BillingSyncResponse>(
      `/api/orgs/${encodeURIComponent(orgId)}/billing/sync-usage`,
      { method: 'POST' }
    ),
};
