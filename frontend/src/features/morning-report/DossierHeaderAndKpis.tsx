import {
  ChevronDown,
  ChevronRight,
  Download,
  FileCode2,
  Printer,
  RefreshCw,
} from 'lucide-react';
import { CopyButton, StatusPill, toneForStatus } from '../../components/ui';
import type { MorningDossierPayload, MorningReportResponse } from '../../types';

interface DeferredTaskItem {
  task_id: string;
  title: string;
  is_required: boolean;
  shortfall_usd: number;
  shortfall_tokens: number;
  reason: string;
}

export function DossierHeaderAndKpis({
  dossier,
  reportData,
  busy,
  showSpec,
  onToggleSpec,
  onGenerateReport,
  onDownloadBlob,
  onOpenHtml,
}: {
  dossier: MorningDossierPayload;
  reportData: MorningReportResponse;
  busy: string | null;
  showSpec: boolean;
  onToggleSpec: () => void;
  onGenerateReport: () => Promise<void>;
  onDownloadBlob: (content: string, filename: string, mime: string) => void;
  onOpenHtml: () => void;
}) {
  const m = dossier.metrics;
  const g = dossier.graph;
  const p = dossier.project;
  const budgetPct = m.budget_limit_usd > 0 ? Math.min(100, (m.actual_spend_usd / m.budget_limit_usd) * 100) : 0;
  const deferredTasks = (dossier as unknown as { deferred_tasks?: DeferredTaskItem[] }).deferred_tasks || [];

  return (
    <>
      <section className="aeo-panel p-4 space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1.5 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono-data text-[10.5px] uppercase tracking-wider text-[#38bdf8]">
                Morning Engineering Dossier
              </span>
              <StatusPill label={p.status || 'UNKNOWN'} tone={toneForStatus(p.status)} dot />
              <StatusPill label={`Graph v${g.version}`} tone="info" />
              <StatusPill label={`Branch: ${p.target_branch}`} tone="neutral" />
              <StatusPill label={p.execution_sandbox} tone="neutral" />
            </div>
            <h2 className="text-[18px] font-semibold tracking-tight text-[#f4f4f5]">
              {p.name}
              <span className="ml-2 font-mono-data text-[12px] font-normal text-[#8a909e]">
                {p.id}
              </span>
            </h2>
            <div className="flex flex-wrap items-center gap-3 text-[11.5px] font-mono-data text-[#9ca3af]">
              <span>Generated: {new Date(dossier.generated_at).toLocaleString()}</span>
              <span>Planner: {g.planner_provider}/{g.planner_model}</span>
              {g.content_hash && (
                <span className="inline-flex items-center gap-1">
                  Hash: {g.content_hash.slice(0, 12)}
                  <CopyButton value={g.content_hash} label="Copy graph hash" />
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={onGenerateReport}
              className="aeo-btn-secondary px-2.5 py-1.5 text-[12px] inline-flex items-center gap-1.5 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${busy === 'report' ? 'animate-spin' : ''}`} />
              <span>Refresh</span>
            </button>
            <button
              type="button"
              onClick={() => onDownloadBlob(reportData.markdown, reportData.filename, 'text/markdown;charset=utf-8')}
              className="aeo-btn-secondary px-2.5 py-1.5 text-[12px] inline-flex items-center gap-1.5 cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" />
              <span>Download .md</span>
            </button>
            {reportData.html && (
              <>
                <button
                  type="button"
                  onClick={() =>
                    onDownloadBlob(
                      reportData.html!,
                      reportData.html_filename || `aeo_morning_dossier_${p.id}.html`,
                      'text/html;charset=utf-8'
                    )
                  }
                  className="aeo-btn-primary px-2.5 py-1.5 text-[12px] inline-flex items-center gap-1.5 cursor-pointer"
                >
                  <FileCode2 className="w-3.5 h-3.5" />
                  <span>Export Offline .html</span>
                </button>
                <button
                  type="button"
                  onClick={onOpenHtml}
                  className="aeo-btn-secondary px-2.5 py-1.5 text-[12px] inline-flex items-center gap-1.5 cursor-pointer"
                >
                  <Printer className="w-3.5 h-3.5" />
                  <span>Open Print/PDF</span>
                </button>
              </>
            )}
          </div>
        </div>

        <div className="border-t border-[#1a1d26] pt-2.5 flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={onToggleSpec}
            className="inline-flex items-center gap-1.5 text-[11.5px] font-mono-data text-[#9ca3af] hover:text-[#f4f4f5] cursor-pointer"
          >
            {showSpec ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
            <span>Original Project Specification &amp; Architecture Prompt</span>
          </button>
          <div className="flex flex-wrap items-center gap-1.5 font-mono-data text-[11px]">
            {[
              { id: 'dossier-summary', label: 'Summary & DAG' },
              { id: 'dossier-checklist', label: 'Sign-Off' },
              { id: 'dossier-files', label: `Files (${dossier.files_inventory.length})` },
              { id: 'dossier-diffs', label: `Task Diffs (${dossier.tasks.length})` },
            ].map((sec) => (
              <button
                key={sec.id}
                type="button"
                onClick={() => document.getElementById(sec.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
                className="px-2 py-0.5 rounded bg-[#07080a] border border-[#1d2028] text-[#9ca3af] hover:text-[#f4f4f5] hover:border-[#2e3340] transition-colors cursor-pointer"
              >
                {sec.label}
              </button>
            ))}
          </div>
          {showSpec && (
            <pre className="mt-2 w-full p-3 rounded bg-[#050608] border border-[#1a1d26] text-[11.5px] font-mono-data text-[#cbd5e1] whitespace-pre-wrap max-h-48 overflow-auto">
              {p.specification}
            </pre>
          )}
        </div>
      </section>

      <section className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        <div className="aeo-panel p-3.5">
          <div className="text-[10.5px] font-mono-data uppercase text-[#8a909e]">Tasks Delivered</div>
          <div className="mt-1 text-[20px] font-semibold text-[#f4f4f5] font-mono-data">
            {m.tasks_completed} / {m.tasks_total}
          </div>
          <div className="mt-1 text-[11px] text-[#4ade80]">
            {m.first_pass_tasks} 1st-pass • {m.self_repaired_tasks} repaired
          </div>
        </div>

        <div className="aeo-panel p-3.5">
          <div className="text-[10.5px] font-mono-data uppercase text-[#8a909e]">Failure Recovery</div>
          <div className="mt-1 text-[20px] font-semibold text-[#fbbf24] font-mono-data">
            {m.failures_repaired} / {m.failures_recorded}
          </div>
          <div className={`mt-1 text-[11px] ${m.failures_unresolved > 0 ? 'text-[#f87171]' : 'text-[#9ca3af]'}`}>
            {m.failures_unresolved} unresolved • {m.total_attempts} total runs
          </div>
        </div>

        <div className="aeo-panel p-3.5">
          <div className="text-[10.5px] font-mono-data uppercase text-[#8a909e]">Code Footprint</div>
          <div className="mt-1 text-[20px] font-semibold text-[#f4f4f5] font-mono-data">
            {m.files_touched_count} files
          </div>
          <div className="mt-1 text-[11px] font-mono-data">
            <span className="text-[#4ade80]">+{m.insertions}</span>
            <span className="text-[#6b7280] mx-1">/</span>
            <span className="text-[#f87171]">-{m.deletions}</span>
          </div>
        </div>

        <div className="aeo-panel p-3.5">
          <div className="text-[10.5px] font-mono-data uppercase text-[#8a909e]">Token Consumption</div>
          <div className="mt-1 text-[20px] font-semibold text-[#7dd3fc] font-mono-data">
            {m.total_tokens.toLocaleString()}
          </div>
          <div className="mt-1 text-[11px] font-mono-data text-[#9ca3af]">
            {m.total_input_tokens.toLocaleString()} in / {m.total_output_tokens.toLocaleString()} out
          </div>
        </div>

        <div className="aeo-panel p-3.5">
          <div className="text-[10.5px] font-mono-data uppercase text-[#8a909e]">Actual Spend</div>
          <div className="mt-1 text-[20px] font-semibold text-[#f4f4f5] font-mono-data">
            ${m.actual_spend_usd.toFixed(4)}
          </div>
          <div className="mt-1.5 h-1.5 w-full rounded bg-[#161922] overflow-hidden">
            <div className="h-full bg-[#22c55e]" style={{ width: `${Math.max(2, budgetPct)}%` }} />
          </div>
          <div className="mt-1 text-[10.5px] font-mono-data text-[#8a909e]">
            Cap: ${m.budget_limit_usd.toFixed(2)}
          </div>
        </div>

        <div className="aeo-panel p-3.5">
          <div className="text-[10.5px] font-mono-data uppercase text-[#8a909e]">Model Runtime</div>
          <div className="mt-1 text-[20px] font-semibold text-[#f4f4f5] font-mono-data">
            {m.model_latency_seconds.toFixed(1)}s
          </div>
          <div className="mt-1 text-[11px] text-[#9ca3af]">
            {dossier.routing_decisions_count} router decisions
          </div>
        </div>
      </section>

      {Array.isArray(deferredTasks) && deferredTasks.length > 0 && (
        <section className="aeo-panel border-amber-500/35 bg-amber-950/15 p-4 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-[12.5px] font-semibold text-amber-300">
              Budget-Deferred &amp; Resumable Work ({deferredTasks.length} task(s))
            </div>
            <span className="font-mono-data text-[11px] text-amber-200/80">
              Raise project USD/token cap in Models &amp; Routing and click Resume Execution
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
            {deferredTasks.map((d) => (
              <div
                key={d.task_id}
                className="rounded border border-amber-500/30 bg-[#07080a] px-3 py-2 flex items-center justify-between gap-3"
              >
                <div className="min-w-0">
                  <div className="font-mono-data text-[11.5px] text-[#f4f4f5] truncate">
                    {d.task_id}: <span className="font-sans">{d.title}</span>
                  </div>
                  <div className="text-[11px] text-[#9ca3af] truncate">{d.reason}</div>
                </div>
                <div className="shrink-0 font-mono-data text-[11px] text-amber-300 text-right">
                  <div>+${Number(d.shortfall_usd || 0).toFixed(4)}</div>
                  <div className="text-[10px] text-[#8a909e]">
                    {Number(d.shortfall_tokens || 0).toLocaleString()} tok short
                  </div>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </>
  );
}
