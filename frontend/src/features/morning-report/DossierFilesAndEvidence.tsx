import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  Cpu,
  FileText,
  FolderGit2,
  GitBranch,
  Search,
  Terminal,
  Wrench,
} from 'lucide-react';
import { CopyButton, PanelHeader, StatusPill, toneForStatus } from '../../components/ui';
import type { DossierTaskCard, MorningDossierPayload, WorkbenchRoute } from '../../types';
import { DiffViewer } from './DiffViewer';
import type { TaskFilter } from './useMorningReport';

export function DossierFilesAndEvidence({
  dossier,
  filteredTasks,
  taskFilter,
  onTaskFilterChange,
  searchQuery,
  onSearchQueryChange,
  selectedTaskId,
  expandedTasks,
  onToggleTaskExpanded,
  onSelectAndScrollTask,
  onNavigate,
}: {
  dossier: MorningDossierPayload;
  filteredTasks: DossierTaskCard[];
  taskFilter: TaskFilter;
  onTaskFilterChange: (f: TaskFilter) => void;
  searchQuery: string;
  onSearchQueryChange: (q: string) => void;
  selectedTaskId: string | null;
  expandedTasks: Record<string, boolean>;
  onToggleTaskExpanded: (tid: string) => void;
  onSelectAndScrollTask: (tid: string) => void;
  onNavigate: (r: WorkbenchRoute) => void;
}) {
  const m = dossier.metrics;

  return (
    <>
      <section id="dossier-files" className="aeo-panel overflow-hidden">
        <PanelHeader
          icon={<FolderGit2 className="w-4 h-4 text-[#7dd3fc]" />}
          title="Repository Changed Files Inventory"
          subtitle={`${dossier.files_inventory.length} unique file(s) added or modified across task commits & worktrees.`}
          right={
            <button
              type="button"
              onClick={() => onNavigate('diffs')}
              className="aeo-btn-secondary px-2.5 py-1 text-[11px] inline-flex items-center gap-1.5 cursor-pointer"
            >
              <GitBranch className="w-3 h-3" />
              <span>Open Worktree Diffs</span>
            </button>
          }
        />
        <div className="overflow-x-auto max-h-60">
          <table className="w-full text-left text-[12px]">
            <thead className="bg-[#07080a] border-b border-[#1d2028] font-mono-data text-[10.5px] uppercase text-[#8a909e] sticky top-0">
              <tr>
                <th className="px-3.5 py-2">File Path</th>
                <th className="px-3.5 py-2">Touched By Tasks</th>
                <th className="px-3.5 py-2">Final State</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#161922]">
              {dossier.files_inventory.length > 0 ? (
                dossier.files_inventory.map((fitem) => (
                  <tr key={fitem.path} className="hover:bg-[#0d1017]">
                    <td className="px-3.5 py-2 font-mono-data text-[#e4e4e7]">{fitem.path}</td>
                    <td className="px-3.5 py-2">
                      <div className="flex flex-wrap gap-1.5">
                        {fitem.tasks.map((tid) => (
                          <button
                            key={tid}
                            type="button"
                            onClick={() => onSelectAndScrollTask(tid)}
                            className="px-1.5 py-0.5 rounded bg-[#0c1824] border border-[#1e3a5f] font-mono-data text-[10.5px] text-[#7dd3fc] hover:bg-[#132538] cursor-pointer"
                          >
                            {tid}
                          </button>
                        ))}
                      </div>
                    </td>
                    <td className="px-3.5 py-2">
                      <StatusPill label={fitem.status} tone={toneForStatus(fitem.status)} />
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={3} className="px-3.5 py-4 text-center text-[#8a909e]">
                    No changed workspace files detected in active branches or merge commits.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section id="dossier-diffs" className="aeo-panel overflow-hidden">
        <PanelHeader
          icon={<Code2 className="w-4 h-4 text-[#fbbf24]" />}
          title="Per-Task Human Review & Code Diff Deck"
          subtitle="Full acceptance criteria, verification stdout, self-repair forensics, and syntax-highlighted diffs."
          right={
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-[#6b7280] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => onSearchQueryChange(e.target.value)}
                  placeholder="Filter task or filename..."
                  className="pl-7 pr-2.5 py-1 rounded bg-[#07080b] border border-[#232836] text-[11.5px] text-[#e4e4e7] placeholder:text-[#6b7280] focus:outline-none focus:border-[#38bdf8]"
                />
              </div>
              <div className="flex gap-1">
                {(
                  [
                    { id: 'all', label: `All (${dossier.tasks.length})` },
                    { id: 'repaired', label: `Self-Repaired (${m.self_repaired_tasks})` },
                    { id: 'diffs', label: 'With Diffs' },
                    { id: 'failed', label: 'Has Failures' },
                  ] as const
                ).map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => onTaskFilterChange(f.id)}
                    className={`px-2 py-1 rounded text-[11px] font-mono-data cursor-pointer ${
                      taskFilter === f.id
                        ? 'bg-[#1a2232] text-[#7dd3fc] border border-[#2b4263]'
                        : 'text-[#9ca3af] hover:text-[#f4f4f5] border border-transparent'
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>
          }
        />

        <div className="p-3.5 space-y-3">
          {filteredTasks.map((t) => {
            const isOpen = Boolean(expandedTasks[t.task_id]);
            const isSelected = selectedTaskId === t.task_id;
            return (
              <article
                key={t.task_id}
                id={`dossier-task-${t.task_id}`}
                className={`rounded-md border transition-colors ${
                  isSelected
                    ? 'border-[#38bdf8]/60 bg-[#0b0e15]'
                    : 'border-[#1d2028] bg-[#080a0e]'
                }`}
              >
                <button
                  type="button"
                  onClick={() => onToggleTaskExpanded(t.task_id)}
                  className="w-full px-3.5 py-3 flex flex-wrap items-center justify-between gap-2 text-left hover:bg-[#0e121b] cursor-pointer"
                >
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    {isOpen ? (
                      <ChevronDown className="w-4 h-4 text-[#9ca3af]" />
                    ) : (
                      <ChevronRight className="w-4 h-4 text-[#9ca3af]" />
                    )}
                    <span className="font-mono-data text-[12px] font-semibold text-[#7dd3fc]">
                      {t.task_id}
                    </span>
                    <span className="text-[13.5px] font-medium text-[#f4f4f5]">{t.title}</span>
                    <StatusPill label={t.status} tone={toneForStatus(t.status)} />
                    {t.was_repaired && <StatusPill label="Self-Repaired" tone="warning" />}
                    <StatusPill
                      label={t.verification_passed ? 'VERIF PASS' : t.verification_status}
                      tone={t.verification_passed ? 'success' : 'danger'}
                    />
                  </div>

                  <div className="flex flex-wrap items-center gap-3 font-mono-data text-[11px] text-[#9ca3af]">
                    <span>{t.attempt_count}/{t.max_attempts} att</span>
                    <span>
                      <span className="text-[#4ade80]">+{t.insertions}</span> /{' '}
                      <span className="text-[#f87171]">-{t.deletions}</span>
                    </span>
                    <span>{t.changed_files.length} file(s)</span>
                    <span className="text-[#e4e4e7]">${t.cost_usd.toFixed(4)}</span>
                  </div>
                </button>

                {isOpen && (
                  <div className="px-4 pb-4 pt-2 border-t border-[#161922] space-y-3.5">
                    <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 text-[12px]">
                      <div className="lg:col-span-7 space-y-2">
                        {t.objective && (
                          <div>
                            <span className="font-mono-data text-[10.5px] uppercase text-[#8a909e]">Objective: </span>
                            <span className="text-[#e4e4e7]">{t.objective}</span>
                          </div>
                        )}
                        {t.description && (
                          <div className="text-[#b4bac6] leading-relaxed">{t.description}</div>
                        )}
                        {t.changed_files.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 pt-1">
                            {t.changed_files.map((fp) => (
                              <span
                                key={fp}
                                className="px-2 py-0.5 rounded bg-[#0c0f16] border border-[#242a3a] font-mono-data text-[11px] text-[#cbd5e1]"
                              >
                                {fp}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>

                      <div className="lg:col-span-5 aeo-well p-3 space-y-1.5 font-mono-data text-[11px]">
                        <div className="flex justify-between gap-2">
                          <span className="text-[#8a909e] inline-flex items-center gap-1">
                            <Cpu className="w-3 h-3" /> Model
                          </span>
                          <span className="text-[#e4e4e7]">{t.provider_used || 'n/a'} / {t.model_used || 'n/a'}</span>
                        </div>
                        <div className="flex justify-between gap-2">
                          <span className="text-[#8a909e]">Tokens</span>
                          <span className="text-[#7dd3fc]">
                            {t.input_tokens.toLocaleString()} in / {t.output_tokens.toLocaleString()} out
                          </span>
                        </div>
                        <div className="flex justify-between gap-2">
                          <span className="text-[#8a909e]">Branch / Commit</span>
                          <span className="text-[#c4c7d0]">
                            {t.worktree_branch || 'n/a'} {t.commit_sha ? `(${t.commit_sha.slice(0, 8)})` : ''}
                          </span>
                        </div>
                        <div className="flex justify-between gap-2">
                          <span className="text-[#8a909e]">Evidence Hash</span>
                          <span className="text-[#4ade80]">
                            {t.verification_evidence_hash ? t.verification_evidence_hash.slice(0, 12) : 'n/a'}
                          </span>
                        </div>
                      </div>
                    </div>

                    {t.acceptance_criteria.length > 0 && (
                      <div className="aeo-well p-3 space-y-1.5">
                        <div className="font-mono-data text-[10.5px] uppercase text-[#8a909e]">
                          Acceptance Criteria &amp; Verification Proof
                        </div>
                        <ul className="space-y-1 text-[12px] text-[#d1d5db]">
                          {t.acceptance_criteria.map((ac, idx) => (
                            <li key={idx} className="flex items-start gap-2">
                              <CheckCircle2
                                className={`w-3.5 h-3.5 mt-0.5 shrink-0 ${
                                  t.verification_passed ? 'text-[#22c55e]' : 'text-[#6b7280]'
                                }`}
                              />
                              <span>{ac}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {t.failures.length > 0 && (
                      <div className="rounded border border-[#78350f]/60 bg-[#1a1308]/50 p-3 space-y-1.5">
                        <div className="font-mono-data text-[11px] font-semibold text-[#fbbf24] inline-flex items-center gap-1.5">
                          <Wrench className="w-3.5 h-3.5" />
                          <span>Failure &amp; Self-Repair Forensics ({t.failures.length} event(s))</span>
                        </div>
                        <div className="space-y-1 text-[11.5px] font-mono-data">
                          {t.failures.map((f, idx) => {
                            const diag = (f.diagnostic || {}) as Record<string, unknown>;
                            return (
                              <div key={idx} className="text-[#e4e4e7]">
                                <span className="text-[#fbbf24]">Attempt {String(f.attempt_number || idx + 1)}</span>
                                <span className="text-[#8a909e]"> • </span>
                                <span className="text-[#fca5a5]">{String(diag.error_type || 'Error')}</span>
                                <span className="text-[#9ca3af]"> — {String(diag.error_message || '')}</span>
                                <span className="text-[#4ade80]"> [{String(f.remediation_status || '')}]</span>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}

                    {t.verification_stdout && (
                      <div className="space-y-1">
                        <div className="flex items-center justify-between font-mono-data text-[10.5px] uppercase text-[#8a909e]">
                          <span className="inline-flex items-center gap-1.5">
                            <Terminal className="w-3 h-3" /> Verification Evidence (exit {t.verification_exit_code ?? '?'})
                          </span>
                          <CopyButton value={t.verification_stdout} label="Copy verification stdout" />
                        </div>
                        <pre className="p-2.5 rounded bg-[#050608] border border-[#1a1d26] max-h-44 overflow-auto font-mono-data text-[11px] text-[#a7f3d0] whitespace-pre-wrap">
                          {t.verification_stdout}
                        </pre>
                      </div>
                    )}

                    <div className="space-y-1">
                      <div className="flex items-center justify-between font-mono-data text-[10.5px] uppercase text-[#8a909e]">
                        <span className="inline-flex items-center gap-1.5">
                          <FileText className="w-3 h-3" /> Unified Git Diff ({t.changed_files.length} file(s))
                        </span>
                        {t.diff_excerpt && <CopyButton value={t.diff_excerpt} label="Copy diff" />}
                      </div>
                      <DiffViewer diffText={t.diff_excerpt} />
                    </div>
                  </div>
                )}
              </article>
            );
          })}

          {filteredTasks.length === 0 && (
            <div className="p-6 text-center text-[12px] text-[#8a909e]">
              <AlertTriangle className="w-4 h-4 mx-auto mb-1 text-[#f59e0b]" />
              No tasks match your current filter.
            </div>
          )}
        </div>
      </section>
    </>
  );
}
