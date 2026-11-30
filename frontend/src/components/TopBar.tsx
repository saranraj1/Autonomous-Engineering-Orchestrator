import { useState, useRef, useEffect } from 'react';
import { ChevronDown, Menu, Search } from 'lucide-react';
import type { AuthStatusResponse, EconomicsSummary, HealthResponse, ProjectSummary, RunState, WorkbenchRoute } from '../types';

interface TopBarProps {
  projects: ProjectSummary[];
  activeProject: ProjectSummary | null;
  onSelectProject: (id: string) => void;
  onNewProject: () => void;
  route: WorkbenchRoute;
  onNavigate: (r: WorkbenchRoute) => void;
  health: HealthResponse | null;
  economics: EconomicsSummary | null;
  runState: RunState | null;
  authStatus?: AuthStatusResponse | null;
  onOpenPalette: () => void;
  onToggleMobileNav: () => void;
}

export function TopBar({
  projects,
  activeProject,
  onSelectProject,
  onNewProject,
  route,
  onNavigate,
  health,
  economics,
  runState,
  authStatus,
  onOpenPalette,
  onToggleMobileNav,
}: TopBarProps) {
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const dropRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (dropRef.current && !dropRef.current.contains(e.target as Node)) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, []);

  const branch = String((activeProject?.metadata?.target_branch as string) || 'master');
  const stage = (() => {
    if (!activeProject) return 1;
    const gs = (activeProject.graph_status || '').toUpperCase();
    const ps = (activeProject.status || '').toUpperCase();
    if (route === 'diffs' || ps === 'COMPLETED') return 4;
    if (runState?.is_running || ps === 'EXECUTING' || gs === 'ACTIVE' || route === 'execution') return 3;
    if (gs === 'DRAFT' || gs === 'APPROVED' || route === 'plan') return 2;
    return 1;
  })();

  const stages: Array<{ idx: number; label: string; target: WorkbenchRoute }> = [
    { idx: 1, label: '1. Spec', target: 'overview' },
    { idx: 2, label: '2. Plan', target: 'plan' },
    { idx: 3, label: '3. Run', target: 'execution' },
    { idx: 4, label: '4. Review', target: 'diffs' },
  ];

  const spend = economics?.total_estimated_spend_usd ?? 0;
  const limit = economics?.budget_limit_usd ?? 100;
  const pct = limit > 0 ? Math.min(100, (spend / limit) * 100) : 0;

  const runtimeLabel = health?.runtime_mode && health.runtime_mode !== 'auto'
    ? `Runtime: ${health.runtime_mode}`
    : health?.endpoints?.some((e) => e.provider === 'gemini' && e.key_count > 0)
      ? 'Antigravity • Gemini Pool'
      : 'Antigravity • Local Ready';

  return (
    <header className="h-12 bg-[#050507] border-b border-[#1d2028] px-3 lg:px-4 flex items-center justify-between gap-3 shrink-0 z-30">
      {/* Left: Brand mark + Project Switcher */}
      <div className="flex items-center gap-3 min-w-0">
        <button
          type="button"
          onClick={onToggleMobileNav}
          className="lg:hidden p-1.5 rounded text-[#c4c7d0] hover:bg-[#12141b]"
          aria-label="Toggle navigation sidebar"
        >
          <Menu className="w-4 h-4" />
        </button>

        <div className="flex items-center gap-2 shrink-0 select-none">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M12 3L21 19H3L12 3Z" stroke="#f4f4f5" strokeWidth="1.6" strokeLinejoin="round" />
            <path d="M12 9L16.5 17H7.5L12 9Z" stroke="#8a909e" strokeWidth="1.2" strokeLinejoin="round" />
          </svg>
          <span className="font-semibold tracking-[0.08em] text-[13px] text-[#f4f4f5]">AEO</span>
        </div>

        <span className="text-[#2e3340] hidden sm:inline">|</span>

        {/* Project Switcher */}
        <div className="relative" ref={dropRef}>
          <button
            type="button"
            onClick={() => setDropdownOpen((v) => !v)}
            className="flex items-center gap-1.5 px-2.5 py-1 rounded text-[12px] text-[#d4d4d8] hover:bg-[#12141b] border border-transparent hover:border-[#262a35] transition-colors max-w-[360px]"
          >
            <span className="truncate max-w-[180px] font-medium text-[#f4f4f5]">
              {activeProject ? activeProject.name : 'New Project Intake'}
            </span>
            {activeProject && (
              <span className="font-mono-data text-[11px] text-[#8a909e] hidden md:inline shrink-0">
                ({activeProject.project_id.slice(0, 8)}) • {branch}
              </span>
            )}
            <ChevronDown className="w-3.5 h-3.5 text-[#8a909e] shrink-0" />
          </button>

          {dropdownOpen && (
            <div className="absolute left-0 mt-1.5 w-80 bg-[#0a0b0e] border border-[#262a35] rounded-md shadow-2xl py-1 z-50">
              <div className="px-3 py-1.5 text-[11px] font-medium text-[#8a909e] border-b border-[#1d2028] flex items-center justify-between">
                <span>Workspaces ({projects.length})</span>
                <button
                  type="button"
                  onClick={() => {
                    setDropdownOpen(false);
                    onNewProject();
                  }}
                  className="text-[11px] text-[#f4f4f5] hover:underline"
                >
                  + Create Intake
                </button>
              </div>
              <div className="max-h-64 overflow-y-auto">
                {projects.length === 0 ? (
                  <div className="px-3 py-4 text-[12px] text-[#8a909e] text-center">No projects initialized yet.</div>
                ) : (
                  projects.map((p) => {
                    const selected = p.project_id === activeProject?.project_id;
                    return (
                      <button
                        key={p.project_id}
                        type="button"
                        onClick={() => {
                          onSelectProject(p.project_id);
                          setDropdownOpen(false);
                        }}
                        className={`w-full text-left px-3 py-2 flex items-center justify-between gap-2 text-[12px] hover:bg-[#12141b] ${
                          selected ? 'bg-[#12141b] text-[#f4f4f5]' : 'text-[#c4c7d0]'
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="font-medium truncate">{p.name}</div>
                          <div className="font-mono-data text-[11px] text-[#8a909e] truncate">
                            {p.project_id} • {p.tasks_completed}/{p.tasks_total} tasks
                          </div>
                        </div>
                        <span className="font-mono-data text-[10px] px-1.5 py-0.5 rounded border border-[#262a35] text-[#8a909e]">
                          {p.status}
                        </span>
                      </button>
                    );
                  })
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Center: Calm 4-Stage Pipeline Indicator */}
      <nav aria-label="Pipeline progression" className="hidden xl:flex items-center gap-2">
        {stages.map((st, idx) => {
          const isCurrent = stage === st.idx;
          return (
            <div key={st.idx} className="flex items-center gap-2">
              {idx > 0 && <span className="text-[#363c4b] text-[11px] select-none">→</span>}
              <button
                type="button"
                onClick={() => onNavigate(st.target)}
                aria-current={isCurrent ? 'step' : undefined}
                className={`relative px-1.5 py-2 text-[11.5px] font-medium transition-colors ${
                  isCurrent
                    ? 'text-[#f4f4f5]'
                    : 'text-[#7f8594] hover:text-[#d4d4d8]'
                }`}
              >
                {st.label}
                {isCurrent && (
                  <span className="absolute inset-x-0 bottom-0 h-[2px] rounded-full bg-[#f4f4f5]" />
                )}
              </button>
            </div>
          );
        })}
      </nav>

      {/* Right: Provider badge, Cluster/Team badge, Spend meter, Cmd+K */}
      <div className="flex items-center gap-2.5 shrink-0">
        {authStatus?.team_auth_enabled && (
          <button
            type="button"
            onClick={() => onNavigate('cluster')}
            className="hidden lg:inline-flex items-center gap-1.5 px-2 py-1 rounded bg-[#0a0b0e] border border-[#1d2028] hover:border-[#2e3340] text-[11px] font-mono-data text-[#c4c7d0]"
          >
            <span>{authStatus.authenticated && authStatus.actor ? `@${authStatus.actor.github_login}` : 'Sign in'}</span>
          </button>
        )}
        <button
          type="button"
          onClick={() => onNavigate('models')}
          className="hidden md:flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#0a0b0e] border border-[#1d2028] hover:border-[#2e3340] text-[11px] text-[#c4c7d0]"
          title="Inspect provider pool & routing"
        >
          <span className="w-1.5 h-1.5 rounded-full bg-[#22c55e]" />
          <span className="truncate max-w-[165px]">{runtimeLabel}</span>
        </button>

        {activeProject && (
          <button
            type="button"
            onClick={() => onNavigate('models')}
            className="hidden sm:flex flex-col items-end px-2 py-0.5 rounded hover:bg-[#111319]"
            title="Project estimated spend vs budget ceiling"
          >
            <span className="font-mono-data text-[11px] text-[#d4d4d8]">
              ${spend.toFixed(2)} / ${limit.toFixed(2)}
            </span>
            <span className="w-20 h-1 bg-[#161922] rounded-full overflow-hidden mt-0.5">
              <span
                className={`block h-full ${pct > 85 ? 'bg-[#ef4444]' : 'bg-[#d4d4d8]'}`}
                style={{ width: `${pct}%` }}
              />
            </span>
          </button>
        )}

        <button
          type="button"
          onClick={onOpenPalette}
          className="aeo-btn-secondary inline-flex items-center gap-1.5 px-2.5 py-1 text-[11px] text-[#c4c7d0]"
          title="Open Command Palette (Ctrl+K / Cmd+K)"
        >
          <Search className="w-3 h-3 text-[#8a909e]" />
          <span className="font-mono-data">Ctrl+K</span>
        </button>
      </div>
    </header>
  );
}
