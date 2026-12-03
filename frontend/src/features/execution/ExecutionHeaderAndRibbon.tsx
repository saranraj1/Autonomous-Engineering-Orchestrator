import { ChevronDown, Pause, Play, RotateCcw, SlidersHorizontal, XCircle } from 'lucide-react';
import type { ProjectSummary, RunState } from '../../types';

export function ExecutionHeaderAndRibbon({
  activeProject,
  runState,
  busy,
  showConfigPopover,
  onToggleConfigPopover,
  onExecute,
  onResume,
  onPauseAfterTask,
  onCancel,
  activeTaskId,
  activeTaskTitle,
  activeModelLabel,
  budgetDowngraded,
  configuredStrategy,
  configuredBudgetStrategy,
  configuredSandbox,
  attemptCount,
  activeRoleLabel,
  activeWorktree,
  deferredTasksCount,
}: {
  activeProject: ProjectSummary;
  runState: RunState | null;
  busy: string | null;
  showConfigPopover: boolean;
  onToggleConfigPopover: () => void;
  onExecute: () => Promise<void>;
  onResume: () => Promise<void>;
  onPauseAfterTask: () => Promise<void>;
  onCancel: () => Promise<void>;
  activeTaskId: string;
  activeTaskTitle: string;
  activeModelLabel: string | null;
  budgetDowngraded: boolean;
  configuredStrategy: string;
  configuredBudgetStrategy: string;
  configuredSandbox: string;
  attemptCount: number;
  activeRoleLabel: string | null;
  activeWorktree: string;
  deferredTasksCount: number;
}) {
  const canStart = activeProject.graph_status === 'APPROVED' && !runState?.is_running;
  const canResume = activeProject.status === 'PAUSED' && !runState?.is_running;

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">Live Execution</h1>
          <p className="text-[12.5px] text-[#8a909e] mt-0.5">
            Real-time agent execution stream, worktree patches, and verification output.
          </p>
        </div>

        <div className="relative flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onToggleConfigPopover}
            className="aeo-btn-secondary px-2.5 py-1.5 text-[11.5px] inline-flex items-center gap-1.5"
          >
            <SlidersHorizontal className="w-3.5 h-3.5 text-[#8a909e]" />
            <span>Runtime Config</span>
            <ChevronDown className={`w-3.5 h-3.5 text-[#8a909e] transition-transform ${showConfigPopover ? 'rotate-180' : ''}`} />
          </button>
          {runState?.is_running && (
            <>
              <button
                type="button"
                disabled={runState.pause_requested}
                onClick={() => void onPauseAfterTask()}
                className="aeo-btn-secondary px-2.5 py-1.5 text-[11.5px] flex items-center gap-1.5 disabled:opacity-40"
              >
                <Pause className="w-3 h-3" />
                <span>{runState.pause_requested ? 'Pause Requested' : 'Pause'}</span>
              </button>
              <button
                type="button"
                disabled={runState.cancel_requested}
                onClick={() => void onCancel()}
                className="aeo-btn-danger px-2.5 py-1.5 text-[11.5px] flex items-center gap-1.5 disabled:opacity-40"
              >
                <XCircle className="w-3 h-3" />
                <span>{runState.cancel_requested ? 'Cancelling...' : 'Cancel'}</span>
              </button>
            </>
          )}
          {canStart && (
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => void onExecute()}
              className="aeo-btn-primary px-3.5 py-1.5 text-[12px] flex items-center gap-1.5"
            >
              <Play className="w-3.5 h-3.5" />
              <span>Execute Approved Plan</span>
            </button>
          )}
          {canResume && (
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => void onResume()}
              className="aeo-btn-primary px-3.5 py-1.5 text-[12px] flex items-center gap-1.5"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Resume Execution</span>
            </button>
          )}

          {showConfigPopover && (
            <div className="absolute right-0 top-full mt-2 w-[340px] rounded-[6px] border border-[#272b38] bg-[#0a0b0e] shadow-2xl p-3 z-40 space-y-2 text-[11.5px]">
              <div className="font-mono-data text-[10px] uppercase tracking-wider text-[#7f8594] pb-1 border-b border-[#161922]">
                Runtime Configuration &amp; Guardrails
              </div>
              <div className="grid grid-cols-2 gap-x-3 gap-y-1.5 font-mono-data">
                <span className="text-[#8a909e]">Strategy</span>
                <span className="text-[#f4f4f5] text-right">{configuredStrategy}</span>
                <span className="text-[#8a909e]">Budget Mode</span>
                <span className="text-[#7dd3fc] text-right">{configuredBudgetStrategy}</span>
                <span className="text-[#8a909e]">Sandbox</span>
                <span className="text-[#f4f4f5] text-right">{configuredSandbox}</span>
                <span className="text-[#8a909e]">Attempt</span>
                <span className="text-[#f4f4f5] text-right">{attemptCount}</span>
                <span className="text-[#8a909e]">Role</span>
                <span className="text-[#f4f4f5] text-right">{activeRoleLabel || 'Single'}</span>
                <span className="text-[#8a909e]">Worktree</span>
                <span className="text-[#c4c7d0] text-right truncate" title={activeWorktree}>{activeWorktree}</span>
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="aeo-panel px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-[12px]">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 font-mono-data min-w-0">
          <span className="font-semibold text-[#f4f4f5]">{activeTaskId}:</span>
          <span className="font-sans text-[#e4e4e7] truncate max-w-[280px]">{activeTaskTitle}</span>
          <span className="text-[#3f4554]">·</span>
          <span className="text-[#8a909e]">
            model:{' '}
            <span className="text-[#4ade80]">
              {activeModelLabel || 'auto'}
              {budgetDowngraded ? ' (rescued)' : ''}
            </span>
          </span>
          <span className="text-[#3f4554]">·</span>
          <span className="text-[#8a909e]">
            strategy: <span className="text-[#c4c7d0]">{configuredStrategy}</span>
          </span>
          <span className="text-[#3f4554]">·</span>
          <span className="text-[#8a909e]">
            budget: <span className="text-[#7dd3fc]">{configuredBudgetStrategy}</span>
          </span>
          <span className="text-[#3f4554]">·</span>
          <span className="text-[#8a909e]">
            elapsed: <span className="text-[#c4c7d0]">{(runState?.elapsed_seconds ?? 0).toFixed(1)}s</span>
          </span>
        </div>
        {deferredTasksCount > 0 && (
          <span className="font-mono-data text-[11px] text-amber-300 shrink-0">
            {deferredTasksCount} deferred (low budget)
          </span>
        )}
      </div>
    </>
  );
}
