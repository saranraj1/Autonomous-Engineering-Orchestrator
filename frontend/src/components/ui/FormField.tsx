import React from 'react';

export function FormField({
  label,
  hint,
  error,
  children,
}: {
  label: string;
  hint?: string;
  error?: string | null;
  children: React.ReactNode;
}) {
  return (
    <label className="block space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[12px] font-medium text-[#d1d5db]">{label}</span>
        {hint && <span className="text-[11px] text-[#6b7280]">{hint}</span>}
      </div>
      {children}
      {error && <p className="text-[11px] text-[#f87171]">{error}</p>}
    </label>
  );
}
