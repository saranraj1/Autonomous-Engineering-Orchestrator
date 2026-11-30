import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowDownToLine, ChevronDown, Pause, Play, RotateCcw, Shield, SlidersHorizontal, Terminal, XCircle } from 'lucide-react';
import { EmptyNotice, PanelHeader, StatusPill, toneForStatus } from '../components/ui';
import type { BudgetAdmissionPreviewResponse } from '../budgetTypes';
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

const LIFECYCLE_STEPS = [
  { key: 'PENDING', label: 'PENDING', desc: 'Task enqueued by approved plan gate.' },
  { key: 'READY', label: 'READY', desc: 'Dependencies satisfied; tools prepared.' },
  { key: 'CHECKPOINTED', label: 'CHECKPOINT_CAPTURED', desc: 'Baseline workspace snapshot recorded.' },
  { key: 'RUNNING', label: 'RUNNING', desc: 'Isolated worktree agent loop executing.' },
  { key: 'VERIFYING', label: 'VERIFYING', desc: 'Running independent verification subprocess.' },
  { key: 'READY_FOR_INTEGRATION', label: 'READY_FOR_INTEGRATION', desc: 'Passed verification; awaiting merge gate.' },
];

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
  const [viewMode, setViewMode] = useState<'split' | 'raw'>('split');
  const [autoScroll, setAutoScroll] = useState(true);
  const [showConfigPopover, setShowConfigPopover] = useState(false);
  const inputScrollRef = useRef<HTMLDivElement>(null);
  const outputScrollRef = useRef<HTMLDivElement>(null);

  const { inputEntries, outputEntries } = useMemo(() => {
    const inputs: Array<{ id: number; channel: string; text: string; timestamp: string; taskId: string }> = [];
    const outputs: Array<{ id: number; channel: string; text: string; timestamp: string; taskId: string }> = [];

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

  if (!activeProject) {
    return (
      <EmptyNotice
        title="No Active Project"
        description="Select or create a project to monitor real-time agent tool calls and worktree execution."
      />
    );
  }

  const taskEntries = Object.entries(tasksMap || {});
  const runningTask =
    taskEntries.find(([, t]) => String(t.status).toUpperCase() === 'RUNNING') ||
    taskEntries.find(([, t]) => String(t.status).toUpperCase() === 'VERIFYING') ||
    taskEntries[0] ||
    null;

  const activeTaskId = runningTask ? runningTask[0] : '—';
  const activeTaskTitle = runningTask ? String(runningTask[1].title || '') : 'No task executing yet';
  const activeTaskStatus = runningTask ? String(runningTask[1].status || 'PENDING').toUpperCase() : 'PENDING';
  const activeWorktree = runningTask && runningTask[1].worktree_path ? String(runningTask[1].worktree_path) : 'Pending worktree allocation';
  const attemptCount = runningTask ? Number(runningTask[1].attempt_count || 0) : 0;

  const activeStepIdx = Math.max(
    0,
    LIFECYCLE_STEPS.findIndex((s) => s.key === activeTaskStatus || activeTaskStatus.includes(s.key))
  );

  const canStart = activeProject.graph_status === 'APPROVED' && !runState?.is_running;
  const canResume = activeProject.status === 'PAUSED' && !runState?.is_running;

  const projMeta = activeProject.metadata || {};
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

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">
            Live Execution
          </h1>
          <p className="text-[12.5px] text-[#8a909e] mt-0.5">
            Real-time agent execution stream, worktree patches, and verification output.
          </p>
        </div>

        <div className="relative flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowConfigPopover((v) => !v)}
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
                onClick={onPauseAfterTask}
                className="aeo-btn-secondary px-2.5 py-1.5 text-[11.5px] flex items-center gap-1.5 disabled:opacity-40"
              >
                <Pause className="w-3 h-3" />
                <span>{runState.pause_requested ? 'Pause Requested' : 'Pause'}</span>
              </button>
              <button
                type="button"
                disabled={runState.cancel_requested}
                onClick={onCancel}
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
              onClick={onExecute}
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
              onClick={onResume}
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

      {/* Calm 1-Line Telemetry Ribbon (replaces 9 stacked pills) */}
      <div className="aeo-panel px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-[12px]">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 font-mono-data min-w-0">
          <span className="font-semibold text-[#f4f4f5]">{activeTaskId}:</span>
          <span className="font-sans text-[#e4e4e7] truncate max-w-[280px]">{activeTaskTitle}</span>
          <span className="text-[#3f4554]">·</span>
          <span className="text-[#8a909e]">
            model:{' '}
            <span className="text-[#4ade80]">
              {activeModelLabel || 'auto'}
              {latestRouteEvent?.payload?.budget_downgraded ? ' (rescued)' : ''}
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
        {deferredTasks.length > 0 && (
          <span className="font-mono-data text-[11px] text-amber-300 shrink-0">
            {deferredTasks.length} deferred (low budget)
          </span>
        )}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        {/* Left / Main: Split Live Input & Output Stream */}
        <section className="aeo-panel xl:col-span-8">
          <PanelHeader
            icon={<Terminal className="w-4 h-4" />}
            title="Live Input / Output Console (Real-Time SSE)"
            subtitle="Live prompts, CLI commands & tool specs (left) paired with streamed model output, diffs & stdout/stderr (right)."
            right={
              <div className="flex flex-wrap items-center gap-2">
                <div className="inline-flex rounded-[5px] border border-[#242834] overflow-hidden">
                  <button
                    type="button"
                    onClick={() => setViewMode('split')}
                    className={`px-2 py-1 text-[11px] font-medium ${
                      viewMode === 'split' ? 'bg-[#1b1e28] text-[#f4f4f5]' : 'bg-[#07080a] text-[#8a909e]'
                    }`}
                  >
                    Split Live I/O
                  </button>
                  <button
                    type="button"
                    onClick={() => setViewMode('raw')}
                    className={`px-2 py-1 text-[11px] font-mono-data ${
                      viewMode === 'raw' ? 'bg-[#1b1e28] text-[#f4f4f5]' : 'bg-[#07080a] text-[#8a909e]'
                    }`}
                  >
                    Raw SSE JSON
                  </button>
                </div>
                <button
                  type="button"
                  onClick={() => setAutoScroll((v) => !v)}
                  className={`px-2 py-1 rounded-[5px] border text-[11px] inline-flex items-center gap-1 ${
                    autoScroll
                      ? 'border-[#22c55e]/35 bg-[#22c55e]/10 text-[#86efac]'
                      : 'border-[#242834] bg-[#07080a] text-[#8a909e]'
                  }`}
                >
                  <ArrowDownToLine className="w-3 h-3" />
                  <span>Follow</span>
                </button>
                <StatusPill label={runState?.is_running ? 'STREAMING LIVE' : 'IDLE'} tone={runState?.is_running ? 'info' : 'neutral'} dot />
              </div>
            }
          />

          {viewMode === 'split' ? (
            <div className="p-3 grid grid-cols-1 lg:grid-cols-2 gap-3">
              {/* LIVE INPUT STREAM */}
              <div className="border border-[#1d2028] rounded-[5px] bg-[#07080a] flex flex-col">
                <div className="px-3 py-2 border-b border-[#1d2028] flex items-center justify-between">
                  <span className="font-mono-data text-[11px] font-semibold tracking-wider text-[#93c5fd]">
                    LIVE INPUT STREAM (Prompts / Stdin / Commands)
                  </span>
                  <span className="px-1.5 py-0.5 rounded bg-[#13151d] border border-[#242834] font-mono-data text-[10px] text-[#93c5fd]">
                    {inputEntries.length}
                  </span>
                </div>
                <div ref={inputScrollRef} className="p-2.5 space-y-2 h-[440px] overflow-y-auto">
                  {inputEntries.length === 0 ? (
                    <div className="p-6 text-center text-[11.5px] text-[#7f8594]">
                      Waiting for prompt, tool input, or verification command...
                    </div>
                  ) : (
                    inputEntries.map((item) => (
                      <div key={item.id} className="rounded border border-[#1a1d26] bg-[#050507] p-2.5 space-y-1">
                        <div className="flex items-center justify-between gap-2 text-[10.5px] font-mono-data">
                          <span className="px-1.5 py-0.5 rounded bg-[#172554]/40 border border-[#3b82f6]/35 text-[#93c5fd] uppercase">
                            {item.channel}
                          </span>
                          <span className="text-[#7f8594]">{item.timestamp.slice(11, 19)} UTC</span>
                        </div>
                        <pre className="font-mono-data text-[11px] text-[#e4e4e7] whitespace-pre-wrap break-words m-0">
                          {item.text}
                        </pre>
                      </div>
                    ))
                  )}
                </div>
              </div>

              {/* LIVE OUTPUT STREAM */}
              <div className="border border-[#1d2028] rounded-[5px] bg-[#07080a] flex flex-col">
                <div className="px-3 py-2 border-b border-[#1d2028] flex items-center justify-between">
                  <span className="font-mono-data text-[11px] font-semibold tracking-wider text-[#86efac]">
                    LIVE OUTPUT STREAM (Model / Diffs / Stdout / Stderr)
                  </span>
                  <span className="px-1.5 py-0.5 rounded bg-[#13151d] border border-[#242834] font-mono-data text-[10px] text-[#86efac]">
                    {outputEntries.length}
                  </span>
                </div>
                <div ref={outputScrollRef} className="p-2.5 space-y-2 h-[440px] overflow-y-auto">
                  {outputEntries.length === 0 ? (
                    <div className="p-6 text-center text-[11.5px] text-[#7f8594]">
                      Waiting for live model tokens, file writes, or test output...
                    </div>
                  ) : (
                    outputEntries.map((item) => {
                      const isStderr = item.channel === 'stderr' || item.channel === 'task_failed';
                      const isDiff = item.channel === 'file_diff';
                      return (
                        <div key={item.id} className="rounded border border-[#1a1d26] bg-[#050507] p-2.5 space-y-1">
                          <div className="flex items-center justify-between gap-2 text-[10.5px] font-mono-data">
                            <span
                              className={`px-1.5 py-0.5 rounded border uppercase ${
                                isStderr
                                  ? 'bg-[#ef4444]/10 border-[#ef4444]/35 text-[#fca5a5]'
                                  : isDiff
                                    ? 'bg-[#22c55e]/10 border-[#22c55e]/35 text-[#86efac]'
                                    : 'bg-[#13151d] border-[#272b38] text-[#c4c7d0]'
                              }`}
                            >
                              {item.channel}
                            </span>
                            <span className="text-[#7f8594]">{item.timestamp.slice(11, 19)} UTC</span>
                          </div>
                          <pre
                            className={`font-mono-data text-[11px] whitespace-pre-wrap break-words m-0 ${
                              isStderr ? 'text-[#fca5a5]' : isDiff ? 'text-[#86efac]' : 'text-[#d4d4d8]'
                            }`}
                          >
                            {item.text}
                          </pre>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            </div>
          ) : (
            <div className="p-3 space-y-2 max-h-[500px] overflow-y-auto">
              {events.length === 0 ? (
                <div className="aeo-well p-6 text-center text-[12px] text-[#8a909e]">
                  No live SSE events emitted for this session yet. Start or resume plan execution to stream tool loops in real time.
                </div>
              ) : (
                events.map((ev) => (
                  <div key={ev.event_id} className="aeo-well p-3 space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="px-1.5 py-0.5 rounded bg-[#13151d] border border-[#242834] font-mono-data text-[10.5px] text-[#8a909e]">
                          #{ev.event_id}
                        </span>
                        <span className="font-mono-data text-[11.5px] font-semibold text-[#f4f4f5] truncate">
                          [{ev.event_type.toUpperCase()}] {ev.task_id || ev.project_id}
                        </span>
                      </div>
                      <span className="font-mono-data text-[10.5px] text-[#8a909e] shrink-0">
                        {ev.timestamp.slice(11, 19)} UTC
                      </span>
                    </div>
                    {Object.keys(ev.payload || {}).length > 0 && (
                      <pre className="p-2 rounded bg-[#050507] border border-[#161820] font-mono-data text-[11px] text-[#c4c7d0] overflow-x-auto whitespace-pre-wrap">
                        {JSON.stringify(ev.payload, null, 2)}
                      </pre>
                    )}
                  </div>
                ))
              )}
            </div>
          )}
        </section>

        {/* Right: Compact Lifecycle Dot Rail + Telemetry */}
        <div className="xl:col-span-4 space-y-4">
          <section className="aeo-panel">
            <PanelHeader title="Lifecycle" subtitle="Active task state progression" />
            <div className="px-4 py-3.5 space-y-2.5">
              {LIFECYCLE_STEPS.map((st, idx) => {
                const isDone = idx < activeStepIdx || (activeTaskStatus === 'COMPLETED' || activeTaskStatus === 'INTEGRATED');
                const isActive = idx === activeStepIdx && !(activeTaskStatus === 'COMPLETED' || activeTaskStatus === 'INTEGRATED');
                const hasNext = idx < LIFECYCLE_STEPS.length - 1;
                return (
                  <div key={st.key} className="relative flex items-center gap-3">
                    {hasNext && (
                      <span
                        aria-hidden="true"
                        className={`absolute left-[7px] top-4 h-3.5 w-[1px] ${
                          isDone ? 'bg-[#525866]' : 'bg-[#1d2028]'
                        }`}
                      />
                    )}
                    <span
                      className={`w-3.5 h-3.5 rounded-full border flex items-center justify-center text-[9px] shrink-0 ${
                        isDone
                          ? 'bg-[#e4e4e7] border-[#e4e4e7] text-[#09090b]'
                          : isActive
                            ? 'bg-[#071f13] border-[#22c55e] text-[#4ade80]'
                            : 'bg-[#07080a] border-[#262a35] text-transparent'
                      }`}
                    >
                      {isDone ? '✓' : isActive ? '•' : ''}
                    </span>
                    <span
                      title={st.desc}
                      className={`font-mono-data text-[11px] tracking-wide ${
                        isActive
                          ? 'text-[#4ade80] font-semibold'
                          : isDone
                            ? 'text-[#e4e4e7]'
                            : 'text-[#6e7585]'
                      }`}
                    >
                      {st.label}
                    </span>
                  </div>
                );
              })}
            </div>
          </section>

          <section className="aeo-panel">
            <PanelHeader
              icon={<Shield className="w-4 h-4" />}
              title="Live Subprocess & Budget Guard"
              subtitle="Execution isolation, resource guardrails, and cost usage."
            />
            <div className="divide-y divide-[#171920]">
              {[
                {
                  k: 'Run Mode / Status',
                  v: (
                    <StatusPill
                      label={runState?.is_running ? 'ACTIVE' : runState?.terminal_status || activeProject.status}
                      tone={toneForStatus(runState?.is_running ? 'RUNNING' : runState?.terminal_status || activeProject.status)}
                    />
                  ),
                },
                { k: 'Prompt Tokens', v: (economics?.total_input_tokens ?? 0).toLocaleString() },
                { k: 'Completion Tokens', v: (economics?.total_output_tokens ?? 0).toLocaleString() },
                { k: 'Committed Reservations', v: String(economics?.reservations_by_status?.COMMITTED ?? 0) },
                { k: 'Pending Reservations', v: String(economics?.reservations_by_status?.PENDING ?? 0) },
                { k: 'Subprocess Confinement', v: 'Windows Job Object / Sanitized Git Env' },
              ].map((row) => (
                <div key={row.k} className="px-4 py-2.5 flex items-center justify-between gap-3 text-[12px]">
                  <span className="text-[#8a909e]">{row.k}</span>
                  <span className="font-mono-data text-[#f4f4f5]">{row.v}</span>
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
