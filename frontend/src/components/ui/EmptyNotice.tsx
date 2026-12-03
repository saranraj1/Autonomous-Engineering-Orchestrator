import React from 'react';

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
