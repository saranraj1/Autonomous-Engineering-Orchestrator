import { StatusPill } from '../components/ui';
import type { BudgetStrategy } from '../budgetTypes';
import { GroundTruthAndPreflight } from '../features/overview/GroundTruthAndPreflight';
import { useOverviewForm } from '../features/overview/useOverviewForm';
import { WorkspaceIntakePanel } from '../features/overview/WorkspaceIntakePanel';
import type { HealthResponse, ProjectSummary, RepoInspectResult } from '../types';

interface OverviewViewProps {
  activeProject: ProjectSummary | null;
  health: HealthResponse | null;
  inspectResult: RepoInspectResult | null;
  busy: string | null;
  errorMsg: string | null;
  onCreateInspectAndPlan: (input: {
    name: string;
    root_path: string;
    target_branch: string;
    integration_policy: 'MANUAL_REVIEW' | 'DIRECT_MERGE';
    execution_strategy: 'single' | 'adaptive' | 'squad';
    budget_strategy: BudgetStrategy;
    execution_sandbox: 'worktree_local' | 'docker_container' | 'auto';
    specification: string;
  }) => Promise<void>;
  onInspectExisting: () => Promise<void>;
  onGenerateExistingPlan: () => Promise<void>;
  isNewDraftMode: boolean;
}

export function OverviewView({
  activeProject,
  health,
  inspectResult,
  busy,
  errorMsg,
  onCreateInspectAndPlan,
  onInspectExisting,
  onGenerateExistingPlan,
  isNewDraftMode,
}: OverviewViewProps) {
  const form = useOverviewForm({ activeProject, isNewDraftMode });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">Overview &amp; Intake</h1>
        <p className="text-[12.5px] text-[#8a909e] mt-0.5">
          Project specification, repository intake, and day-1 readiness.
        </p>
      </div>

      {(errorMsg || form.issueError) && (
        <div className="aeo-panel border-red-500/40 bg-red-950/20 px-4 py-2.5 text-[12px] text-red-300">
          {errorMsg || form.issueError}
        </div>
      )}

      {(health?.projects_count ?? 1) === 0 && (
        <div className="aeo-panel px-4 py-3 flex flex-wrap items-center justify-between gap-3 border-[#2b3040]">
          <div className="text-[12px] text-[#e4e4e7]">
            <span className="font-mono-data uppercase text-[10.5px] text-[#8a909e] mr-2">First-Run Quickstart</span>
            1. Add Gemini / OpenAI key in <span className="font-mono-data text-[#f4f4f5]">Settings &amp; .env</span> → 2. Enter local repo path below (or import a GH issue) → 3. Inspect, Approve SHA-256 Plan Gate &amp; Execute.
          </div>
          <StatusPill label="Local-First Workbench" tone="neutral" />
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        <WorkspaceIntakePanel
          activeProject={activeProject}
          isNewDraftMode={isNewDraftMode}
          busy={busy}
          name={form.name}
          rootPath={form.rootPath}
          targetBranch={form.targetBranch}
          policy={form.policy}
          strategy={form.strategy}
          sandbox={form.sandbox}
          budgetStrategy={form.budgetStrategy}
          showAdvanced={form.showAdvanced}
          ghIssueRef={form.ghIssueRef}
          importingIssue={form.importingIssue}
          spec={form.spec}
          expandedSpec={form.expandedSpec}
          canSubmitNew={form.canSubmitNew}
          onNameChange={form.setName}
          onRootPathChange={form.setRootPath}
          onTargetBranchChange={form.setTargetBranch}
          onPolicyChange={form.setPolicy}
          onStrategyChange={form.setStrategy}
          onSandboxChange={form.setSandbox}
          onBudgetStrategyChange={form.setBudgetStrategy}
          onToggleAdvanced={() => form.setShowAdvanced((v) => !v)}
          onGhIssueRefChange={form.setGhIssueRef}
          onImportIssue={form.handleImportIssue}
          onSpecChange={form.setSpec}
          onToggleExpandedSpec={() => form.setExpandedSpec((v) => !v)}
          onCreateInspectAndPlan={onCreateInspectAndPlan}
          onInspectExisting={onInspectExisting}
          onGenerateExistingPlan={onGenerateExistingPlan}
        />

        <GroundTruthAndPreflight
          activeProject={activeProject}
          targetBranch={form.targetBranch}
          health={health}
          inspectResult={inspectResult}
        />
      </div>
    </div>
  );
}
