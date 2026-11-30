import { useCallback, useEffect, useMemo, useState } from 'react';
import { ArrowRight, X } from 'lucide-react';
import { api } from './api';
import { CommandPalette } from './components/CommandPalette';
import { Sidebar } from './components/Sidebar';
import { TopBar } from './components/TopBar';
import type {
  AuthStatusResponse,
  ClusterLeaseItem,
  ClusterNodeItem,
  ConstitutionAudit,
  DocAuditReport,
  EconomicsSummary,
  EndpointSummary,
  EnvEntry,
  FailureRecordItem,
  HealthResponse,
  IsolationTierStatus,
  MorningReportResponse,
  OrchestrationStreamEvent,
  ProjectSummary,
  RepoInspectResult,
  ReviewPresentation,
  RunState,
  TaskDiffEntry,
  TaskGraphPayload,
  WorkbenchRoute,
} from './types';
import { ClusterWorkersView } from './views/ClusterWorkersView';
import { DiagnosticsView } from './views/DiagnosticsView';
import { DocsAuditView } from './views/DocsAuditView';
import { ExecutionView } from './views/ExecutionView';
import { ModelsRoutingView } from './views/ModelsRoutingView';
import { MorningReportView } from './views/MorningReportView';
import type { BudgetAdmissionPreviewResponse, BudgetStrategy } from './budgetTypes';
import { OverviewView } from './views/OverviewView';
import { PlanDagView } from './views/PlanDagView';
import { SettingsEnvView } from './views/SettingsEnvView';
import { TeamBillingView } from './views/TeamBillingView';
import { WorktreeDiffsView } from './views/WorktreeDiffsView';

