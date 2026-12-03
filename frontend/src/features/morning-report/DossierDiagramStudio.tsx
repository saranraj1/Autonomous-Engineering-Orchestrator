import { Activity, CheckCircle2, GitMerge, Layers, ShieldCheck, Terminal } from 'lucide-react';
import { CopyButton, PanelHeader, StatusPill, toneForStatus } from '../../components/ui';
import { MermaidDiagram } from '../../components/MermaidDiagram';
import type { MorningDossierPayload, WorkbenchRoute } from '../../types';
import { ConvergenceCostChart } from './ConvergenceCostChart';
import { InteractiveDagSvg } from './InteractiveDagSvg';
import type { DiagramTab, MermaidDiagramKey } from './useMorningReport';

export function DossierDiagramStudio({
  dossier,
  diagramTab,
  onDiagramTabChange,
  mermaidKey,
  onMermaidKeyChange,
  selectedTaskId,
  onSelectTask,
  signOffState,
  onToggleChecklist,
  busy,
  onIntegrateAll,
  onNavigate,
}: {
  dossier: MorningDossierPayload;
  diagramTab: DiagramTab;
  onDiagramTabChange: (t: DiagramTab) => void;
  mermaidKey: MermaidDiagramKey;
  onMermaidKeyChange: (k: MermaidDiagramKey) => void;
  selectedTaskId: string | null;
  onSelectTask: (tid: string) => void;
  signOffState: Record<string, boolean>;
  onToggleChecklist: (id: string) => void;
  busy: string | null;
  onIntegrateAll?: () => Promise<void>;
  onNavigate: (r: WorkbenchRoute) => void;
}) {
  const readyForIntegCount = dossier.tasks.filter((t) => t.status === 'READY_FOR_INTEGRATION').length;
  const completedSignOffs = dossier.review_checklist.filter((c) => Boolean(signOffState[c.id])).length;

  return (
    <div id="dossier-summary" className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
      <section className="aeo-panel xl:col-span-8 overflow-hidden">
        <PanelHeader
          icon={<Layers className="w-4 h-4 text-[#38bdf8]" />}
          title="Visual Architecture, Execution DAG & Repair Telemetry"
          subtitle="Click any DAG node to inspect its code diffs, test proof, and repair trace."
          right={
            <div className="flex flex-wrap gap-1">
              {(
                [
                  { id: 'dag', label: 'Architecture DAG' },
                  { id: 'convergence', label: 'Attempts & Cost' },
                  { id: 'sequence', label: 'Repair Sequence' },
                  { id: 'mermaid', label: 'Mermaid Source' },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => onDiagramTabChange(tab.id)}
                  className={`px-2.5 py-1 rounded text-[11px] font-medium transition-colors cursor-pointer ${
                    diagramTab === tab.id
                      ? 'bg-[#1a2232] text-[#7dd3fc] border border-[#2b4263]'
                      : 'text-[#9ca3af] hover:text-[#f4f4f5] border border-transparent'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          }
        />

        <div className="p-3.5">
          {diagramTab === 'dag' && (
            <div className="space-y-2.5">
              <InteractiveDagSvg
                tasks={dossier.tasks}
                edges={dossier.graph.edges}
                selectedTaskId={selectedTaskId}
                onSelectTask={onSelectTask}
              />
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#9ca3af]">
                <div className="flex items-center gap-4">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-sm bg-[#22c55e]" /> First-Pass Verified
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-sm bg-[#f59e0b]" /> Self-Repaired &amp; Verified
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-sm bg-[#ef4444]" /> Failed / Conflict
                  </span>
                </div>
                <span className="font-mono-data text-[#7dd3fc]">Click a node to jump to diff card</span>
              </div>
            </div>
          )}

          {diagramTab === 'convergence' && <ConvergenceCostChart tasks={dossier.tasks} />}

          {diagramTab === 'sequence' && (
            <div className="space-y-2.5 max-h-[380px] overflow-y-auto pr-1">
              {dossier.tasks.map((t) => (
                <div key={`seq-${t.task_id}`} className="aeo-well p-3 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono-data text-[12px] font-semibold text-[#7dd3fc]">{t.task_id}</span>
                      <span className="text-[12.5px] font-medium text-[#f4f4f5]">{t.title}</span>
                    </div>
                    <StatusPill
                      label={t.was_repaired ? `${t.attempt_count}x → REPAIRED` : `${t.attempt_count}x → ${t.status}`}
                      tone={t.status === 'FAILED' ? 'danger' : t.was_repaired ? 'warning' : 'success'}
                    />
                  </div>
                  <div className="pl-3 border-l-2 border-[#232938] space-y-1.5 text-[11.5px]">
                    {t.failures.length > 0 ? (
                      t.failures.map((f, idx) => {
                        const diag = (f.diagnostic || {}) as Record<string, unknown>;
                        return (
                          <div key={idx} className="flex flex-wrap items-start gap-2 text-[#cbd5e1]">
                            <span className="font-mono-data text-[10.5px] text-[#fbbf24]">
                              Attempt {String(f.attempt_number || idx + 1)} FAIL:
                            </span>
                            <span className="font-mono-data text-[#fca5a5]">{String(diag.error_type || 'Error')}</span>
                            <span className="text-[#9ca3af] truncate max-w-[460px]">
                              {String(diag.error_message || '')}
                            </span>
                            <StatusPill
                              label={String(f.remediation_status || 'PENDING')}
                              tone={toneForStatus(String(f.remediation_status || ''))}
                            />
                          </div>
                        );
                      })
                    ) : (
                      <div className="text-[#4ade80] font-mono-data text-[11px]">
                        Passed verification on initial pass ({t.verification_commands[0] || 'pytest'}).
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          {diagramTab === 'mermaid' && (
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex gap-1.5">
                  {(
                    [
                      { k: 'dag_mermaid', label: 'Execution DAG Flowchart' },
                      { k: 'repair_sequence_mermaid', label: 'Repair SequenceDiagram' },
                      { k: 'cost_chart_mermaid', label: 'Attempts XY Chart' },
                    ] as const
                  ).map((opt) => (
                    <button
                      key={opt.k}
                      type="button"
                      onClick={() => onMermaidKeyChange(opt.k)}
                      className={`px-2 py-1 rounded text-[11px] font-mono-data cursor-pointer ${
                        mermaidKey === opt.k
                          ? 'bg-[#1a2232] text-[#7dd3fc] border border-[#2b4263]'
                          : 'bg-[#0a0c12] text-[#9ca3af] border border-[#1d2028]'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
                <CopyButton value={dossier.diagrams[mermaidKey]} label="Copy Mermaid diagram" />
              </div>
              <MermaidDiagram code={dossier.diagrams[mermaidKey]} />
            </div>
          )}
        </div>
      </section>

      <div className="xl:col-span-4 space-y-4">
        <section className="aeo-panel overflow-hidden">
          <PanelHeader
            icon={<Activity className="w-4 h-4 text-[#4ade80]" />}
            title="Overnight Executive TL;DR"
            subtitle="Verified conclusions synthesized from run telemetry."
          />
          <ul className="p-3.5 space-y-2 text-[12.5px] text-[#e4e4e7] leading-relaxed">
            {dossier.tldr_points.map((pt, idx) => (
              <li key={idx} className="flex items-start gap-2">
                <CheckCircle2 className="w-3.5 h-3.5 text-[#22c55e] shrink-0 mt-1" />
                <span>{pt}</span>
              </li>
            ))}
          </ul>
        </section>

        <section id="dossier-checklist" className="aeo-panel overflow-hidden">
          <PanelHeader
            icon={<ShieldCheck className="w-4 h-4 text-[#7dd3fc]" />}
            title="Human Review & Sign-Off Checklist"
            subtitle={`${completedSignOffs} / ${dossier.review_checklist.length} gates verified & signed off`}
          />
          <div className="p-3.5 space-y-2">
            {dossier.review_checklist.map((chk) => (
              <label
                key={chk.id}
                className="flex items-start gap-2.5 p-2 rounded border border-[#1a1d26] bg-[#0a0c11] hover:border-[#2a3142] cursor-pointer"
              >
                <input
                  type="checkbox"
                  checked={Boolean(signOffState[chk.id])}
                  onChange={() => onToggleChecklist(chk.id)}
                  className="mt-0.5 accent-[#22c55e] cursor-pointer"
                />
                <div className="min-w-0 flex-1">
                  <div className="text-[12px] font-medium text-[#f4f4f5]">{chk.label}</div>
                  <div className="font-mono-data text-[10.5px] text-[#8a909e]">{chk.detail}</div>
                </div>
              </label>
            ))}

            <div className="pt-2 flex flex-wrap gap-2">
              {readyForIntegCount > 0 && onIntegrateAll ? (
                <button
                  type="button"
                  disabled={Boolean(busy)}
                  onClick={onIntegrateAll}
                  className="aeo-btn-primary w-full py-2 px-3 text-[12px] inline-flex items-center justify-center gap-1.5 cursor-pointer"
                >
                  <GitMerge className="w-3.5 h-3.5" />
                  <span>Approve &amp; Integrate {readyForIntegCount} Ready Branch(es) to {dossier.project.target_branch}</span>
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => onNavigate('execution')}
                  className="aeo-btn-secondary w-full py-2 px-3 text-[12px] inline-flex items-center justify-center gap-1.5 cursor-pointer"
                >
                  <Terminal className="w-3.5 h-3.5" />
                  <span>Open Split Live Input/Output Console</span>
                </button>
              )}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
