export function DiffViewer({ diffText }: { diffText: string }) {
  if (!diffText.trim()) {
    return (
      <div className="p-3 rounded bg-[#050608] border border-[#1a1d26] text-[11.5px] font-mono-data text-[#8a909e]">
        No unified diff excerpt available for this task.
      </div>
    );
  }
  const lines = diffText.split('\n');
  return (
    <pre className="p-3 rounded bg-[#050608] border border-[#1a1d26] max-h-[380px] overflow-auto font-mono-data text-[11.5px] leading-relaxed">
      {lines.map((line, idx) => {
        let cls = 'text-[#cbd5e1]';
        if (line.startsWith('+++') || line.startsWith('---') || line.startsWith('diff --git')) {
          cls = 'text-[#93c5fd] font-semibold';
        } else if (line.startsWith('@@')) {
          cls = 'text-[#38bdf8] bg-[#0c1824]/60 block px-1 -mx-1';
        } else if (line.startsWith('+')) {
          cls = 'text-[#86efac] bg-[#071f13]/65 block px-1 -mx-1';
        } else if (line.startsWith('-')) {
          cls = 'text-[#fca5a5] bg-[#220a0c]/65 block px-1 -mx-1';
        }
        return (
          <span key={idx} className={cls}>
            {line}
            {'\n'}
          </span>
        );
      })}
    </pre>
  );
}
