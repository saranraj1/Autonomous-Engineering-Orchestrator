import { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import type { BudgetAdmissionPreviewResponse, BudgetStrategy } from '../budgetTypes';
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
} from '../types';

export function useWorkbenchState() {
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

  useEffect(() => {
    if (!activeProjectId || !runState?.is_running) return;
    const timer = window.setInterval(() => {
      loadProjectState(activeProjectId);
    }, 1800);
    return () => window.clearInterval(timer);
  }, [activeProjectId, loadProjectState, runState?.is_running]);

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

  return {
    route,
    setRoute,
    mobileNavOpen,
    setMobileNavOpen,
    paletteOpen,
    setPaletteOpen,
    health,
    projects,
    activeProject,
    setActiveProjectId,
    isNewDraftMode,
    setIsNewDraftMode,
    inspectResult,
    setInspectResult,
    graph,
    review,
    constitution,
    tasksMap,
    runState,
    events,
    diffsData,
    failures,
    economics,
    setEconomics,
    intelligence,
    modelsData,
    policiesState,
    docAudit,
    setDocAudit,
    morningReport,
    setMorningReport,
    admissionPreview,
    setAdmissionPreview,
    sidebarCollapsed,
    toggleSidebarCollapse,
    dismissedBannerKey,
    setDismissedBannerKey,
    envState,
    clusterState,
    authStatus,
    busy,
    setBusy,
    errorMsg,
    setErrorMsg,
    flowPrompt,
    loadGlobal,
    loadClusterState,
    refreshAll,
    handleCreateInspectAndPlan,
  };
}
