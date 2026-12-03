import { useEffect, useMemo, useRef, useState } from 'react';
import type { BudgetAdmissionPreviewResponse } from '../../budgetTypes';
import type { OrchestrationStreamEvent, ProjectSummary } from '../../types';

export interface StreamIoEntry {
  id: number;
  channel: string;
  text: string;
  timestamp: string;
  taskId: string;
}

export function useExecutionStream({
  activeProject,
  events,
  tasksMap,
  admissionPreview,
}: {
  activeProject: ProjectSummary | null;
  events: OrchestrationStreamEvent[];
  tasksMap: Record<string, Record<string, unknown>>;
  admissionPreview?: BudgetAdmissionPreviewResponse | null;
}) {
  const [viewMode, setViewMode] = useState<'split' | 'raw'>('split');
  const [autoScroll, setAutoScroll] = useState(true);
  const [showConfigPopover, setShowConfigPopover] = useState(false);
  const inputScrollRef = useRef<HTMLDivElement>(null);
  const outputScrollRef = useRef<HTMLDivElement>(null);

  const { inputEntries, outputEntries } = useMemo(() => {
    const inputs: StreamIoEntry[] = [];
    const outputs: StreamIoEntry[] = [];

    for (const ev of events) {
      const payload = (ev.payload || {}) as Record<string, unknown>;
      const dir = String(payload.io_direction || '').toLowerCase();
      const channel = String(payload.channel || ev.event_type || 'event');
      const text = typeof payload.text === 'string' ? payload.text : '';

      if (dir === 'input' && text) {
        inputs.push({ id: ev.event_id, channel, text, timestamp: ev.timestamp, taskId: ev.task_id });
      } else if (dir === 'output' && text) {
        outputs.push({ id: ev.event_id, channel, text, timestamp: ev.timestamp, taskId: ev.task_id });
      } else {
        const et = String(ev.event_type || '').toLowerCase();
        if (et === 'task_started' || et === 'model_routed') {
          inputs.push({
            id: ev.event_id,
            channel: et,
            text: JSON.stringify(payload, null, 2),
            timestamp: ev.timestamp,
            taskId: ev.task_id,
          });
        } else if (
          et === 'verification_completed' ||
          et === 'model_invocation_completed' ||
          et === 'task_completed' ||
          et === 'task_failed' ||
          et === 'budget_pivot' ||
          (et === 'runtime_event' && String(payload.event_type || '').toUpperCase() === 'AGENT_FAILED')
        ) {
          const isAgentErr = String(payload.event_type || '').toUpperCase() === 'AGENT_FAILED';
          const detObj = (payload.details || {}) as Record<string, unknown>;
          const isPivot = et === 'budget_pivot';
          outputs.push({
            id: ev.event_id,
            channel: isAgentErr ? 'stderr' : isPivot ? `budget:${String(payload.action || 'pivot').toLowerCase()}` : et,
            text: isAgentErr
              ? `${String(detObj.error_type || 'AgentError')}: ${String(detObj.error_message || '')}`
              : JSON.stringify(payload, null, 2),
            timestamp: ev.timestamp,
            taskId: ev.task_id,
          });
        }
      }
    }
    return { inputEntries: inputs, outputEntries: outputs };
  }, [events]);

  useEffect(() => {
    if (!autoScroll) return;
    if (inputScrollRef.current) {
      inputScrollRef.current.scrollTop = inputScrollRef.current.scrollHeight;
    }
    if (outputScrollRef.current) {
      outputScrollRef.current.scrollTop = outputScrollRef.current.scrollHeight;
    }
  }, [autoScroll, inputEntries.length, outputEntries.length]);

  const taskEntries = Object.entries(tasksMap || {});
  const runningTask =
    taskEntries.find(([, t]) => String(t.status).toUpperCase() === 'RUNNING') ||
    taskEntries.find(([, t]) => String(t.status).toUpperCase() === 'VERIFYING') ||
    taskEntries[0] ||
    null;

  const activeTaskId = runningTask ? runningTask[0] : '—';
  const activeTaskTitle = runningTask ? String(runningTask[1].title || '') : 'No task executing yet';
  const activeTaskStatus = runningTask ? String(runningTask[1].status || 'PENDING').toUpperCase() : 'PENDING';
  const activeWorktree =
    runningTask && runningTask[1].worktree_path ? String(runningTask[1].worktree_path) : 'Pending worktree allocation';
  const attemptCount = runningTask ? Number(runningTask[1].attempt_count || 0) : 0;

  const projMeta = activeProject?.metadata || {};
  const configuredStrategy = String(projMeta.execution_strategy || 'single');
  const configuredBudgetStrategy = String(projMeta.budget_strategy || 'downgrade_then_pivot');
  const configuredSandbox = String(projMeta.execution_sandbox || 'worktree_local');
  const deferredTasks = admissionPreview?.tasks?.filter((t) => t.budget_deferred) || [];

  const latestRouteEvent = [...events]
    .reverse()
    .find((ev) => String(ev.event_type || '').toLowerCase() === 'model_routed');
  const latestRoleEvent = [...events]
    .reverse()
    .find((ev) => ev.payload && typeof ev.payload === 'object' && 'role' in ev.payload);
  const activeModelLabel = latestRouteEvent
    ? `${String(latestRouteEvent.payload.provider || '')}/${String(latestRouteEvent.payload.model || '')}`
    : null;
  const activeRoleLabel = latestRoleEvent ? String(latestRoleEvent.payload.role || '') : null;

  return {
    viewMode,
    setViewMode,
    autoScroll,
    setAutoScroll,
    showConfigPopover,
    setShowConfigPopover,
    inputScrollRef,
    outputScrollRef,
    inputEntries,
    outputEntries,
    activeTaskId,
    activeTaskTitle,
    activeTaskStatus,
    activeWorktree,
    attemptCount,
    configuredStrategy,
    configuredBudgetStrategy,
    configuredSandbox,
    deferredTasksCount: deferredTasks.length,
    activeModelLabel,
    budgetDowngraded: Boolean(latestRouteEvent?.payload?.budget_downgraded),
    activeRoleLabel,
  };
}
