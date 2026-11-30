import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Search } from 'lucide-react';
import type { ProjectSummary, WorkbenchRoute } from '../types';

interface PaletteAction {
  id: string;
  group: string;
  label: string;
  hint?: string;
  run: () => void;
}

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  projects: ProjectSummary[];
  activeProject: ProjectSummary | null;
  onNavigate: (r: WorkbenchRoute) => void;
  onSelectProject: (id: string) => void;
  onInspectRepo: () => void;
  onRunDocAudit: () => void;
  onRefresh: () => void;
}

export function CommandPalette({
  open,
  onClose,
  projects,
  activeProject,
  onNavigate,
  onSelectProject,
  onInspectRepo,
  onRunDocAudit,
  onRefresh,
}: CommandPaletteProps) {
  const [query, setQuery] = useState('');
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setQuery('');
      setSelectedIndex(0);
      window.setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  const actions = useMemo<PaletteAction[]>(() => {
    const items: PaletteAction[] = [
      { id: 'nav-overview', group: 'Navigate', label: 'Go to Overview & Intake', run: () => onNavigate('overview') },
      { id: 'nav-plan', group: 'Navigate', label: 'Go to Plan & DAG Gate', run: () => onNavigate('plan') },
      { id: 'nav-exec', group: 'Navigate', label: 'Go to Live Execution', run: () => onNavigate('execution') },
      { id: 'nav-diffs', group: 'Navigate', label: 'Go to Worktree Diffs & Merge Gate', run: () => onNavigate('diffs') },
      { id: 'nav-diag', group: 'Navigate', label: 'Go to Diagnostics & INT-5 Repairs', run: () => onNavigate('diagnostics') },
      { id: 'nav-models', group: 'Navigate', label: 'Go to Models & Routing', run: () => onNavigate('models') },
      { id: 'nav-cluster', group: 'Navigate', label: 'Go to Cluster, Workers & Isolation', run: () => onNavigate('cluster') },
      { id: 'nav-team', group: 'Navigate', label: 'Go to Team Governance & Billing', run: () => onNavigate('team') },
      { id: 'nav-docs', group: 'Navigate', label: 'Go to Docs & Audit', run: () => onNavigate('docs') },
      { id: 'nav-report', group: 'Navigate', label: 'Go to Morning Engineering Dossier', run: () => onNavigate('report') },
      { id: 'nav-settings', group: 'Navigate', label: 'Go to Settings & .env Key Rotation', run: () => onNavigate('settings') },
      { id: 'act-refresh', group: 'Actions', label: 'Refresh Control-Plane State', run: onRefresh },
    ];

    if (activeProject) {
      items.push(
        {
          id: 'act-inspect',
          group: 'Actions',
          label: `Inspect Repository (${activeProject.name})`,
          hint: activeProject.project_id,
          run: onInspectRepo,
        },
        {
          id: 'act-doc-audit',
          group: 'Actions',
          label: `Run Doc Audit (${activeProject.name})`,
          hint: activeProject.project_id,
          run: () => {
            onNavigate('docs');
            onRunDocAudit();
          },
        }
      );
    }

    for (const p of projects) {
      items.push({
        id: `prj-${p.project_id}`,
        group: 'Projects',
        label: `Switch to ${p.name}`,
        hint: `${p.project_id} • ${p.status}`,
        run: () => onSelectProject(p.project_id),
      });
    }
    return items;
  }, [activeProject, onInspectRepo, onNavigate, onRefresh, onRunDocAudit, onSelectProject, projects]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return actions;
    return actions.filter(
      (a) =>
        a.label.toLowerCase().includes(q) ||
        a.group.toLowerCase().includes(q) ||
        (a.hint && a.hint.toLowerCase().includes(q))
    );
  }, [actions, query]);

  if (!open) return null;

  const execSelected = (idx: number) => {
    const item = filtered[idx];
    if (!item) return;
    item.run();
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh] px-4">
      <div className="fixed inset-0 bg-black/75" onClick={onClose} />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        className="relative w-full max-w-xl bg-[#0a0b0e] border border-[#2a2f3d] rounded-md shadow-2xl overflow-hidden z-10"
      >
        <div className="flex items-center gap-2.5 px-3.5 py-2.5 border-b border-[#1d2028]">
          <Search className="w-4 h-4 text-[#8a909e]" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setSelectedIndex(0);
            }}
            onKeyDown={(e) => {
              if (e.key === 'Escape') onClose();
              else if (e.key === 'ArrowDown') {
                e.preventDefault();
                setSelectedIndex((i) => Math.min(filtered.length - 1, i + 1));
              } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setSelectedIndex((i) => Math.max(0, i - 1));
              } else if (e.key === 'Enter') {
                e.preventDefault();
                execSelected(selectedIndex);
              }
            }}
            placeholder="Jump to view, switch project, or run control-plane action..."
            className="w-full bg-transparent text-[13px] text-[#f4f4f5] placeholder-[#717784] focus:outline-none"
          />
          <span className="font-mono-data text-[10px] px-1.5 py-0.5 rounded border border-[#262a35] text-[#8a909e]">
            ESC
          </span>
        </div>

        <div className="max-h-80 overflow-y-auto py-1">
          {filtered.length === 0 ? (
            <div className="px-4 py-6 text-center text-[12px] text-[#8a909e]">No matching commands.</div>
          ) : (
            filtered.map((item, idx) => (
              <button
                key={item.id}
                type="button"
                onClick={() => execSelected(idx)}
                onMouseEnter={() => setSelectedIndex(idx)}
                className={`w-full px-3.5 py-2 flex items-center justify-between text-left text-[12.5px] ${
                  idx === selectedIndex ? 'bg-[#141720] text-[#f4f4f5]' : 'text-[#c4c7d0]'
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <span className="font-mono-data text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-[#07080a] border border-[#212530] text-[#8a909e]">
                    {item.group}
                  </span>
                  <span>{item.label}</span>
                </span>
                <span className="flex items-center gap-2 text-[11px] font-mono-data text-[#8a909e]">
                  {item.hint && <span>{item.hint}</span>}
                  <ArrowRight className="w-3.5 h-3.5" />
                </span>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
