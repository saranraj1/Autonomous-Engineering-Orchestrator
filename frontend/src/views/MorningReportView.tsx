import { RefreshCw, Sparkles } from 'lucide-react';
import { DossierDiagramStudio } from '../features/morning-report/DossierDiagramStudio';
import { DossierFilesAndEvidence } from '../features/morning-report/DossierFilesAndEvidence';
import { DossierHeaderAndKpis } from '../features/morning-report/DossierHeaderAndKpis';
import { useMorningReport } from '../features/morning-report/useMorningReport';
import type { MorningReportResponse, ProjectSummary, WorkbenchRoute } from '../types';

interface MorningReportViewProps {
  activeProject: ProjectSummary | null;
  reportData: MorningReportResponse | null;
  busy: string | null;
  onGenerateReport: () => Promise<void>;
  onNavigate: (r: WorkbenchRoute) => void;
  onIntegrateAll?: () => Promise<void>;
}

export function MorningReportView({
  activeProject,
  reportData,
  busy,
  onGenerateReport,
  onNavigate,
  onIntegrateAll,
}: MorningReportViewProps) {
  const mr = useMorningReport({ activeProject, reportData, busy, onGenerateReport });

  if (!activeProject) {
    return (
      <div className="aeo-panel p-8 text-center text-[13px] text-[#8a909e]">
        Select or create a project to generate its Morning Engineering Dossier.
      </div>
    );
  }

  if (!mr.dossier || !reportData) {
    return (
      <div className="aeo-panel p-8 flex flex-col items-center gap-3 text-center">
        <RefreshCw className={`w-5 h-5 text-[#7dd3fc] ${busy === 'report' ? 'animate-spin' : ''}`} />
        <div className="text-[13px] text-[#e4e4e7]">
          {busy === 'report'
            ? `Compiling comprehensive Morning Dossier for ${activeProject.name}...`
            : 'Click below to compile DAG diagrams, code diffs, token telemetry, and verification proof.'}
        </div>
        <button
          type="button"
          disabled={Boolean(busy)}
          onClick={onGenerateReport}
          className="aeo-btn-primary px-3.5 py-2 text-[12px] inline-flex items-center gap-1.5"
        >
          <Sparkles className="w-3.5 h-3.5" />
          <span>Compile Morning Dossier</span>
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <DossierHeaderAndKpis
        dossier={mr.dossier}
        reportData={reportData}
        busy={busy}
        showSpec={mr.showSpec}
        onToggleSpec={() => mr.setShowSpec((s) => !s)}
        onGenerateReport={onGenerateReport}
        onDownloadBlob={mr.downloadBlob}
        onOpenHtml={mr.openHtmlInNewTab}
      />

      <DossierDiagramStudio
        dossier={mr.dossier}
        diagramTab={mr.diagramTab}
        onDiagramTabChange={mr.setDiagramTab}
        mermaidKey={mr.mermaidKey}
        onMermaidKeyChange={mr.setMermaidKey}
        selectedTaskId={mr.selectedTaskId}
        onSelectTask={mr.selectAndScrollTask}
        signOffState={mr.signOffState}
        onToggleChecklist={mr.toggleChecklistItem}
        busy={busy}
        onIntegrateAll={onIntegrateAll}
        onNavigate={onNavigate}
      />

      <DossierFilesAndEvidence
        dossier={mr.dossier}
        filteredTasks={mr.filteredTasks}
        taskFilter={mr.taskFilter}
        onTaskFilterChange={mr.setTaskFilter}
        searchQuery={mr.searchQuery}
        onSearchQueryChange={mr.setSearchQuery}
        selectedTaskId={mr.selectedTaskId}
        expandedTasks={mr.expandedTasks}
        onToggleTaskExpanded={mr.toggleTaskExpanded}
        onSelectAndScrollTask={mr.selectAndScrollTask}
        onNavigate={onNavigate}
      />
    </div>
  );
}
