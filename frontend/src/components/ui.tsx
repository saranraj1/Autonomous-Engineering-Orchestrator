import React, { useState } from 'react';
import { Check, Copy } from 'lucide-react';

export function StatusPill({
  label,
  tone = 'neutral',
  dot = false,
}: {
  label: string;
  tone?: 'neutral' | 'success' | 'warning' | 'danger' | 'info' | 'active';
  dot?: boolean;
}) {
  const styles: Record<string, string> = {
    neutral: 'bg-[#13151b] text-[#c4c7d0] border-[#262a35]',
    success: 'bg-[#071f13] text-[#4ade80] border-[#14532d]',
    warning: 'bg-[#1f1606] text-[#fbbf24] border-[#78350f]',
    danger: 'bg-[#220a0c] text-[#f87171] border-[#7f1d1d]',
    info: 'bg-[#0c1824] text-[#7dd3fc] border-[#1e3a5f]',
    active: 'bg-[#181b24] text-[#f4f4f5] border-[#3a4052]',
  };
  const dotColors: Record<string, string> = {
    neutral: 'bg-[#8a909e]',
    success: 'bg-[#22c55e]',
    warning: 'bg-[#f59e0b]',
    danger: 'bg-[#ef4444]',
    info: 'bg-[#38bdf8]',
    active: 'bg-[#22c55e]',
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-mono-data font-medium border ${styles[tone]}`}
    >
      {dot && <span className={`w-1.5 h-1.5 rounded-full ${dotColors[tone]}`} />}
      {label}
    </span>
  );
}

export function toneForStatus(status: string | null | undefined): 'neutral' | 'success' | 'warning' | 'danger' | 'info' | 'active' {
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

export function CopyButton({ value, label = 'Copy' }: { value: string; label?: string }) {
  const [copied, setCopied] = useState(false);

  const onCopy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard blocked in restricted headless environment
    }
  };

  return (
    <button
      type="button"
      onClick={onCopy}
      title={`${label} to clipboard`}
      aria-label={label}
      className="aeo-btn-secondary inline-flex items-center gap-1 px-2 py-1 text-[11px] text-[#c4c7d0] shrink-0"
    >
      {copied ? <Check className="w-3 h-3 text-[#4ade80]" /> : <Copy className="w-3 h-3" />}
      {copied ? <span>Copied</span> : null}
    </button>
  );
}

export function PanelHeader({
  icon,
  title,
  subtitle,
  right,
}: {
  icon?: React.ReactNode;
  title: string;
  subtitle?: string;
  right?: React.ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-3 px-4 py-3 border-b border-[#1d2028]">
      <div className="flex items-start gap-2.5 min-w-0">
        {icon && <div className="mt-0.5 text-[#a1a7b5] shrink-0">{icon}</div>}
        <div className="min-w-0">
          <h2 className="text-[14px] font-semibold text-[#f4f4f5] leading-snug">{title}</h2>
          {subtitle && <p className="text-[12px] text-[#8a909e] mt-0.5 leading-snug">{subtitle}</p>}
        </div>
      </div>
      {right && <div className="shrink-0 flex items-center gap-2">{right}</div>}
    </div>
  );
}

export function EmptyNotice({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="aeo-panel p-8 text-center flex flex-col items-center justify-center gap-3">
      <div className="text-[14px] font-medium text-[#f4f4f5]">{title}</div>
      <p className="text-[12px] text-[#8a909e] max-w-md">{description}</p>
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}
