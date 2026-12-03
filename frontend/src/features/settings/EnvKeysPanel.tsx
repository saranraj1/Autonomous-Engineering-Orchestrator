import { KeyRound, Trash2 } from 'lucide-react';
import { PanelHeader, StatusPill } from '../../components/ui';
import type { EnvEntry } from '../../types';

export function EnvKeysPanel({
  envEntries,
  envPath,
  draftValues,
  addKeyDrafts,
  onDraftChange,
  onAddKeyDraftChange,
  onRemovePoolKey,
}: {
  envEntries: EnvEntry[];
  envPath: string;
  draftValues: Record<string, string>;
  addKeyDrafts: Record<string, string>;
  onDraftChange: (key: string, val: string) => void;
  onAddKeyDraftChange: (key: string, val: string) => void;
  onRemovePoolKey: (key: string, idx: number) => void;
}) {
  const groups = Array.from(new Set(envEntries.map((e) => e.group)));

  return (
    <section className="aeo-panel">
      <PanelHeader
        icon={<KeyRound className="w-4 h-4" />}
        title="Environment Variables & API Key Pool Rotation"
        subtitle={`Active file: ${envPath}`}
      />
      <div className="p-4 space-y-5">
        {groups.map((grp) => (
          <div key={grp} className="space-y-2.5">
            <div className="font-mono-data text-[11px] uppercase tracking-wider text-[#8a909e] border-b border-[#171920] pb-1">
              {grp}
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              {envEntries
                .filter((e) => e.group === grp)
                .map((e) => (
                  <div key={e.key} className="aeo-well p-3 space-y-2">
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex-1 min-w-0">
                        <span className="font-mono-data text-[12px] font-semibold text-[#f4f4f5]">{e.key}</span>
                        <p className="text-[11.5px] text-[#8a909e] mt-0.5">{e.description}</p>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <StatusPill
                          label={e.is_set ? (e.secret ? `MASKED (${e.key_count || 1})` : 'CONFIGURED') : 'UNSET'}
                          tone={e.is_set ? 'success' : 'neutral'}
                        />
                      </div>
                    </div>

                    {e.secret && e.multi && e.key_pool_masked.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {e.key_pool_masked.map((masked, idx) => (
                          <span
                            key={`${e.key}-${idx}`}
                            className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded bg-[#050507] border border-[#242834] font-mono-data text-[11px] text-[#c4c7d0]"
                          >
                            <span>
                              #{idx + 1}: {masked}
                            </span>
                            <button
                              type="button"
                              title="Remove key slot"
                              onClick={() => onRemovePoolKey(e.key, idx)}
                              className="text-[#8a909e] hover:text-[#f87171]"
                            >
                              <Trash2 className="w-3 h-3" />
                            </button>
                          </span>
                        ))}
                      </div>
                    )}

                    {e.secret && !e.multi && e.masked_preview && (
                      <div className="font-mono-data text-[11px] text-[#8a909e]">
                        Stored preview: <span className="text-[#c4c7d0]">{e.masked_preview}</span>
                      </div>
                    )}

                    {e.secret && e.multi ? (
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        <input
                          type="password"
                          value={addKeyDrafts[e.key] || ''}
                          onChange={(ev) => onAddKeyDraftChange(e.key, ev.target.value)}
                          placeholder="Append new key(s) to pool..."
                          className="px-2.5 py-1.5 rounded bg-[#050507] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                        />
                        <input
                          type="password"
                          value={draftValues[e.key] || ''}
                          onChange={(ev) => onDraftChange(e.key, ev.target.value)}
                          placeholder="Or replace full comma-separated pool..."
                          className="px-2.5 py-1.5 rounded bg-[#050507] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                        />
                      </div>
                    ) : (
                      <input
                        type={e.secret ? 'password' : 'text'}
                        value={draftValues[e.key] || ''}
                        onChange={(ev) => onDraftChange(e.key, ev.target.value)}
                        placeholder={e.secret ? 'Enter new secret to rotate (leave blank to keep current)...' : e.default}
                        className="w-full px-2.5 py-1.5 rounded bg-[#050507] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                      />
                    )}
                  </div>
                ))}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
