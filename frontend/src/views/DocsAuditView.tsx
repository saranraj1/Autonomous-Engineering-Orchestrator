import { Download, FileCheck2, FlaskConical, Play, ShieldCheck, Terminal } from 'lucide-react';
import { CopyButton, EmptyNotice, PanelHeader, StatusPill, toneForStatus } from '../components/ui';
import type { DocAuditReport, HealthResponse, ProjectSummary } from '../types';

interface DocsAuditViewProps {
  activeProject: ProjectSummary | null;
  latestAudit: DocAuditReport | null;
  releaseGate: Record<string, unknown> | null;
  morningReport: { filename: string; markdown: string } | null;
  health: HealthResponse | null;
  busy: string | null;
  onRunAudit: (executeSnippets: boolean) => Promise<void>;
  onLoadMorningReport: () => Promise<void>;
  onOpenFullDossier?: () => void;
}

export function DocsAuditView({
  activeProject,
  latestAudit,
  releaseGate,
  morningReport,
  health,
  busy,
  onRunAudit,
  onLoadMorningReport,
  onOpenFullDossier,
}: DocsAuditViewProps) {
  if (!activeProject) {
    return (
      <EmptyNotice
        title="No Project Selected"
        description="Select a workspace to run living documentation drift audits, sanitized DocTests, and Release Gate checks."
      />
    );
  }

  const gatePassed = Boolean(releaseGate?.passed ?? releaseGate?.is_valid ?? latestAudit?.is_valid);
  const evidenceHash = latestAudit?.evidence_hash || String(releaseGate?.evidence_hash || '');
  const findings = latestAudit?.findings || [];
  const doctest = latestAudit?.doctest_report;

  const downloadMarkdown = () => {
    window.open(
      `/api/projects/${encodeURIComponent(activeProject.project_id)}/morning-report?download=1`,
      '_blank',
      'noopener,noreferrer',
    );
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">
          Docs & Audit — Ground-Truth Verification & Release Gate
        </h1>
        <p className="text-[12.5px] text-[#8a909e] mt-0.5">
          Verify documentation, API route parity, AST symbol drift, sanitized DocTests, and provenance.
        </p>
      </div>

      {/* Top Release Gate Bar */}
      <div className="aeo-panel px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3 min-w-0">
          <div className="flex items-center gap-2 text-[12.5px] font-medium text-[#f4f4f5]">
            <ShieldCheck className="w-4 h-4 text-[#8a909e]" />
            <span>Release Verification Gate:</span>
            <StatusPill label={gatePassed ? 'PASS' : latestAudit ? 'FAIL / REVIEW' : 'PENDING'} tone={gatePassed ? 'success' : latestAudit ? 'warning' : 'neutral'} />
          </div>
          {evidenceHash && (
            <div className="flex items-center gap-1.5 font-mono-data text-[11px] text-[#c4c7d0] max-w-[340px]">
              <span className="text-[#8a909e]">Evidence Hash:</span>
              <span className="truncate">{evidenceHash}</span>
              <CopyButton value={evidenceHash} label="Copy evidence hash" />
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() => onRunAudit(false)}
            className="aeo-btn-secondary px-3 py-1.5 text-[12px] inline-flex items-center gap-1.5"
          >
            <Play className="w-3.5 h-3.5" />
            <span>{busy === 'docaudit' ? 'Running Audit...' : 'Run Doc Audit'}</span>
          </button>
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() => onRunAudit(true)}
            className="aeo-btn-secondary px-3 py-1.5 text-[12px] inline-flex items-center gap-1.5"
          >
            <FlaskConical className="w-3.5 h-3.5" />
            <span>{busy === 'doctest' ? 'Running DocTests...' : 'Execute Secret-Sanitized DocTests'}</span>
          </button>
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={onLoadMorningReport}
            className="aeo-btn-primary px-3 py-1.5 text-[12px] inline-flex items-center gap-1.5"
          >
            <FileCheck2 className="w-3.5 h-3.5" />
            <span>Generate Morning Report</span>
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        {/* Left: AST Drift & Parity Table */}
        <section className="aeo-panel xl:col-span-7 overflow-hidden">
          <PanelHeader
            icon={<FileCheck2 className="w-4 h-4" />}
            title="Living Documentation & AST Drift Findings"
            subtitle="Cross-verify documentation, environment variables, markdown anchors, and code symbols."
            right={
              latestAudit ? (
                <div className="flex items-center gap-1.5">
                  <StatusPill label={`${latestAudit.errors_count} Errors`} tone={latestAudit.errors_count > 0 ? 'danger' : 'success'} />
                  <StatusPill label={`${latestAudit.warnings_count} Warnings`} tone={latestAudit.warnings_count > 0 ? 'warning' : 'neutral'} />
                </div>
              ) : undefined
            }
          />

          <div className="overflow-x-auto max-h-[470px]">
            <table className="w-full text-left text-[12px]">
              <thead className="border-b border-[#1d2028] font-mono-data text-[10.5px] uppercase text-[#8a909e] bg-[#07080a] sticky top-0">
                <tr>
                  <th className="px-3.5 py-2">#</th>
                  <th className="px-3.5 py-2">Document / Location</th>
                  <th className="px-3.5 py-2">Check Type</th>
                  <th className="px-3.5 py-2">Finding Summary</th>
                  <th className="px-3.5 py-2 text-right">Severity</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#171920]">
                {!latestAudit ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-[#8a909e]">
                      Click "Run Doc Audit" to verify repository documentation against AST & route ground truth.
                    </td>
                  </tr>
                ) : findings.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-[#4ade80]">
                      All documentation checks passed with 0 drift errors or warnings.
                    </td>
                  </tr>
                ) : (
                  findings.map((f, idx) => (
                    <tr key={idx}>
                      <td className="px-3.5 py-2.5 font-mono-data text-[#8a909e]">{idx + 1}</td>
                      <td className="px-3.5 py-2.5 font-mono-data text-[11px] text-[#f4f4f5]">
                        {f.file_path || 'workspace'}
                        {f.line_number ? `:${f.line_number}` : ''}
                      </td>
                      <td className="px-3.5 py-2.5 font-mono-data text-[11px] text-[#c4c7d0]">{f.finding_type}</td>
                      <td className="px-3.5 py-2.5 text-[#c4c7d0]">{f.message}</td>
                      <td className="px-3.5 py-2.5 text-right">
                        <StatusPill label={f.severity} tone={toneForStatus(f.severity)} />
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* Right: DocTest Terminal + Provenance & Morning Report */}
        <div className="xl:col-span-5 space-y-4">
          <section className="aeo-panel">
            <PanelHeader
              icon={<Terminal className="w-4 h-4" />}
              title="SandboxedDocTestRunner Output (Secret-Sanitized Env)"
              subtitle="Execute python / doctest blocks from Markdown in an isolated, secret-stripped sandbox."
            />
            <div className="p-3">
              <pre className="aeo-well p-3 max-h-[240px] overflow-auto font-mono-data text-[11px] leading-[1.5] text-[#d4d4d8] whitespace-pre-wrap">
                {doctest
                  ? [
                      `Discovered ${doctest.total_snippets} snippet(s): ${doctest.passed_count} passed, ${doctest.failed_count} failed.`,
                      '',
                      ...doctest.results.map(
                        (r) =>
                          `[${r.passed ? 'PASS' : 'FAIL'}] ${r.snippet.file_path}:${r.snippet.line_number} (${r.execution_time_ms}ms)\n${
                            r.output || r.error || '(no stdout)'
                          }`
                      ),
                    ].join('\n')
                  : 'Run "Execute Secret-Sanitized DocTests" to execute Markdown Python blocks cleanly.'}
              </pre>
            </div>
          </section>

          <section className="aeo-panel">
            <PanelHeader
              title="Storage Durability & Morning Report"
              subtitle="Active database engine state and exportable operator handoff report."
            />
            <div className="p-3.5 space-y-3">
              <div className="aeo-well px-3 py-2.5 flex items-center justify-between text-[12px]">
                <div>
                  <div className="text-[#f4f4f5] font-medium">Persistence Backend Status</div>
                  <div className="font-mono-data text-[11px] text-[#8a909e]">
                    {health?.db_target || 'orchestrator.db'} • {((health?.db_size_bytes || 0) / 1024).toFixed(1)} KB
                  </div>
                </div>
                <StatusPill label={health?.db_type === 'postgres' ? 'POSTGRES' : 'SQLITE WAL'} tone="success" />
              </div>

              <div className="aeo-well p-3 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <div className="text-[12.5px] font-medium text-[#f4f4f5]">Morning Engineering Report</div>
                    <div className="text-[11px] text-[#8a909e]">
                      {morningReport ? morningReport.filename : 'Summary of execution, conflicts, diagnostics, and next actions.'}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {onOpenFullDossier && (
                      <button
                        type="button"
                        onClick={onOpenFullDossier}
                        className="aeo-btn-primary px-2.5 py-1.5 text-[11.5px] inline-flex items-center gap-1.5"
                      >
                        <FileCheck2 className="w-3.5 h-3.5" />
                        <span>Open Full Dossier</span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={downloadMarkdown}
                      className="aeo-btn-secondary px-2.5 py-1.5 text-[11.5px] inline-flex items-center gap-1.5 shrink-0"
                    >
                      <Download className="w-3.5 h-3.5" />
                      <span>Download .md</span>
                    </button>
                  </div>
                </div>
                {morningReport && (
                  <pre className="p-2.5 rounded bg-[#050507] border border-[#161820] max-h-40 overflow-auto font-mono-data text-[11px] text-[#c4c7d0] whitespace-pre-wrap">
                    {morningReport.markdown}
                  </pre>
                )}
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
