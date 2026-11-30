import { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  Cpu,
  Download,
  FileCode2,
  FileText,
  FolderGit2,
  GitBranch,
  GitMerge,
  Layers,
  Printer,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Terminal,
  Wrench,
} from 'lucide-react';
import { CopyButton, PanelHeader, StatusPill, toneForStatus } from '../components/ui';
import { MermaidDiagram } from '../components/MermaidDiagram';
import type {
  DossierTaskCard,
  MorningReportResponse,
  ProjectSummary,
  WorkbenchRoute,
} from '../types';

interface MorningReportViewProps {
  activeProject: ProjectSummary | null;
  reportData: MorningReportResponse | null;
  busy: string | null;
  onGenerateReport: () => Promise<void>;
  onNavigate: (r: WorkbenchRoute) => void;
  onIntegrateAll?: () => Promise<void>;
}

type DiagramTab = 'dag' | 'convergence' | 'sequence' | 'mermaid';
type TaskFilter = 'all' | 'repaired' | 'diffs' | 'failed';

function DiffViewer({ diffText }: { diffText: string }) {
  if (!diffText.trim()) {
    return (
      <div className="p-3 rounded bg-[#050608] border border-[#1a1d26] text-[11.5px] font-mono-data text-[#8a909e]">
        No unified diff excerpt available for this task.
      </div>
    );
  }
  const lines = diffText.split('\n');
  return (
    <pre className="p-3 rounded bg-[#050608] border border-[#1a1d26] max-h-[380px] overflow-auto font-mono-data text-[11.5px] leading-relaxed">
      {lines.map((line, idx) => {
        let cls = 'text-[#cbd5e1]';
        if (line.startsWith('+++') || line.startsWith('---') || line.startsWith('diff --git')) {
          cls = 'text-[#93c5fd] font-semibold';
        } else if (line.startsWith('@@')) {
          cls = 'text-[#38bdf8] bg-[#0c1824]/60 block px-1 -mx-1';
        } else if (line.startsWith('+')) {
          cls = 'text-[#86efac] bg-[#071f13]/65 block px-1 -mx-1';
        } else if (line.startsWith('-')) {
          cls = 'text-[#fca5a5] bg-[#220a0c]/65 block px-1 -mx-1';
        }
        return (
          <span key={idx} className={cls}>
            {line}
            {'\n'}
          </span>
        );
      })}
    </pre>
  );
}

