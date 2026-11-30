import React, { useEffect, useId, useState } from 'react';
import mermaid from 'mermaid';

let mermaidInitialized = false;

function ensureMermaidInit() {
  if (mermaidInitialized) return;
  mermaid.initialize({
    startOnLoad: false,
    theme: 'dark',
    securityLevel: 'strict',
    fontFamily: 'Inter, JetBrains Mono, ui-sans-serif, system-ui, sans-serif',
    flowchart: { htmlLabels: true, curve: 'basis' },
  });
  mermaidInitialized = true;
}

interface MermaidDiagramProps {
  code: string;
  className?: string;
}

export const MermaidDiagram: React.FC<MermaidDiagramProps> = ({ code, className = '' }) => {
  const reactId = useId().replace(/:/g, '_');
  const [svg, setSvg] = useState<string>('');
  const [error, setError] = useState<string | null>(null);
  const [showRaw, setShowRaw] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const trimmed = (code || '').trim();
    if (!trimmed) {
      setSvg('');
      setError('No Mermaid diagram source provided.');
      return;
    }

    ensureMermaidInit();
    const renderId = `aeo_mmd_${reactId}_${Date.now()}`;

    mermaid
      .render(renderId, trimmed)
      .then((res) => {
        if (cancelled) return;
        setSvg(res.svg);
        setError(null);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const msg = err instanceof Error ? err.message : String(err);
        setError(msg || 'Failed to render Mermaid diagram.');
        setSvg('');
      });

    return () => {
      cancelled = true;
    };
  }, [code, reactId]);

  return (
    <div className={`rounded bg-[#050608] border border-[#1a1d26] overflow-hidden ${className}`}>
      <div className="flex items-center justify-between px-3 py-1.5 border-b border-[#141720] bg-[#0a0c12]">
        <span className="font-mono-data text-[10.5px] text-[#8a909e]">
          {error ? 'Mermaid render fallback' : 'Rendered Mermaid SVG'}
        </span>
        <button
          type="button"
          onClick={() => setShowRaw((v) => !v)}
          className="px-2 py-0.5 rounded text-[10.5px] font-mono-data text-[#9ca3af] hover:text-[#e4e4e7] border border-[#1d2028] bg-[#050608] cursor-pointer"
        >
          {showRaw ? 'View Diagram' : 'View Source'}
        </button>
      </div>

      {showRaw || error ? (
        <div className="p-3 space-y-2 max-h-[360px] overflow-auto">
          {error && (
            <div className="text-[11px] font-mono-data text-[#fca5a5] bg-[#1f1215] border border-[#4c1d24] rounded px-2.5 py-1.5">
              Mermaid parse error: {error}
            </div>
          )}
          <pre className="font-mono-data text-[11.5px] text-[#c4c7d0] whitespace-pre-wrap">{code}</pre>
        </div>
      ) : (
        <div
          className="p-4 max-h-[420px] overflow-auto flex items-center justify-center [&>svg]:max-w-full [&>svg]:h-auto"
          // eslint-disable-next-line react/no-danger
          dangerouslySetInnerHTML={{ __html: svg }}
        />
      )}
    </div>
  );
};
