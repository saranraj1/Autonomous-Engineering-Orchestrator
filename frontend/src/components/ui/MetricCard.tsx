import React from 'react';

export function MetricCard({
  label,
  value,
  sublabel,
  tone = 'default',
  icon,
}: {
  label: string;
  value: React.ReactNode;
  sublabel?: string;
  tone?: 'default' | 'success' | 'warning' | 'danger' | 'info';
  icon?: React.ReactNode;
}) {
  const valueColor: Record<string, string> = {
    default: 'text-[#f4f4f5]',
    success: 'text-[#4ade80]',
    warning: 'text-[#fbbf24]',
    danger: 'text-[#f87171]',
    info: 'text-[#7dd3fc]',
  };

  return (
    <div className="aeo-panel p-3.5 flex flex-col justify-between gap-1.5">
      <div className="flex items-center justify-between gap-2 text-[11px] uppercase tracking-wider text-[#8a909e]">
        <span>{label}</span>
        {icon && <span className="text-[#6b7280] shrink-0">{icon}</span>}
      </div>
      <div className={`text-[20px] font-semibold font-mono-data leading-tight ${valueColor[tone]}`}>
        {value}
      </div>
      {sublabel && <div className="text-[11px] text-[#8a909e] truncate">{sublabel}</div>}
    </div>
  );
}