function InteractiveDagSvg({
  tasks,
  edges,
  selectedTaskId,
  onSelectTask,
}: {
  tasks: DossierTaskCard[];
  edges: Array<{ source: string; target: string }>;
  selectedTaskId: string | null;
  onSelectTask: (tid: string) => void;
}) {
  const layout = useMemo(() => {
    // Compute topological level directly from dependencies so chained tasks flow cleanly left-to-right
    const depsMap = new Map<string, string[]>();
    for (const t of tasks) {
      depsMap.set(t.task_id, [...(t.dependencies || [])]);
    }
    for (const e of edges) {
      const arr = depsMap.get(e.target) || [];
      if (!arr.includes(e.source)) arr.push(e.source);
      depsMap.set(e.target, arr);
    }
    const memoLevel = new Map<string, number>();
    const getLevel = (tid: string, visiting = new Set<string>()): number => {
      if (memoLevel.has(tid)) return memoLevel.get(tid)!;
      if (visiting.has(tid)) return 0;
      visiting.add(tid);
      const deps = depsMap.get(tid) || [];
      const lvl = deps.length === 0 ? 0 : Math.max(...deps.map((d) => getLevel(d, visiting) + 1));
      visiting.delete(tid);
      memoLevel.set(tid, lvl);
      return lvl;
    };

    const byTier = new Map<number, DossierTaskCard[]>();
    for (const t of tasks) {
      const tier = Math.max(getLevel(t.task_id), Number.isFinite(t.tier) && t.tier > 1 ? t.tier - 1 : 0);
      const list = byTier.get(tier) || [];
      list.push(t);
      byTier.set(tier, list);
    }
    const sortedTiers = Array.from(byTier.keys()).sort((a, b) => a - b);
    const maxRows = Math.max(1, ...sortedTiers.map((k) => (byTier.get(k) || []).length));
    const nodeW = 240;
    const nodeH = 92;
    const colGap = 48;
    const rowGap = 24;
    const padX = 20;
    const padY = 24;

    const coords = new Map<string, { x: number; y: number }>();
    sortedTiers.forEach((tierVal, colIdx) => {
      const group = byTier.get(tierVal) || [];
      const colHeight = group.length * nodeH + Math.max(0, group.length - 1) * rowGap;
      const fullHeight = maxRows * nodeH + Math.max(0, maxRows - 1) * rowGap;
      const yOffset = Math.round((fullHeight - colHeight) / 2);
      group.forEach((t, rowIdx) => {
        coords.set(t.task_id, {
          x: padX + colIdx * (nodeW + colGap),
          y: padY + yOffset + rowIdx * (nodeH + rowGap),
        });
      });
    });

    const width = Math.max(760, padX * 2 + sortedTiers.length * nodeW + Math.max(0, sortedTiers.length - 1) * colGap);
    const height = Math.max(180, padY * 2 + maxRows * nodeH + Math.max(0, maxRows - 1) * rowGap);
    return { coords, memoLevel, nodeW, nodeH, width, height };
  }, [tasks, edges]);

  if (!tasks.length) {
    return (
      <div className="p-8 text-center text-[12px] text-[#8a909e]">
        No tasks present in the active graph to diagram.
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-md border border-[#1b202c] bg-[#06070a] p-2">
      <svg
        viewBox={`0 0 ${layout.width} ${layout.height}`}
        className="w-full min-w-[660px]"
        style={{ height: `${Math.min(380, Math.max(200, layout.height))}px` }}
        role="img"
        aria-label="Execution Dependency Architecture DAG"
      >
        <defs>
          <pattern id="aeo-grid" width="20" height="20" patternUnits="userSpaceOnUse">
            <circle cx="1" cy="1" r="0.9" fill="#1e2432" />
          </pattern>
          <marker id="dag-arrow" markerWidth="8" markerHeight="8" refX="7" refY="3.5" orient="auto">
            <path d="M0,0 L0,7 L8,3.5 z" fill="#64748b" />
          </marker>
          <marker id="dag-arrow-hi" markerWidth="8" markerHeight="8" refX="7" refY="3.5" orient="auto">
            <path d="M0,0 L0,7 L8,3.5 z" fill="#38bdf8" />
          </marker>
        </defs>
        <rect width={layout.width} height={layout.height} fill="url(#aeo-grid)" rx="6" />

        {edges.map((e, i) => {
          const p1 = layout.coords.get(e.source);
          const p2 = layout.coords.get(e.target);
          if (!p1 || !p2) return null;
          const x1 = p1.x + layout.nodeW;
          const y1 = p1.y + layout.nodeH / 2;
          const x2 = p2.x - 4;
          const y2 = p2.y + layout.nodeH / 2;
          const cx = (x1 + x2) / 2;
          const highlighted = selectedTaskId === e.source || selectedTaskId === e.target;
          return (
            <path
              key={`${e.source}-${e.target}-${i}`}
              d={`M ${x1} ${y1} C ${cx} ${y1}, ${cx} ${y2}, ${x2} ${y2}`}
              fill="none"
              stroke={highlighted ? '#38bdf8' : '#475569'}
              strokeWidth={highlighted ? 2.2 : 1.6}
              markerEnd={highlighted ? 'url(#dag-arrow-hi)' : 'url(#dag-arrow)'}
            />
          );
        })}

        {tasks.map((t) => {
          const pos = layout.coords.get(t.task_id);
          if (!pos) return null;
          const isFailed = t.status === 'FAILED' || t.status === 'INTEGRATION_CONFLICT';
          const isRepaired = t.was_repaired;
          const isSelected = selectedTaskId === t.task_id;
          const stroke = isSelected
            ? '#38bdf8'
            : isFailed
            ? '#ef4444'
            : isRepaired
            ? '#f59e0b'
            : '#22c55e';
          const fill = isFailed ? '#1d0d11' : isRepaired ? '#1c1509' : '#0a1912';
          const pillBg = isFailed ? '#3f1218' : isRepaired ? '#3a2709' : '#0d311f';
          const pillText = isFailed ? '#fca5a5' : isRepaired ? '#fde68a' : '#86efac';
          const badgeLabel = isRepaired
            ? `${t.attempt_count} att • Self-Repaired`
            : `${t.attempt_count} att • ${t.status}`;

          return (
            <g
              key={t.task_id}
              className="cursor-pointer"
              onClick={() => onSelectTask(t.task_id)}
              tabIndex={0}
              role="button"
              aria-label={`Inspect ${t.task_id}: ${t.title}`}
              onKeyDown={(ev) => {
                if (ev.key === 'Enter' || ev.key === ' ') {
                  ev.preventDefault();
                  onSelectTask(t.task_id);
                }
              }}
            >
              <rect
                x={pos.x}
                y={pos.y}
                width={layout.nodeW}
                height={layout.nodeH}
                rx="8"
                fill={fill}
                stroke={stroke}
                strokeWidth={isSelected ? 2.4 : 1.5}
              />
              <text
                x={pos.x + 12}
                y={pos.y + 21}
                fill="#7dd3fc"
                fontFamily="ui-monospace, monospace"
                fontSize="11"
                fontWeight="700"
              >
                {t.task_id} • L{(layout.memoLevel.get(t.task_id) ?? 0) + 1}
              </text>
              <text
                x={pos.x + layout.nodeW - 12}
                y={pos.y + 21}
                textAnchor="end"
                fill={t.verification_passed ? '#4ade80' : '#f87171'}
                fontFamily="ui-monospace, monospace"
                fontSize="10.5"
                fontWeight="700"
              >
                {t.verification_passed ? 'PASS' : t.verification_status}
              </text>
              <text
                x={pos.x + 12}
                y={pos.y + 42}
                fill="#f4f4f5"
                fontFamily="Inter, sans-serif"
                fontSize="12"
                fontWeight="600"
              >
                {(t.title || t.task_id).length > 26
                  ? `${(t.title || t.task_id).slice(0, 24)}…`
                  : t.title || t.task_id}
              </text>
              <rect x={pos.x + 12} y={pos.y + 55} width={layout.nodeW - 24} height="22" rx="4" fill={pillBg} />
              <text
                x={pos.x + 18}
                y={pos.y + 70}
                fill={pillText}
                fontFamily="ui-monospace, monospace"
                fontSize="10.5"
                fontWeight="600"
              >
                {badgeLabel.slice(0, 30)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function ConvergenceCostChart({ tasks }: { tasks: DossierTaskCard[] }) {
  if (!tasks.length) {
    return <div className="p-6 text-center text-[12px] text-[#8a909e]">No task telemetry available.</div>;
  }
  const maxAttempts = Math.max(3, ...tasks.map((t) => t.attempt_count));
  const maxCost = Math.max(0.001, ...tasks.map((t) => t.cost_usd));
  const colW = 104;
  const width = Math.max(580, tasks.length * colW + 84);
  const height = 220;
  const plotBottom = 166;
  const plotTop = 32;
  const plotH = plotBottom - plotTop;

  const costPoints = tasks
    .map((t, idx) => {
      const cx = 64 + idx * colW + 20;
      const cy = plotBottom - Math.round((t.cost_usd / maxCost) * (plotH - 12));
      return `${cx},${cy}`;
    })
    .join(' ');

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto rounded-md border border-[#1b202c] bg-[#06070a] p-2">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="w-full min-w-[560px]"
          style={{ height: '220px' }}
          role="img"
          aria-label="Attempt convergence and USD cost per task"
        >
          {[0, 0.5, 1].map((frac) => {
            const y = Math.round(plotBottom - frac * plotH);
            const label = Math.round(frac * maxAttempts);
            return (
              <g key={frac}>
                <line x1="44" y1={y} x2={width - 20} y2={y} stroke="#1a202e" strokeDasharray="3 3" />
                <text x="36" y={y + 4} textAnchor="end" fill="#7c8494" fontFamily="monospace" fontSize="10">
                  {label}
                </text>
              </g>
            );
          })}

          {tasks.map((t, idx) => {
            const bx = 54 + idx * colW;
            const barH = Math.max(6, Math.round((t.attempt_count / maxAttempts) * plotH));
            const by = plotBottom - barH;
            const fill =
              t.status === 'FAILED'
                ? '#ef4444'
                : t.was_repaired
                ? '#f59e0b'
                : '#38bdf8';
            return (
              <g key={t.task_id}>
                <rect x={bx} y={by} width="28" height={barH} rx="4" fill={fill} fillOpacity="0.88" />
                <text x={bx + 14} y={by - 6} textAnchor="middle" fill="#e5e7eb" fontFamily="monospace" fontSize="10">
                  {t.attempt_count}x
                </text>
                <text x={bx + 14} y={plotBottom + 16} textAnchor="middle" fill="#d1d5db" fontFamily="monospace" fontSize="10.5">
                  {t.task_id}
                </text>
                <text x={bx + 14} y={plotBottom + 31} textAnchor="middle" fill="#7c8494" fontFamily="monospace" fontSize="9.5">
                  ${t.cost_usd.toFixed(4)}
                </text>
              </g>
            );
          })}

          {tasks.length > 1 && (
            <polyline fill="none" stroke="#22c55e" strokeWidth="2" points={costPoints} />
          )}
          {tasks.map((t, idx) => {
            const cx = 64 + idx * colW + 20;
            const cy = plotBottom - Math.round((t.cost_usd / maxCost) * (plotH - 12));
            return <circle key={`pt-${t.task_id}`} cx={cx} cy={cy} r="3.5" fill="#22c55e" />;
          })}
        </svg>
      </div>

      {/* Companion WCAG accessible data table */}
      <div className="overflow-x-auto rounded border border-[#1d2028]">
        <table className="w-full text-left text-[11.5px]">
          <thead className="bg-[#07080a] border-b border-[#1d2028] font-mono-data text-[10px] uppercase text-[#8a909e]">
            <tr>
              <th className="px-3 py-2">Task</th>
              <th className="px-3 py-2">Model Routed</th>
              <th className="px-3 py-2">Attempts</th>
              <th className="px-3 py-2">Tokens (In / Out)</th>
              <th className="px-3 py-2">Latency</th>
              <th className="px-3 py-2">Cost USD</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#161922] font-mono-data">
            {tasks.map((t) => (
              <tr key={`row-${t.task_id}`} className="hover:bg-[#0d1017]">
                <td className="px-3 py-1.5 text-[#7dd3fc]">{t.task_id}</td>
                <td className="px-3 py-1.5 text-[#c4c7d0]">{t.provider_used || 'n/a'} / {t.model_used || 'n/a'}</td>
                <td className="px-3 py-1.5 text-[#f4f4f5]">{t.attempt_count} / {t.max_attempts}</td>
                <td className="px-3 py-1.5 text-[#cbd5e1]">{t.input_tokens.toLocaleString()} / {t.output_tokens.toLocaleString()}</td>
                <td className="px-3 py-1.5 text-[#9ca3af]">{(t.latency_ms / 1000).toFixed(1)}s</td>
                <td className="px-3 py-1.5 text-[#4ade80]">${t.cost_usd.toFixed(4)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function MorningReportView({
  activeProject,
  reportData,
  busy,
  onGenerateReport,
  onNavigate,
  onIntegrateAll,
}: MorningReportViewProps) {
  const [diagramTab, setDiagramTab] = useState<DiagramTab>('dag');
  const [taskFilter, setTaskFilter] = useState<TaskFilter>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [expandedTasks, setExpandedTasks] = useState<Record<string, boolean>>({});
  const [showSpec, setShowSpec] = useState(false);
  const [mermaidKey, setMermaidKey] = useState<'dag_mermaid' | 'repair_sequence_mermaid' | 'cost_chart_mermaid'>('dag_mermaid');
  const [signOffState, setSignOffState] = useState<Record<string, boolean>>({});

  const dossier = reportData?.dossier || null;

  // Auto-generate when user opens Morning Dossier for an active project if missing
  useEffect(() => {
    if (activeProject && !reportData && busy !== 'report') {
      void onGenerateReport();
    }
  }, [activeProject?.project_id]);

  // Expand first repaired or failed task by default for instant review signal
  useEffect(() => {
    if (!dossier) return;
    const init: Record<string, boolean> = {};
    const target =
      dossier.tasks.find((t) => t.status === 'FAILED' || t.was_repaired) || dossier.tasks[0];
    if (target) {
      init[target.task_id] = true;
      setSelectedTaskId(target.task_id);
    }
    setExpandedTasks(init);

    const storageKey = `aeo_signoff_${dossier.project.id}_v${dossier.graph.version}`;
    try {
      const saved = window.localStorage.getItem(storageKey);
      if (saved) {
        setSignOffState(JSON.parse(saved));
      } else {
        const defaults: Record<string, boolean> = {};
        for (const item of dossier.review_checklist) {
          defaults[item.id] = item.checked;
        }
        setSignOffState(defaults);
      }
    } catch {
      // Ignore storage error
    }
  }, [dossier?.project.id, dossier?.graph.version, dossier?.generated_at]);

  const toggleChecklistItem = (id: string) => {
    if (!dossier) return;
    const next = { ...signOffState, [id]: !signOffState[id] };
    setSignOffState(next);
    try {
      window.localStorage.setItem(
        `aeo_signoff_${dossier.project.id}_v${dossier.graph.version}`,
        JSON.stringify(next)
      );
    } catch {
      // Ignore storage error
    }
  };

  const filteredTasks = useMemo(() => {
    if (!dossier) return [];
    return dossier.tasks.filter((t) => {
      if (taskFilter === 'repaired' && !t.was_repaired) return false;
      if (taskFilter === 'diffs' && !t.diff_excerpt && t.changed_files.length === 0) return false;
      if (taskFilter === 'failed' && t.status !== 'FAILED' && t.failures.length === 0) return false;
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase();
        const hit =
          t.task_id.toLowerCase().includes(q) ||
          t.title.toLowerCase().includes(q) ||
          t.changed_files.some((fp) => fp.toLowerCase().includes(q));
        if (!hit) return false;
      }
      return true;
    });
  }, [dossier, taskFilter, searchQuery]);

  const selectAndScrollTask = (tid: string) => {
    setSelectedTaskId(tid);
    setTaskFilter('all');
    setExpandedTasks((prev) => ({ ...prev, [tid]: true }));
    window.setTimeout(() => {
      const el = document.getElementById(`dossier-task-${tid}`);
      el?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 50);
  };

  const downloadBlob = (content: string, filename: string, mime: string) => {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  const openHtmlInNewTab = () => {
    if (!reportData?.html) return;
    const blob = new Blob([reportData.html], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    window.open(url, '_blank', 'noopener,noreferrer');
  };

  if (!activeProject) {
    return (
      <div className="aeo-panel p-8 text-center text-[13px] text-[#8a909e]">
        Select or create a project to generate its Morning Engineering Dossier.
      </div>
    );
  }

  if (!dossier) {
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

  const m = dossier.metrics;
  const g = dossier.graph;
  const p = dossier.project;
  const budgetPct = m.budget_limit_usd > 0 ? Math.min(100, (m.actual_spend_usd / m.budget_limit_usd) * 100) : 0;
  const readyForIntegCount = dossier.tasks.filter((t) => t.status === 'READY_FOR_INTEGRATION').length;
  const completedSignOffs = dossier.review_checklist.filter((c) => Boolean(signOffState[c.id])).length;

  return (
    <div className="space-y-4">
      {/* 1. Executive Dossier Header & Exports */}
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
              onClick={() => downloadBlob(reportData!.markdown, reportData!.filename, 'text/markdown;charset=utf-8')}
              className="aeo-btn-secondary px-2.5 py-1.5 text-[12px] inline-flex items-center gap-1.5 cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" />
              <span>Download .md</span>
            </button>
            {reportData?.html && (
              <>
                <button
                  type="button"
                  onClick={() =>
                    downloadBlob(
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
                  onClick={openHtmlInNewTab}
                  className="aeo-btn-secondary px-2.5 py-1.5 text-[12px] inline-flex items-center gap-1.5 cursor-pointer"
                >
                  <Printer className="w-3.5 h-3.5" />
                  <span>Open Print/PDF</span>
                </button>
              </>
            )}
          </div>
        </div>

        {/* Collapsible Project Spec */}
        <div className="border-t border-[#1a1d26] pt-2.5 flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => setShowSpec((s) => !s)}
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

      {/* 2. KPI Telemetry Strip */}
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

      {Array.isArray((dossier as unknown as { deferred_tasks?: unknown[] }).deferred_tasks) &&
        ((dossier as unknown as { deferred_tasks?: Array<{ task_id: string; title: string; is_required: boolean; shortfall_usd: number; shortfall_tokens: number; reason: string }> }).deferred_tasks || []).length > 0 && (
          <section className="aeo-panel border-amber-500/35 bg-amber-950/15 p-4 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-[12.5px] font-semibold text-amber-300">
                Budget-Deferred &amp; Resumable Work ({((dossier as unknown as { deferred_tasks: unknown[] }).deferred_tasks).length} task(s))
              </div>
              <span className="font-mono-data text-[11px] text-amber-200/80">
                Raise project USD/token cap in Models &amp; Routing and click Resume Execution
              </span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
              {((dossier as unknown as { deferred_tasks: Array<{ task_id: string; title: string; is_required: boolean; shortfall_usd: number; shortfall_tokens: number; reason: string }> }).deferred_tasks).map((d) => (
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

      {/* 3. Overnight Executive TL;DR + Interactive Diagram Studio */}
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
                    onClick={() => setDiagramTab(tab.id)}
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
                  onSelectTask={selectAndScrollTask}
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
                        onClick={() => setMermaidKey(opt.k)}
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

        {/* Right: Executive TL;DR & Sign-Off Checklist */}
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
              {dossier.review_checklist.map((chk) => {
                const isChecked = Boolean(signOffState[chk.id]);
                return (
                  <label
                    key={chk.id}
                    className="flex items-start gap-2.5 p-2 rounded border border-[#1a1d26] bg-[#0a0c11] hover:border-[#2a3142] cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={isChecked}
                      onChange={() => toggleChecklistItem(chk.id)}
                      className="mt-0.5 accent-[#22c55e] cursor-pointer"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="text-[12px] font-medium text-[#f4f4f5]">{chk.label}</div>
                      <div className="font-mono-data text-[10.5px] text-[#8a909e]">{chk.detail}</div>
                    </div>
                  </label>
                );
              })}

              <div className="pt-2 flex flex-wrap gap-2">
                {readyForIntegCount > 0 && onIntegrateAll ? (
                  <button
                    type="button"
                    disabled={Boolean(busy)}
                    onClick={onIntegrateAll}
                    className="aeo-btn-primary w-full py-2 px-3 text-[12px] inline-flex items-center justify-center gap-1.5 cursor-pointer"
                  >
                    <GitMerge className="w-3.5 h-3.5" />
                    <span>Approve &amp; Integrate {readyForIntegCount} Ready Branch(es) to {p.target_branch}</span>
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

      {/* 4. Repository Changed Files Inventory */}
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
                            onClick={() => selectAndScrollTask(tid)}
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

      {/* 5. Human Review & Per-Task Evidence Deck */}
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
                  onChange={(e) => setSearchQuery(e.target.value)}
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
                    onClick={() => setTaskFilter(f.id)}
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
                  onClick={() =>
                    setExpandedTasks((prev) => ({ ...prev, [t.task_id]: !prev[t.task_id] }))
                  }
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
    </div>
  );
}
