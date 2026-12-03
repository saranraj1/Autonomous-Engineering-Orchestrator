import { useMemo } from 'react';
import type { DossierTaskCard } from '../../types';

export function InteractiveDagSvg({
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