export function App() {
  const [route, setRoute] = useState<WorkbenchRoute>('overview');
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [isNewDraftMode, setIsNewDraftMode] = useState(false);

  const [inspectResult, setInspectResult] = useState<RepoInspectResult | null>(null);
  const [graph, setGraph] = useState<TaskGraphPayload | null>(null);
  const [review, setReview] = useState<ReviewPresentation | null>(null);
  const [constitution, setConstitution] = useState<ConstitutionAudit | null>(null);

  const [tasksMap, setTasksMap] = useState<Record<string, Record<string, unknown>>>({});
  const [runState, setRunState] = useState<RunState | null>(null);
  const [events, setEvents] = useState<OrchestrationStreamEvent[]>([]);

  const [diffsData, setDiffsData] = useState<{
    target_branch: string;
    integration_policy: string;
    diffs: TaskDiffEntry[];
  }>({ target_branch: 'master', integration_policy: 'MANUAL_REVIEW', diffs: [] });
  const [failures, setFailures] = useState<FailureRecordItem[]>([]);

  const [economics, setEconomics] = useState<EconomicsSummary | null>(null);
  const [intelligence, setIntelligence] = useState<Record<string, unknown> | null>(null);
  const [modelsData, setModelsData] = useState<{
    primary_runtime: Record<string, unknown> | null;
    endpoints: EndpointSummary[];
  }>({ primary_runtime: null, endpoints: [] });
  const [policiesState, setPoliciesState] = useState<{
    active_policy: Record<string, unknown>;
    scorecards: Array<Record<string, unknown>>;
  } | null>(null);

  const [docAudit, setDocAudit] = useState<{
    latest: DocAuditReport | null;
    release_gate: Record<string, unknown> | null;
  }>({ latest: null, release_gate: null });
  const [morningReport, setMorningReport] = useState<MorningReportResponse | null>(null);
  const [admissionPreview, setAdmissionPreview] = useState<BudgetAdmissionPreviewResponse | null>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem('aeo_sidebar_collapsed') === '1';
    } catch {
      return false;
    }
  });
  const [dismissedBannerKey, setDismissedBannerKey] = useState<string | null>(null);

  const [envState, setEnvState] = useState<{
    env_path: string;
    models_config_path: string;
    entries: EnvEntry[];
  }>({ env_path: '.env', models_config_path: 'models.json', entries: [] });

  const [clusterState, setClusterState] = useState<{
    distributed_enabled: boolean;
    gate: Record<string, unknown> | null;
    nodes: ClusterNodeItem[];
    leases: ClusterLeaseItem[];
    recommended_tier: string;
    matrix: Record<string, IsolationTierStatus>;
  }>({
    distributed_enabled: false,
    gate: null,
    nodes: [],
    leases: [],
    recommended_tier: 'worktree_local',
    matrix: {},
  });
  const [authStatus, setAuthStatus] = useState<AuthStatusResponse | null>(null);

  const [busy, setBusy] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadClusterState = useCallback(async () => {
    const [nodesRes, leasesRes, isoRes, authRes] = await Promise.all([
      api.getClusterNodes().catch(() => ({ distributed_enabled: false, gate: null, nodes: [] })),
      api.getClusterLeases().catch(() => ({ leases: [] })),
      api.getIsolationMatrix().catch(() => ({ recommended_tier: 'worktree_local', matrix: {} })),
      api.getAuthMe().catch(() => null),
    ]);
    setClusterState({
      distributed_enabled: Boolean(nodesRes.distributed_enabled),
      gate: nodesRes.gate,
      nodes: nodesRes.nodes || [],
      leases: leasesRes.leases || [],
      recommended_tier: isoRes.recommended_tier || 'worktree_local',
      matrix: isoRes.matrix || {},
    });
    if (authRes) {
      setAuthStatus(authRes);
    }
  }, []);

  const loadGlobal = useCallback(async () => {
    const [h, prjRes, mRes, pRes, envRes] = await Promise.all([
      api.health(),
      api.listProjects(),
      api.getModels(),
      api.getPolicies(),
      api.getEnvSettings(),
    ]);
    setHealth(h);
    setProjects(prjRes.projects);
    setModelsData({ primary_runtime: mRes.primary_runtime, endpoints: mRes.endpoints });
    setPoliciesState(pRes);
    setEnvState({
      env_path: envRes.env_path,
      models_config_path: envRes.models_config_path,
      entries: envRes.entries,
    });
    void loadClusterState();
  }, [loadClusterState]);

  useEffect(() => {
    if (!isNewDraftMode && !activeProjectId && projects.length > 0) {
      setActiveProjectId(projects[0].project_id);
    }
  }, [activeProjectId, isNewDraftMode, projects]);

  const loadProjectState = useCallback(async (pid: string) => {
    try {
      const [detail, econRes, diffRes, failRes, histRes] = await Promise.all([
        api.getProjectDetail(pid),
        api.getEconomics(pid),
        api.getDiffs(pid),
        api.getFailures(pid),
        api.getEventHistory(pid),
      ]);
      setTasksMap(detail.execution_status.tasks || {});
      setRunState(detail.run_state);
      setEconomics(econRes.economics);
      setDiffsData({
        target_branch: diffRes.target_branch || 'master',
        integration_policy: diffRes.integration_policy || 'MANUAL_REVIEW',
        diffs: diffRes.diffs || [],
      });
      setFailures(failRes.failures || []);
      setEvents(histRes.events || []);

      // Load plan review if a graph exists
      if (detail.execution_status.summary.active_graph_version) {
        const rev = await api.getPlanReview(pid);
        setGraph(rev.graph);
        setReview(rev.review);
        setConstitution(rev.constitution_audit);
      } else {
        setGraph(null);
        setReview(null);
        const c = await api.getConstitution(pid).catch(() => null);
        if (c) setConstitution(c.audit);
      }

      const [intelRes, docRes, admRes] = await Promise.all([
        api.getIntelligence(pid).catch(() => null),
        api.getDocAudit(pid).catch(() => null),
        api.getBudgetAdmissionPreview(pid).catch(() => null),
      ]);
      if (intelRes) setIntelligence(intelRes);
      if (docRes) setDocAudit({ latest: docRes.latest, release_gate: docRes.release_gate });
      setAdmissionPreview(admRes);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    loadGlobal().catch((e) => setErrorMsg(e instanceof Error ? e.message : String(e)));
  }, [loadGlobal]);

  useEffect(() => {
    if (activeProjectId && !isNewDraftMode) {
      setInspectResult(null);
      setMorningReport(null);
      setAdmissionPreview(null);
      setErrorMsg(null);
      loadProjectState(activeProjectId);
    }
  }, [activeProjectId, isNewDraftMode, loadProjectState]);

  // Live SSE event stream subscription
  useEffect(() => {
    if (!activeProjectId || isNewDraftMode) return;
    const source = new EventSource(`/api/projects/${encodeURIComponent(activeProjectId)}/events`);
    source.addEventListener('orchestration', (msg) => {
      try {
        const parsed = JSON.parse((msg as MessageEvent).data) as OrchestrationStreamEvent;
        setEvents((prev) => {
          if (prev.some((p) => p.event_id === parsed.event_id)) return prev;
          return [...prev.slice(-499), parsed];
        });
        if (
          parsed.event_type === 'project_completed' ||
          parsed.event_type === 'project_failed' ||
          parsed.event_type === 'project_paused' ||
          parsed.event_type === 'task_completed' ||
          parsed.event_type === 'task_failed' ||
          parsed.event_type === 'budget_pivot'
        ) {
          loadProjectState(activeProjectId);
          loadGlobal();
        }
      } catch {
        // Ignore malformed frames
      }
    });
    return () => {
      source.close();
    };
  }, [activeProjectId, isNewDraftMode, loadGlobal, loadProjectState]);

  // Poll active run state smoothly when executing
  useEffect(() => {
    if (!activeProjectId || !runState?.is_running) return;
    const timer = window.setInterval(() => {
      loadProjectState(activeProjectId);
    }, 1800);
    return () => window.clearInterval(timer);
  }, [activeProjectId, loadProjectState, runState?.is_running]);

  // Global Ctrl+K / Cmd+K shortcut
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const activeProject = isNewDraftMode
    ? null
    : projects.find((p) => p.project_id === activeProjectId) || null;

  const refreshAll = useCallback(async () => {
    await loadGlobal();
    if (activeProjectId && !isNewDraftMode) {
      await loadProjectState(activeProjectId);
    }
  }, [activeProjectId, isNewDraftMode, loadGlobal, loadProjectState]);

  const handleCreateInspectAndPlan = async (input: {
    name: string;
    root_path: string;
    target_branch: string;
    integration_policy: 'MANUAL_REVIEW' | 'DIRECT_MERGE';
    execution_strategy?: 'single' | 'adaptive' | 'squad';
    budget_strategy?: BudgetStrategy;
    execution_sandbox?: 'worktree_local' | 'docker_container' | 'auto';
    specification: string;
  }) => {
    setBusy('intake');
    setErrorMsg(null);
    try {
      const created = await api.createProject(input);
      const pid = created.project.project_id;
      const insp = await api.inspectRepo(pid);
      setInspectResult(insp);
      await api.generatePlan(pid);
      setIsNewDraftMode(false);
      setActiveProjectId(pid);
      await loadGlobal();
      await loadProjectState(pid);
      setRoute('plan');
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const toggleSidebarCollapse = useCallback(() => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem('aeo_sidebar_collapsed', next ? '1' : '0');
      } catch {
        // Ignore storage error
      }
      return next;
    });
  }, []);

  const flowPrompt = useMemo(() => {
    if (!activeProject || isNewDraftMode || runState?.is_running) return null;
    const gs = (activeProject.graph_status || '').toUpperCase();
    const ps = (activeProject.status || '').toUpperCase();
    const ver = activeProject.active_graph_version || 1;
    const readyDiffs = diffsData.diffs.filter((d) => d.task_status === 'READY_FOR_INTEGRATION').length;

    if (route === 'overview' && gs === 'DRAFT') {
      return {
        key: `${activeProject.project_id}-draft-${ver}-${route}`,
        message: `Candidate Plan v${ver} is ready for review & SHA-256 authorization.`,
        cta: 'Open Plan & DAG Gate',
        target: 'plan' as const,
      };
    }
    if (route === 'plan' && gs === 'APPROVED') {
      return {
        key: `${activeProject.project_id}-approved-${ver}-${route}`,
        message: `Plan v${ver} is approved cleanly and ready for isolated worktree execution.`,
        cta: 'Open Live Execution',
        target: 'execution' as const,
      };
    }
    if (route === 'execution' && readyDiffs > 0 && ps !== 'COMPLETED') {
      return {
        key: `${activeProject.project_id}-diffs-${readyDiffs}-${route}`,
        message: `${readyDiffs} verified branch diff(s) are ready to review & merge.`,
        cta: 'Open Worktree Diffs',
        target: 'diffs' as const,
      };
    }
    if ((route === 'execution' || route === 'diffs') && (ps === 'COMPLETED' || ps === 'PAUSED')) {
      return {
        key: `${activeProject.project_id}-dossier-${ps}-${route}`,
        message:
          ps === 'PAUSED'
            ? 'Run paused with budget-aware telemetry saved — inspect shortfall & completed work.'
            : 'All tasks verified — inspect diagrams, diffs & verification proof in Morning Dossier.',
        cta: 'Open Morning Dossier',
        target: 'report' as const,
      };
    }
    return null;
  }, [activeProject, diffsData.diffs, isNewDraftMode, route, runState?.is_running]);

  return (
    <div className="h-screen flex flex-col bg-[#050507] text-[#e4e4e7] overflow-hidden">
      <TopBar
        projects={projects}
        activeProject={activeProject}
        onSelectProject={(id) => {
          setIsNewDraftMode(false);
          setActiveProjectId(id);
        }}
        onNewProject={() => {
          setIsNewDraftMode(true);
          setRoute('overview');
        }}
        route={route}
        onNavigate={setRoute}
        health={health}
        economics={economics}
        runState={runState}
        authStatus={authStatus}
        onOpenPalette={() => setPaletteOpen(true)}
        onToggleMobileNav={() => setMobileNavOpen((v) => !v)}
      />

      <div className="flex-1 flex min-h-0">
        <Sidebar
          route={route}
          onNavigate={setRoute}
          activeProject={activeProject}
          diffsCount={diffsData.diffs.length}
          failuresCount={failures.length}
          runState={runState}
          mobileOpen={mobileNavOpen}
          onCloseMobile={() => setMobileNavOpen(false)}
          collapsed={sidebarCollapsed}
          onToggleCollapse={toggleSidebarCollapse}
        />

        <main className="flex-1 overflow-y-auto p-4 lg:p-6 bg-[#050507]">
          <div className="max-w-[1440px] mx-auto">
            {flowPrompt && dismissedBannerKey !== flowPrompt.key && (
              <div className="mb-4 rounded-[6px] border border-[#242a38] bg-[#090b10] px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-[12px]">
                <span className="text-[#c4c7d0]">{flowPrompt.message}</span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setRoute(flowPrompt.target)}
                    className="px-2.5 py-1 rounded bg-[#f4f4f5] text-[#09090b] font-medium text-[11.5px] inline-flex items-center gap-1 hover:bg-[#e4e4e7] transition-colors"
                  >
                    <span>{flowPrompt.cta}</span>
                    <ArrowRight className="w-3 h-3" />
                  </button>
                  <button
                    type="button"
                    onClick={() => setDismissedBannerKey(flowPrompt.key)}
                    aria-label="Dismiss next step banner"
                    className="p-1 text-[#7f8594] hover:text-[#e4e4e7]"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}
            {route === 'overview' && (
              <OverviewView
                activeProject={activeProject}
                health={health}
                inspectResult={inspectResult}
                busy={busy}
                errorMsg={errorMsg}
                isNewDraftMode={isNewDraftMode || projects.length === 0}
                onCreateInspectAndPlan={handleCreateInspectAndPlan}
                onInspectExisting={async () => {
                  if (!activeProject) return;
                  setBusy('inspect');
                  setErrorMsg(null);
                  try {
                    const insp = await api.inspectRepo(activeProject.project_id);
                    setInspectResult(insp);
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(null);
                  }
                }}
                onGenerateExistingPlan={async () => {
                  if (!activeProject) return;
                  setBusy('plan');
                  setErrorMsg(null);
                  try {
                    await api.generatePlan(activeProject.project_id);
                    await refreshAll();
                    setRoute('plan');
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(null);
                  }
                }}
              />
            )}

            {route === 'plan' && (
              <PlanDagView
                activeProject={activeProject}
                graph={graph}
                review={review}
                constitution={constitution}
                admissionPreview={admissionPreview}
                busy={busy}
                errorMsg={errorMsg}
                onGeneratePlan={async () => {
                  if (!activeProject) return;
                  setBusy('plan');
                  setErrorMsg(null);
                  try {
                    await api.generatePlan(activeProject.project_id);
                    await refreshAll();
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(null);
                  }
                }}
                onApprovePlan={async (hash, notes) => {
                  if (!activeProject) return;
                  setBusy('approve');
                  setErrorMsg(null);
                  try {
                    await api.approvePlan(activeProject.project_id, { expected_content_hash: hash, notes });
                    await refreshAll();
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(null);
                  }
                }}
                onRequestChanges={async (hash, feedback) => {
                  if (!activeProject) return;
                  setBusy('changes');
                  setErrorMsg(null);
                  try {
                    await api.requestPlanChanges(activeProject.project_id, { expected_content_hash: hash, feedback });
                    await refreshAll();
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(null);
                  }
                }}
                onRejectPlan={async (hash, reason) => {
                  if (!activeProject) return;
                  setBusy('reject');
                  setErrorMsg(null);
                  try {
                    await api.rejectPlan(activeProject.project_id, { expected_content_hash: hash, reason });
                    await refreshAll();
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(null);
                  }
                }}
                onExecutePlan={async () => {
                  if (!activeProject) return;
                  setBusy('execute');
                  setErrorMsg(null);
                  try {
                    await api.executeProject(activeProject.project_id);
                    await refreshAll();
                    setRoute('execution');
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(null);
                  }
                }}
              />
            )}

            {route === 'execution' && (
              <ExecutionView
                activeProject={activeProject}
                runState={runState}
                events={events}
                tasksMap={tasksMap}
                economics={economics}
                admissionPreview={admissionPreview}
                busy={busy}
                onExecute={async () => {
                  if (!activeProject) return;
                  setBusy('execute');
                  try {
                    await api.executeProject(activeProject.project_id);
                    await refreshAll();
                  } finally {
                    setBusy(null);
                  }
                }}
                onResume={async () => {
                  if (!activeProject) return;
                  setBusy('resume');
                  try {
                    await api.resumeProject(activeProject.project_id);
                    await refreshAll();
                  } finally {
                    setBusy(null);
                  }
                }}
                onPauseAfterTask={async () => {
                  if (!activeProject) return;
                  await api.pauseProject(activeProject.project_id);
                  await refreshAll();
                }}
                onCancel={async () => {
                  if (!activeProject) return;
                  await api.cancelProject(activeProject.project_id);
                  await refreshAll();
                }}
              />
            )}

            {route === 'diffs' && (
              <WorktreeDiffsView
                activeProject={activeProject}
                targetBranch={diffsData.target_branch}
                integrationPolicy={diffsData.integration_policy}
                diffs={diffsData.diffs}
                busy={busy}
                errorMsg={errorMsg}
                onIntegrateTask={async (taskId) => {
                  if (!activeProject) return;
                  setBusy('integrate');
                  setErrorMsg(null);
                  try {
                    await api.integrateProject(activeProject.project_id, { task_id: taskId });
                    await refreshAll();
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(null);
                  }
                }}
                onRetainWorktree={async (taskId) => {
                  if (!activeProject) return;
                  await api.retainWorktree(activeProject.project_id, taskId);
                  await refreshAll();
                }}
              />
            )}

            {route === 'diagnostics' && (
              <DiagnosticsView
                activeProject={activeProject}
                failures={failures}
                onRetryTask={async (taskId, hint, overrideCmd) => {
                  if (!activeProject) return;
                  await api.retryTask(activeProject.project_id, taskId, {
                    hint: hint || undefined,
                    override_verification_cmd: overrideCmd || undefined,
                  });
                  await refreshAll();
                }}
              />
            )}

            {route === 'models' && (
              <ModelsRoutingView
                activeProject={activeProject}
                primaryRuntime={modelsData.primary_runtime}
                endpoints={modelsData.endpoints}
                economics={economics}
                intelligence={intelligence}
                policiesState={policiesState}
                onPing={(name) => api.pingModel(name)}
                onDryRun={(task_title, task_description) =>
                  api.dryRunRouter({ task_title, task_description, project_id: activeProject?.project_id })
                }
                onMutateBudget={async (new_max_spend_usd, reason) => {
                  if (!activeProject) return;
                  const res = await api.mutateBudget(activeProject.project_id, { new_max_spend_usd, reason });
                  setEconomics(res.economics);
                  const adm = await api.getBudgetAdmissionPreview(activeProject.project_id).catch(() => null);
                  setAdmissionPreview(adm);
                }}
                onRollbackPolicy={async (target_version, reason) => {
                  await api.rollbackPolicy({ target_version, reason });
                  await loadGlobal();
                }}
              />
            )}

            {route === 'cluster' && (
              <ClusterWorkersView
                distributedEnabled={clusterState.distributed_enabled}
                gateInfo={clusterState.gate}
                nodes={clusterState.nodes}
                leases={clusterState.leases}
                recommendedTier={clusterState.recommended_tier}
                isolationMatrix={clusterState.matrix}
                authStatus={authStatus}
                busy={busy}
                onRefreshCluster={async () => {
                  setBusy('cluster');
                  try {
                    await loadClusterState();
                  } finally {
                    setBusy(null);
                  }
                }}
                onDrainNode={async (nodeId) => {
                  await api.drainClusterNode(nodeId);
                  await loadClusterState();
                }}
                onStartGithubLogin={async () => {
                  const res = await api.getGithubLoginUrl();
                  if (res.authorize_url) {
                    window.location.href = res.authorize_url;
                  }
                }}
              />
            )}

            {route === 'team' && (
              <TeamBillingView
                authStatus={authStatus}
                onRefreshGlobal={refreshAll}
                onStartGithubLogin={async () => {
                  const res = await api.getGithubLoginUrl();
                  if (res.authorize_url) {
                    window.location.href = res.authorize_url;
                  }
                }}
              />
            )}

            {route === 'docs' && (
              <DocsAuditView
                activeProject={activeProject}
                latestAudit={docAudit.latest}
                releaseGate={docAudit.release_gate}
                morningReport={morningReport}
                health={health}
                busy={busy}
                onRunAudit={async (executeSnippets) => {
                  if (!activeProject) return;
                  setBusy(executeSnippets ? 'doctest' : 'docaudit');
                  setErrorMsg(null);
                  try {
                    const res = await api.runDocAudit(activeProject.project_id, executeSnippets);
                    setDocAudit({ latest: res.report, release_gate: res.release_gate });
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(null);
                  }
                }}
                onLoadMorningReport={async () => {
                  if (!activeProject) return;
                  setBusy('report');
                  try {
                    const rep = await api.getMorningReport(activeProject.project_id);
                    setMorningReport(rep);
                  } finally {
                    setBusy(null);
                  }
                }}
                onOpenFullDossier={() => setRoute('report')}
              />
            )}

            {route === 'report' && (
              <MorningReportView
                activeProject={activeProject}
                reportData={morningReport}
                busy={busy}
                onGenerateReport={async () => {
                  if (!activeProject) return;
                  setBusy('report');
                  setErrorMsg(null);
                  try {
                    const rep = await api.getMorningReport(activeProject.project_id);
                    setMorningReport(rep);
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(null);
                  }
                }}
                onNavigate={setRoute}
                onIntegrateAll={async () => {
                  if (!activeProject) return;
                  setBusy('integrate');
                  setErrorMsg(null);
                  try {
                    await api.integrateProject(activeProject.project_id, { policy: 'DIRECT_MERGE' });
                    await refreshAll();
                    const rep = await api.getMorningReport(activeProject.project_id);
                    setMorningReport(rep);
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(null);
                  }
                }}
              />
            )}

            {route === 'settings' && (
              <SettingsEnvView
                activeProject={activeProject}
                constitution={constitution}
                envEntries={envState.entries}
                envPath={envState.env_path}
                modelsConfigPath={envState.models_config_path}
                endpoints={modelsData.endpoints}
                onSaveEnv={async (updates) => {
                  await api.updateEnvSettings(updates);
                  await refreshAll();
                }}
                onSaveModelEndpoint={async (ep) => {
                  await api.updateModelsConfig({ endpoints: [ep] });
                  await refreshAll();
                }}
                onSaveProjectSettings={async (body) => {
                  if (!activeProject) return;
                  await api.updateProjectSettings(activeProject.project_id, body);
                  await refreshAll();
                }}
              />
            )}
          </div>
        </main>
      </div>

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        projects={projects}
        activeProject={activeProject}
        onNavigate={setRoute}
        onSelectProject={(id) => {
          setIsNewDraftMode(false);
          setActiveProjectId(id);
        }}
        onInspectRepo={async () => {
          if (!activeProject) return;
          const insp = await api.inspectRepo(activeProject.project_id);
          setInspectResult(insp);
          setRoute('overview');
        }}
        onRunDocAudit={async () => {
          if (!activeProject) return;
          const res = await api.runDocAudit(activeProject.project_id, false);
          setDocAudit({ latest: res.report, release_gate: res.release_gate });
        }}
        onRefresh={refreshAll}
      />
    </div>
  );
}

export default App;
