export type StatusTone = 'neutral' | 'success' | 'warning' | 'danger' | 'info' | 'active';

const TONE_STYLES: Record<StatusTone, string> = {
  neutral: 'bg-[#13151b] text-[#c4c7d0] border-[#262a35]',
  success: 'bg-[#071f13] text-[#4ade80] border-[#14532d]',
  warning: 'bg-[#1f1606] text-[#fbbf24] border-[#78350f]',
  danger: 'bg-[#220a0c] text-[#f87171] border-[#7f1d1d]',
  info: 'bg-[#0c1824] text-[#7dd3fc] border-[#1e3a5f]',
  active: 'bg-[#181b24] text-[#f4f4f5] border-[#3a4052]',
};

const DOT_COLORS: Record<StatusTone, string> = {
  neutral: 'bg-[#8a909e]',
  success: 'bg-[#22c55e]',
  warning: 'bg-[#f59e0b]',
  danger: 'bg-[#ef4444]',
  info: 'bg-[#38bdf8]',
  active: 'bg-[#22c55e]',
};

export function StatusPill({
  label,
  tone = 'neutral',
  dot = false,
}: {
  label: string;
  tone?: StatusTone;
  dot?: boolean;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-mono-data font-medium border ${TONE_STYLES[tone]}`}
    >
      {dot && <span className={`w-1.5 h-1.5 rounded-full ${DOT_COLORS[tone]}`} />}
      {label}
    </span>
  );
}

export function toneForStatus(status: string | null | undefined): StatusTone {
  const s = (status || '').toUpperCase();
  if (
    ['PASS', 'PASSED', 'VERIFIED', 'APPROVED', 'COMPLETED', 'INTEGRATED', 'READY_FOR_INTEGRATION', 'CLOSED', 'REPAIRED', 'ACTIVE / HEALTHY', 'HEALTHY', 'CLEAN'].some(
      (k) => s.includes(k)
    )
  ) {
    return 'success';
  }
  if (['RUNNING', 'EXECUTING', 'ACTIVE'].some((k) => s === k || s.startsWith(k))) {
    return 'info';
  }
  if (['PENDING', 'DRAFT', 'STANDBY', 'WARNING', 'PAUSED', 'AWAITING_APPROVAL', 'HALF_OPEN'].some((k) => s.includes(k))) {
    return 'warning';
  }
  if (['FAIL', 'FAILED', 'ERROR', 'REJECTED', 'BLOCKED', 'CLASS_C', 'CONFLICT', 'OPEN', 'UNREACHABLE', 'AUTH_ERROR'].some((k) => s.includes(k))) {
    return 'danger';
  }
  return 'neutral';
}
