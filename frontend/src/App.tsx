import { ArrowRight, X } from 'lucide-react';
import { api } from './api';
import { CommandPalette } from './components/CommandPalette';
import { Sidebar } from './components/Sidebar';
import { TopBar } from './components/TopBar';
import { useWorkbenchState } from './hooks/useWorkbenchState';
import { WorkbenchRouter } from './router';

export function App() {
  const wb = useWorkbenchState();

  return (
    <div className="h-screen flex flex-col bg-[#050507] text-[#e4e4e7] overflow-hidden">
      <TopBar
        projects={wb.projects}
        activeProject={wb.activeProject}
        onSelectProject={(id) => {
          wb.setIsNewDraftMode(false);
          wb.setActiveProjectId(id);
        }}
        onNewProject={() => {
          wb.setIsNewDraftMode(true);
          wb.setRoute('overview');
        }}
        route={wb.route}
        onNavigate={wb.setRoute}
        health={wb.health}
        economics={wb.economics}
        runState={wb.runState}
        authStatus={wb.authStatus}
        onOpenPalette={() => wb.setPaletteOpen(true)}
        onToggleMobileNav={() => wb.setMobileNavOpen((v) => !v)}
      />

      <div className="flex-1 flex min-h-0">
        <Sidebar
          route={wb.route}
          onNavigate={wb.setRoute}
          activeProject={wb.activeProject}
          diffsCount={wb.diffsData.diffs.length}
          failuresCount={wb.failures.length}
          runState={wb.runState}
          mobileOpen={wb.mobileNavOpen}
          onCloseMobile={() => wb.setMobileNavOpen(false)}
          collapsed={wb.sidebarCollapsed}
          onToggleCollapse={wb.toggleSidebarCollapse}
        />

        <main className="flex-1 overflow-y-auto p-4 lg:p-6 bg-[#050507]">
          <div className="max-w-[1440px] mx-auto">
            {wb.flowPrompt && wb.dismissedBannerKey !== wb.flowPrompt.key && (
              <div className="mb-4 rounded-[6px] border border-[#242a38] bg-[#090b10] px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-[12px]">
                <span className="text-[#c4c7d0]">{wb.flowPrompt.message}</span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => wb.setRoute(wb.flowPrompt!.target)}
                    className="px-2.5 py-1 rounded bg-[#f4f4f5] text-[#09090b] font-medium text-[11.5px] inline-flex items-center gap-1 hover:bg-[#e4e4e7] transition-colors"
                  >
                    <span>{wb.flowPrompt.cta}</span>
                    <ArrowRight className="w-3 h-3" />
                  </button>
                  <button
                    type="button"
                    onClick={() => wb.setDismissedBannerKey(wb.flowPrompt!.key)}
                    aria-label="Dismiss next step banner"
                    className="p-1 text-[#7f8594] hover:text-[#e4e4e7]"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}

            <WorkbenchRouter wb={wb} />
          </div>
        </main>
      </div>

      <CommandPalette
        open={wb.paletteOpen}
        onClose={() => wb.setPaletteOpen(false)}
        projects={wb.projects}
        activeProject={wb.activeProject}
        onNavigate={wb.setRoute}
        onSelectProject={(id) => {
          wb.setIsNewDraftMode(false);
          wb.setActiveProjectId(id);
        }}
        onInspectRepo={async () => {
          if (!wb.activeProject) return;
          const insp = await api.inspectRepo(wb.activeProject.project_id);
          wb.setInspectResult(insp);
          wb.setRoute('overview');
        }}
        onRunDocAudit={async () => {
          if (!wb.activeProject) return;
          const res = await api.runDocAudit(wb.activeProject.project_id, false);
          wb.setDocAudit({ latest: res.report, release_gate: res.release_gate });
        }}
        onRefresh={wb.refreshAll}
      />
    </div>
  );
}

export default App;
