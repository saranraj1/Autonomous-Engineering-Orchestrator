import React from 'react';
import {
  ChevronsLeft,
  ChevronsRight,
  ClipboardCheck,
  FileText,
  GitBranch,
  GitFork,
  Home,
  Layers,
  Play,
  Server,
  Settings,
  Users,
  Wrench,
} from 'lucide-react';
import type { ProjectSummary, RunState, WorkbenchRoute } from '../types';

interface SidebarProps {
  route: WorkbenchRoute;
  onNavigate: (r: WorkbenchRoute) => void;
  activeProject: ProjectSummary | null;
  diffsCount: number;
  failuresCount: number;
  runState: RunState | null;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  collapsed?: boolean;
  onToggleCollapse?: () => void;
}

export function Sidebar({
  route,
  onNavigate,
  activeProject,
  diffsCount,
  failuresCount,
  runState,
  mobileOpen,
  onCloseMobile,
  collapsed = false,
  onToggleCollapse,
}: SidebarProps) {
  type NavItem = {
    id: WorkbenchRoute;
    label: string;
    icon: React.ReactNode;
    badge?: string;
    pulseDot?: boolean;
  };

  const navGroups: Array<{ title: string; items: NavItem[] }> = [
    {
      title: 'WORKFLOW',
      items: [
        { id: 'overview', label: 'Overview', icon: <Home className="w-4 h-4 stroke-[1.6]" /> },
        {
          id: 'plan',
          label: 'Plan & DAG Gate',
          icon: <GitFork className="w-4 h-4 stroke-[1.6]" />,
          badge: activeProject?.active_graph_version
            ? `v${activeProject.active_graph_version}`
            : undefined,
        },
        {
          id: 'execution',
          label: 'Live Execution',
          icon: <Play className="w-4 h-4 stroke-[1.6]" />,
          pulseDot: Boolean(runState?.is_running),
        },
        {
          id: 'diffs',
          label: 'Worktree Diffs',
          icon: <GitBranch className="w-4 h-4 stroke-[1.6]" />,
          badge: diffsCount > 0 ? String(diffsCount) : undefined,
        },
        { id: 'report', label: 'Morning Dossier', icon: <ClipboardCheck className="w-4 h-4 stroke-[1.6]" /> },
      ],
    },
    {
      title: 'INTELLIGENCE & QA',
      items: [
        {
          id: 'diagnostics',
          label: 'Diagnostics & Repairs',
          icon: <Wrench className="w-4 h-4 stroke-[1.6]" />,
          badge: failuresCount > 0 ? String(failuresCount) : undefined,
        },
        { id: 'models', label: 'Models & Routing', icon: <Layers className="w-4 h-4 stroke-[1.6]" /> },
        { id: 'docs', label: 'Docs & Audit', icon: <FileText className="w-4 h-4 stroke-[1.6]" /> },
      ],
    },
    {
      title: 'ADMIN',
      items: [
        { id: 'cluster', label: 'Cluster & Workers', icon: <Server className="w-4 h-4 stroke-[1.6]" /> },
        { id: 'team', label: 'Team & Billing', icon: <Users className="w-4 h-4 stroke-[1.6]" /> },
        { id: 'settings', label: 'Settings & .env', icon: <Settings className="w-4 h-4 stroke-[1.6]" /> },
      ],
    },
  ];

  const renderNav = (isMini: boolean) => (
    <div className="flex flex-col h-full justify-between">
      <nav aria-label="Control plane sections" className="p-2 space-y-3 overflow-y-auto">
        {navGroups.map((group, gIdx) => (
          <div
            key={group.title}
            className={gIdx > 0 ? 'pt-2.5 border-t border-[#141720]' : ''}
          >
            {!isMini && (
              <div className="px-2.5 pb-1.5 font-mono-data text-[10px] tracking-[0.09em] uppercase text-[#646b7a] select-none">
                {group.title}
              </div>
            )}
            <div className="flex flex-col gap-0.5">
              {group.items.map((item) => {
                const active = route === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    title={isMini ? item.label : undefined}
                    onClick={() => {
                      onNavigate(item.id);
                      onCloseMobile();
                    }}
                    className={`w-full flex items-center ${
                      isMini ? 'justify-center px-0 py-2' : 'justify-between gap-1.5 px-2.5 py-1.5'
                    } rounded-[5px] text-[12px] font-medium transition-colors text-left relative ${
                      active
                        ? 'bg-[#13151d] text-[#f4f4f5] border border-[#272b38]'
                        : 'text-[#9aa0ae] hover:text-[#e4e4e7] hover:bg-[#0d0f14] border border-transparent'
                    }`}
                  >
                    <span className={`flex items-center ${isMini ? '' : 'gap-2 min-w-0'}`}>
                      <span className={active ? 'text-[#f4f4f5]' : 'text-[#7f8594]'}>{item.icon}</span>
                      {!isMini && <span className="whitespace-nowrap truncate">{item.label}</span>}
                    </span>
                    {isMini ? (
                      item.pulseDot ? (
                        <span className="w-1.5 h-1.5 rounded-full bg-[#22c55e] animate-pulse absolute top-1.5 right-1.5" />
                      ) : null
                    ) : (
                      <span className="flex items-center gap-1.5 shrink-0">
                        {item.pulseDot && <span className="w-1.5 h-1.5 rounded-full bg-[#22c55e] animate-pulse" />}
                        {item.badge && (
                          <span className="px-1.5 py-0.5 rounded bg-[#0a0b0e] border border-[#1f232e] font-mono-data text-[10px] text-[#9aa0ae]">
                            {item.badge}
                          </span>
                        )}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {onToggleCollapse && (
        <div className="hidden lg:block p-2 border-t border-[#141720]">
          <button
            type="button"
            onClick={onToggleCollapse}
            title={isMini ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-label={isMini ? 'Expand sidebar' : 'Collapse sidebar'}
            className={`w-full flex items-center ${
              isMini ? 'justify-center px-0' : 'justify-between px-2.5'
            } py-1.5 rounded-[5px] text-[11.5px] text-[#7f8594] hover:text-[#e4e4e7] hover:bg-[#0d0f14] transition-colors`}
          >
            {!isMini && <span>Collapse</span>}
            {isMini ? (
              <ChevronsRight className="w-4 h-4 stroke-[1.6]" />
            ) : (
              <ChevronsLeft className="w-4 h-4 stroke-[1.6]" />
            )}
          </button>
        </div>
      )}
    </div>
  );

  return (
    <>
      <aside
        className={`hidden lg:block ${
          collapsed ? 'w-[56px]' : 'w-[236px]'
        } bg-[#060709] border-r border-[#1d2028] shrink-0 overflow-hidden transition-[width] duration-150`}
      >
        {renderNav(collapsed)}
      </aside>

      {mobileOpen && (
        <div className="lg:hidden fixed inset-0 z-50 flex">
          <div className="fixed inset-0 bg-black/75" onClick={onCloseMobile} />
          <aside className="relative w-64 bg-[#060709] border-r border-[#1d2028] h-full z-10 overflow-y-auto">
            {renderNav(false)}
          </aside>
        </div>
      )}
    </>
  );
}
