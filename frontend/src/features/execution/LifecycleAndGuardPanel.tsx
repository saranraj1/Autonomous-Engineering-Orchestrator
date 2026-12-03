import { Shield } from 'lucide-react';
import { PanelHeader, StatusPill, toneForStatus } from '../../components/ui';
import type { EconomicsSummary, ProjectSummary, RunState } from '../../types';

const LIFECYCLE_STEPS = [
  { key: 'PENDING', label: 'PENDING', desc: 'Task enqueued by approved plan gate.' },
  { key: 'READY', label: 'READY', desc: 'Dependencies satisfied; tools prepared.' },
  { key: 'CHECKPOINTED', label: 'CHECKPOINT_CAPTURED', desc: 'Baseline workspace snapshot recorded.' },
  { key: 'RUNNING', label: 'RUNNING', desc: 'Isolated worktree agent loop executing.' },
  { key: 'VERIFYING', label: 'VERIFYING', desc: 'Running independent verification subprocess.' },
  { key: 'READY_FOR_INTEGRATION', label: 'READY_FOR_INTEGRATION', desc: 'Passed verification; awaiting merge gate.' },
];

export function LifecycleAndGuardPanel({
  activeProject,
  activeTaskStatus,
  runState,
  economics,
}: {
  activeProject: ProjectSummary;
  activeTaskStatus: string;
  runState: RunState | null;
  economics: EconomicsSummary | null;
}) {
  const activeStepIdx = Math.max(
    0,
    LIFECYCLE_STEPS.findIndex((s) => s.key === activeTaskStatus || activeTaskStatus.includes(s.key))
  );

  return (
    <div className="xl:col-span-4 space-y-4">
      <section className="aeo-panel">
        <PanelHeader title="Lifecycle" subtitle="Active task state progression" />
        <div className="px-4 py-3.5 space-y-2.5">
          {LIFECYCLE_STEPS.map((st, idx) => {
            const isDone = idx < activeStepIdx || activeTaskStatus === 'COMPLETED' || activeTaskStatus === 'INTEGRATED';
            const isActive = idx === activeStepIdx && !(activeTaskStatus === 'COMPLETED' || activeTaskStatus === 'INTEGRATED');
            const hasNext = idx < LIFECYCLE_STEPS.length - 1;
            return (
              <div key={st.key} className="relative flex items-center gap-3">
                {hasNext && (
                  <span
                    aria-hidden="true"
                    className={`absolute left-[7px] top-4 h-3.5 w-[1px] ${isDone ? 'bg-[#525866]' : 'bg-[#1d2028]'}`}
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
                    isActive ? 'text-[#4ade80] font-semibold' : isDone ? 'text-[#e4e4e7]' : 'text-[#6e7585]'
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
  );
}
