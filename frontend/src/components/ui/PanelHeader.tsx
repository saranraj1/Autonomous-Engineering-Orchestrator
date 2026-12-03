import React from 'react';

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
