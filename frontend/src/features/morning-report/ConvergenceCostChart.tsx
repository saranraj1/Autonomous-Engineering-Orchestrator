import type { DossierTaskCard } from '../../types';

export function ConvergenceCostChart({ tasks }: { tasks: DossierTaskCard[] }) {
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
