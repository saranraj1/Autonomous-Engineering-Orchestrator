import { EmptyNotice } from '../components/ui';
import type { BudgetAdmissionPreviewResponse } from '../budgetTypes';
import { ExecutionHeaderAndRibbon } from '../features/execution/ExecutionHeaderAndRibbon';
import { LifecycleAndGuardPanel } from '../features/execution/LifecycleAndGuardPanel';
import { LiveIoConsole } from '../features/execution/LiveIoConsole';
import { useExecutionStream } from '../features/execution/useExecutionStream';
import type { EconomicsSummary, OrchestrationStreamEvent, ProjectSummary, RunState } from '../types';

interface ExecutionViewProps {
  activeProject: ProjectSummary | null;
  runState: RunState | null;
  events: OrchestrationStreamEvent[];
  tasksMap: Record<string, Record<string, unknown>>;
  economics: EconomicsSummary | null;
  admissionPreview?: BudgetAdmissionPreviewResponse | null;
  busy: string | null;
  onExecute: () => Promise<void>;
  onResume: () => Promise<void>;
  onPauseAfterTask: () => Promise<void>;
  onCancel: () => Promise<void>;
}

export function ExecutionView({
  activeProject,
  runState,
  events,
  tasksMap,
  economics,
  admissionPreview,
  busy,
  onExecute,
  onResume,
  onPauseAfterTask,
  onCancel,
}: ExecutionViewProps) {
  const ex = useExecutionStream({ activeProject, events, tasksMap, admissionPreview });

  if (!activeProject) {
    return (
      <EmptyNotice
        title="No Active Project"
        description="Select or create a project to monitor real-time agent tool calls and worktree execution."
      />
    );
  }

  return (
    <div className="space-y-4">
      <ExecutionHeaderAndRibbon
        activeProject={activeProject}
        runState={runState}
        busy={busy}
        showConfigPopover={ex.showConfigPopover}
        onToggleConfigPopover={() => ex.setShowConfigPopover((v) => !v)}
        onExecute={onExecute}
        onResume={onResume}
        onPauseAfterTask={onPauseAfterTask}
        onCancel={onCancel}
        activeTaskId={ex.activeTaskId}
        activeTaskTitle={ex.activeTaskTitle}
        activeModelLabel={ex.activeModelLabel}
        budgetDowngraded={ex.budgetDowngraded}
        configuredStrategy={ex.configuredStrategy}
        configuredBudgetStrategy={ex.configuredBudgetStrategy}
        configuredSandbox={ex.configuredSandbox}
        attemptCount={ex.attemptCount}
        activeRoleLabel={ex.activeRoleLabel}
        activeWorktree={ex.activeWorktree}
        deferredTasksCount={ex.deferredTasksCount}
      />

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        <LiveIoConsole
          viewMode={ex.viewMode}
          autoScroll={ex.autoScroll}
          runState={runState}
          events={events}
          inputEntries={ex.inputEntries}
          outputEntries={ex.outputEntries}
          inputScrollRef={ex.inputScrollRef}
          outputScrollRef={ex.outputScrollRef}
          onViewModeChange={ex.setViewMode}
          onToggleAutoScroll={() => ex.setAutoScroll((v) => !v)}
        />

        <LifecycleAndGuardPanel
          activeProject={activeProject}
          activeTaskStatus={ex.activeTaskStatus}
          runState={runState}
          economics={economics}
        />
      </div>
    </div>
  );
}
