import React from 'react';
import { X } from 'lucide-react';

export function Modal({
  open,
  title,
  onClose,
  children,
  footer,
  maxWidthClass = 'max-w-lg',
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  footer?: React.ReactNode;
  maxWidthClass?: string;
}) {
  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div className={`aeo-panel w-full ${maxWidthClass} overflow-hidden shadow-2xl`}>
        <div className="flex items-center justify-between px-4 py-3 border-b border-[#1d2028]">
          <h3 className="text-[14px] font-semibold text-[#f4f4f5]">{title}</h3>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="text-[#8a909e] hover:text-[#f4f4f5] p-1 rounded"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="p-4 max-h-[75vh] overflow-y-auto">{children}</div>
        {footer && (
          <div className="px-4 py-3 border-t border-[#1d2028] flex items-center justify-end gap-2">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}
