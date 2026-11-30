import { useEffect, useState } from 'react';
import { Code2, Info, RotateCcw, ShieldAlert, Terminal, Wrench } from 'lucide-react';
import { EmptyNotice, PanelHeader, StatusPill, toneForStatus } from '../components/ui';
import type { FailureRecordItem, ProjectSummary } from '../types';

interface DiagnosticsViewProps {
  activeProject: ProjectSummary | null;
  failures: FailureRecordItem[];
  onRetryTask?: (taskId: string, hint: string, overrideCmd: string) => Promise<void>;
}

export function DiagnosticsView({ activeProject, failures, onRetryTask }: DiagnosticsViewProps) {
  const [selectedId, setSelectedId] = useState<string>('');
  const [retryHint, setRetryHint] = useState('');
  const [overrideCmd, setOverrideCmd] = useState('');
  const [retrying, setRetrying] = useState(false);
  const [retryFeedback, setRetryFeedback] = useState<string | null>(null);
  const [retryErr, setRetryErr] = useState<string | null>(null);

  useEffect(() => {
    if (failures.length > 0 && !failures.some((f) => f.id === selectedId)) {
      setSelectedId(failures[0].id);
    }
  }, [failures, selectedId]);

  if (!activeProject) {
    return (
      <EmptyNotice
        title="No Project Selected"
        description="Select a workspace to inspect structured failure records and INT-5 bounded diagnostic repairs."
      />
    );
  }

  const current = failures.find((f) => f.id === selectedId) || failures[0] || null;
  const repairedCount = failures.filter((f) => f.remediation_status?.toUpperCase().includes('REPAIRED')).length;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">
          Diagnostics & Repairs — INT-5 Repair Timeline
        </h1>
        <p className="text-[12.5px] text-[#8a909e] mt-0.5">
          Analyze failures, inspect redacted tracebacks, and audit bounded INT-5 repairs with verification.
        </p>
      </div>

      {/* 4 Summary Metric Cards */}
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-3">
        <div className="aeo-panel px-4 py-3">
          <div className="text-[11px] text-[#8a909e]">Total Task Failures</div>
          <div className="font-mono-data text-[20px] font-semibold text-[#f4f4f5] mt-1">{failures.length}</div>
        </div>
        <div className="aeo-panel px-4 py-3">
          <div className="text-[11px] text-[#8a909e]">Latest Failure Class</div>
          <div className="font-mono-data text-[13px] font-semibold text-[#e4e4e7] mt-2 truncate">
            {current?.failure_class || 'NONE'}
          </div>
        </div>
        <div className="aeo-panel px-4 py-3">
          <div className="text-[11px] text-[#8a909e]">INT-5 Attempt #</div>
          <div className="font-mono-data text-[16px] font-semibold text-[#f4f4f5] mt-1.5">
            {current ? `Attempt ${current.attempt_number}` : '0 / 1 Max'}
          </div>
        </div>
        <div className="aeo-panel px-4 py-3">
          <div className="text-[11px] text-[#8a909e]">Remediation Outcome</div>
          <div className="mt-1.5">
            <StatusPill
              label={current ? current.remediation_status : `Clean (${repairedCount} repaired)`}
              tone={current ? toneForStatus(current.remediation_status) : 'success'}
            />
          </div>
        </div>
      </div>

      {!current ? (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
          <div className="xl:col-span-8">
            <EmptyNotice
              title="Zero Task Failures Recorded"
              description="This project has encountered no execution or verification failures in the active graph version."
            />
          </div>
          <section className="aeo-panel xl:col-span-4 p-4 space-y-2.5">
            <div className="flex items-center gap-2 text-[13px] font-semibold text-[#f4f4f5]">
              <Info className="w-4 h-4 text-[#8a909e]" />
              <span>Non-Repairable Escalation Rule</span>
            </div>
            <div className="aeo-well px-3 py-2 font-mono-data text-[11.5px] text-[#f87171]">
              CLASS_C_SECURITY → Escalate Immediately, 0 Retries
            </div>
            <p className="text-[12px] text-[#8a909e]">
              Examples: auth bypass, secret leakage, path confinement breach, or policy violations never enter automated repair loops.
            </p>
          </section>
        </div>
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
          {/* Left: Structured Failure Ledger */}
          <div className="xl:col-span-5 space-y-4">
            <section className="aeo-panel">
              <PanelHeader
                icon={<Wrench className="w-4 h-4" />}
                title="Structured Failure Ledger"
                subtitle="Chronological failure records, diagnostics, and repair actions."
              />
              <div className="p-3 space-y-2.5">
                <div className="flex flex-wrap gap-1.5">
                  {failures.map((f, idx) => (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => setSelectedId(f.id)}
                      className={`px-2.5 py-1 rounded font-mono-data text-[11px] border ${
                        f.id === current.id
                          ? 'bg-[#141722] border-[#4b5263] text-[#f4f4f5]'
                          : 'bg-[#07080a] border-[#1d2028] text-[#8a909e]'
                      }`}
                    >
                      #{idx + 1} {f.task_id}
                    </button>
                  ))}
                </div>

                <div className="aeo-well divide-y divide-[#161922]">
                  {[
                    { k: 'Task ID', v: current.task_id },
                    { k: 'Failure Class', v: current.failure_class },
                    { k: 'Error Type', v: current.diagnostic?.error_type || 'UnknownError' },
                    { k: 'Failed Test / Command', v: current.diagnostic?.failed_test_name || current.diagnostic?.command || '—' },
                    { k: 'Suspect Files', v: (current.diagnostic?.suspect_files || []).join(', ') || '—' },
                    { k: 'Confidence', v: (current.diagnostic?.confidence || 'N/A').toUpperCase() },
                    {
                      k: 'Remediation Status',
                      v: <StatusPill label={current.remediation_status} tone={toneForStatus(current.remediation_status)} />,
                    },
                  ].map((r) => (
                    <div key={r.k} className="px-3 py-2 flex items-center justify-between gap-2 text-[12px]">
                      <span className="text-[#8a909e]">{r.k}</span>
                      <span className="font-mono-data text-[#f4f4f5] text-right">{r.v}</span>
                    </div>
                  ))}
                </div>
              </div>
            </section>

            <section className="aeo-panel p-4 space-y-2">
              <div className="flex items-center gap-2 text-[13px] font-semibold text-[#f4f4f5]">
                <ShieldAlert className="w-4 h-4 text-[#f87171]" />
                <span>Non-Repairable Escalation Rule (Reference)</span>
              </div>
              <div className="aeo-well px-3 py-2 font-mono-data text-[11.5px] text-[#fca5a5]">
                CLASS_C_SECURITY → Escalate Immediately, 0 Retries
              </div>
              <p className="text-[12px] text-[#8a909e]">
                Auth bypass, secret leakage, confinement breaches, or constitutional violations fail closed immediately.
              </p>
            </section>
          </div>

          {/* Right: Redacted Traceback + Repair Patch */}
          <div className="xl:col-span-7 space-y-4">
            <section className="aeo-panel">
              <PanelHeader
                icon={<Terminal className="w-4 h-4" />}
                title={`Captured Failure Output (${current.task_id})`}
                subtitle={current.diagnostic?.error_message || 'Failure output sanitized via SecretRedactor.'}
                right={<StatusPill label="Secrets: REDACTED ✓" tone="success" />}
              />
              <div className="p-3">
                <pre className="aeo-well p-3 max-h-[250px] overflow-auto font-mono-data text-[11.5px] leading-[1.5] text-[#e4e4e7] whitespace-pre-wrap">
                  {current.diagnostic?.stack_trace || current.diagnostic?.error_message || 'No traceback recorded.'}
                </pre>
              </div>
            </section>

            <section className="aeo-panel">
              <PanelHeader
                icon={<Code2 className="w-4 h-4" />}
                title="INT-5 Bounded Diagnostic Repair Patch"
                subtitle={current.classification_reason || 'Minimal, targeted repair patch and re-verification output.'}
                right={<StatusPill label={current.remediation_status} tone={toneForStatus(current.remediation_status)} />}
              />
              <div className="p-3">
                <pre className="aeo-well p-3 max-h-[240px] overflow-auto font-mono-data text-[11.5px] leading-[1.5] text-[#d4d4d8] whitespace-pre-wrap">
                  {String(current.metadata?.repair_patch || 'No automated repair patch applied for this failure record.')}
                </pre>
              </div>
            </section>

            {onRetryTask && (
              <section className="aeo-panel">
                <PanelHeader
                  icon={<RotateCcw className="w-4 h-4" />}
                  title={`Inject Fix Hint & Retry Task (${current.task_id})`}
                  subtitle="Replay this single task inside its isolated worktree without re-running completed siblings."
                />
                <div className="p-4 space-y-2.5">
                  {retryFeedback && (
                    <div className="px-3 py-2 rounded bg-emerald-950/30 border border-emerald-500/40 text-[12px] text-emerald-300">
                      {retryFeedback}
                    </div>
                  )}
                  {retryErr && (
                    <div className="px-3 py-2 rounded bg-red-950/30 border border-red-500/40 text-[12px] text-red-300">
                      {retryErr}
                    </div>
                  )}
                  <textarea
                    rows={2}
                    value={retryHint}
                    onChange={(e) => setRetryHint(e.target.value)}
                    placeholder="Optional guidance hint (e.g. Import helper from src/utils.py instead of redeclaring it)..."
                    className="w-full px-3 py-2 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                  />
                  <div className="flex flex-wrap gap-2">
                    <input
                      value={overrideCmd}
                      onChange={(e) => setOverrideCmd(e.target.value)}
                      placeholder="Optional verification command override (e.g. pytest tests/test_auth.py -q)"
                      className="flex-1 min-w-[220px] px-3 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[11.5px] text-[#f4f4f5]"
                    />
                    <button
                      type="button"
                      disabled={retrying}
                      onClick={async () => {
                        setRetrying(true);
                        setRetryFeedback(null);
                        setRetryErr(null);
                        try {
                          await onRetryTask(current.task_id, retryHint.trim(), overrideCmd.trim());
                          setRetryFeedback(`Retried task '${current.task_id}' cleanly.`);
                        } catch (err) {
                          setRetryErr(err instanceof Error ? err.message : String(err));
                        } finally {
                          setRetrying(false);
                        }
                      }}
                      className="aeo-btn-primary px-4 py-1.5 text-[12px] inline-flex items-center gap-1.5"
                    >
                      <RotateCcw className={`w-3.5 h-3.5 ${retrying ? 'animate-spin' : ''}`} />
                      <span>{retrying ? 'Retrying...' : 'Retry Task with Hint'}</span>
                    </button>
                  </div>
                </div>
              </section>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
