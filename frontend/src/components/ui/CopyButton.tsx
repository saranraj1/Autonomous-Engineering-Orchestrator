import { useState } from 'react';
import { Check, Copy } from 'lucide-react';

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
