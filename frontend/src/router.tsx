import { api } from './api';
import type { BudgetStrategy } from './budgetTypes';
import type { useWorkbenchState } from './hooks/useWorkbenchState';
import { ClusterWorkersView } from './views/ClusterWorkersView';
import { DiagnosticsView } from './views/DiagnosticsView';
import { DocsAuditView } from './views/DocsAuditView';
import { ExecutionView } from './views/ExecutionView';
import { ModelsRoutingView } from './views/ModelsRoutingView';
import { MorningReportView } from './views/MorningReportView';
import { OverviewView } from './views/OverviewView';
import { PlanDagView } from './views/PlanDagView';
import { SettingsEnvView } from './views/SettingsEnvView';
import { TeamBillingView } from './views/TeamBillingView';
import { WorktreeDiffsView } from './views/WorktreeDiffsView';

type WorkbenchState = ReturnType<typeof useWorkbenchState>;

export function WorkbenchRouter({ wb }: { wb: WorkbenchState }) {
  const {
    route,
    setRoute,
    health,
    projects,
    activeProject,
    isNewDraftMode,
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
    envState,
    clusterState,
    authStatus,
    busy,
    setBusy,
    errorMsg,
    setErrorMsg,
    loadGlobal,
    loadClusterState,
    refreshAll,
    handleCreateInspectAndPlan,
  } = wb;

  const runAction = async (busyKey: string, fn: () => Promise<void>) => {
    setBusy(busyKey);
    setErrorMsg(null);
    try {
      await fn();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const startGithubLogin = async () => {
    const res = await api.getGithubLoginUrl();
    if (res.authorize_url) {
      window.location.href = res.authorize_url;
    }
  };

  switch (route) {
    case 'overview':
      return (
        <OverviewView
          activeProject={activeProject}
          health={health}
          inspectResult={inspectResult}
          busy={busy}
          errorMsg={errorMsg}
          isNewDraftMode={isNewDraftMode || projects.length === 0}
          onCreateInspectAndPlan={handleCreateInspectAndPlan}
          onInspectExisting={() =>
            runAction('inspect', async () => {
              if (!activeProject) return;
              const insp = await api.inspectRepo(activeProject.project_id);
              setInspectResult(insp);
            })
          }
          onGenerateExistingPlan={() =>
            runAction('plan', async () => {
              if (!activeProject) return;
              await api.generatePlan(activeProject.project_id);
              await refreshAll();
              setRoute('plan');
            })
          }
        />
      );

    case 'plan':
      return (
        <PlanDagView
          activeProject={activeProject}
          graph={graph}
          review={review}
          constitution={constitution}
          admissionPreview={admissionPreview}
          busy={busy}
          errorMsg={errorMsg}
          onGeneratePlan={() =>
            runAction('plan', async () => {
              if (!activeProject) return;
              await api.generatePlan(activeProject.project_id);
              await refreshAll();
            })
          }
          onApprovePlan={(hash, notes) =>
            runAction('approve', async () => {
              if (!activeProject) return;
              await api.approvePlan(activeProject.project_id, { expected_content_hash: hash, notes });
              await refreshAll();
            })
          }
          onRequestChanges={(hash, feedback) =>
            runAction('changes', async () => {
              if (!activeProject) return;
              await api.requestPlanChanges(activeProject.project_id, { expected_content_hash: hash, feedback });
              await refreshAll();
            })
          }
          onRejectPlan={(hash, reason) =>
            runAction('reject', async () => {
              if (!activeProject) return;
              await api.rejectPlan(activeProject.project_id, { expected_content_hash: hash, reason });
              await refreshAll();
            })
          }
          onExecutePlan={() =>
            runAction('execute', async () => {
              if (!activeProject) return;
              await api.executeProject(activeProject.project_id);
              await refreshAll();
              setRoute('execution');
            })
          }
        />
      );

    case 'execution':
      return (
        <ExecutionView
          activeProject={activeProject}
          runState={runState}
          events={events}
          tasksMap={tasksMap}
          economics={economics}
          admissionPreview={admissionPreview}
          busy={busy}
          onExecute={() =>
            runAction('execute', async () => {
              if (!activeProject) return;
              await api.executeProject(activeProject.project_id);
              await refreshAll();
            })
          }
          onResume={() =>
            runAction('resume', async () => {
              if (!activeProject) return;
              await api.resumeProject(activeProject.project_id);
              await refreshAll();
            })
          }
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
      );

    case 'diffs':
      return (
        <WorktreeDiffsView
          activeProject={activeProject}
          targetBranch={diffsData.target_branch}
          integrationPolicy={diffsData.integration_policy}
          diffs={diffsData.diffs}
          busy={busy}
          errorMsg={errorMsg}
          onIntegrateTask={(taskId) =>
            runAction('integrate', async () => {
              if (!activeProject) return;
              await api.integrateProject(activeProject.project_id, { task_id: taskId });
              await refreshAll();
            })
          }
          onRetainWorktree={async (taskId) => {
            if (!activeProject) return;
            await api.retainWorktree(activeProject.project_id, taskId);
            await refreshAll();
          }}
        />
      );

    case 'diagnostics':
      return (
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
      );

    case 'models':
      return (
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
      );

    case 'cluster':
      return (
        <ClusterWorkersView
          distributedEnabled={clusterState.distributed_enabled}
          gateInfo={clusterState.gate}
          nodes={clusterState.nodes}
          leases={clusterState.leases}
          recommendedTier={clusterState.recommended_tier}
          isolationMatrix={clusterState.matrix}
          authStatus={authStatus}
          busy={busy}
          onRefreshCluster={() => runAction('cluster', loadClusterState)}
          onDrainNode={async (nodeId) => {
            await api.drainClusterNode(nodeId);
            await loadClusterState();
          }}
          onStartGithubLogin={startGithubLogin}
        />
      );

    case 'team':
      return (
        <TeamBillingView
          authStatus={authStatus}
          onRefreshGlobal={refreshAll}
          onStartGithubLogin={startGithubLogin}
        />
      );

    case 'docs':
      return (
        <DocsAuditView
          activeProject={activeProject}
          latestAudit={docAudit.latest}
          releaseGate={docAudit.release_gate}
          morningReport={morningReport}
          health={health}
          busy={busy}
          onRunAudit={(executeSnippets) =>
            runAction(executeSnippets ? 'doctest' : 'docaudit', async () => {
              if (!activeProject) return;
              const res = await api.runDocAudit(activeProject.project_id, executeSnippets);
              setDocAudit({ latest: res.report, release_gate: res.release_gate });
            })
          }
          onLoadMorningReport={() =>
            runAction('report', async () => {
              if (!activeProject) return;
              const rep = await api.getMorningReport(activeProject.project_id);
              setMorningReport(rep);
            })
          }
          onOpenFullDossier={() => setRoute('report')}
        />
      );

    case 'report':
      return (
        <MorningReportView
          activeProject={activeProject}
          reportData={morningReport}
          busy={busy}
          onGenerateReport={() =>
            runAction('report', async () => {
              if (!activeProject) return;
              const rep = await api.getMorningReport(activeProject.project_id);
              setMorningReport(rep);
            })
          }
          onNavigate={setRoute}
          onIntegrateAll={() =>
            runAction('integrate', async () => {
              if (!activeProject) return;
              await api.integrateProject(activeProject.project_id, { policy: 'DIRECT_MERGE' });
              await refreshAll();
              const rep = await api.getMorningReport(activeProject.project_id);
              setMorningReport(rep);
            })
          }
        />
      );

    case 'settings':
      return (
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
          onSaveProjectSettings={async (body: {
            execution_strategy: 'single' | 'adaptive' | 'squad';
            budget_strategy: BudgetStrategy;
            execution_sandbox: 'worktree_local' | 'docker_container' | 'auto';
            integration_policy: 'MANUAL_REVIEW' | 'DIRECT_MERGE';
            docker_image: string;
            docker_network: 'none' | 'bridge';
            repo_memory_enabled: boolean;
          }) => {
            if (!activeProject) return;
            await api.updateProjectSettings(activeProject.project_id, body);
            await refreshAll();
          }}
        />
      );
  }
}
