import { Plus, Sliders } from 'lucide-react';
import { PanelHeader } from '../../components/ui';

export function CustomModelsPanel({
  modelsConfigPath,
  endpointsCount,
  epName,
  epProvider,
  epModelId,
  epBaseUrl,
  epNewKey,
  savingModel,
  onNameChange,
  onProviderChange,
  onModelIdChange,
  onBaseUrlChange,
  onNewKeyChange,
  onSaveModel,
}: {
  modelsConfigPath: string;
  endpointsCount: number;
  epName: string;
  epProvider: string;
  epModelId: string;
  epBaseUrl: string;
  epNewKey: string;
  savingModel: boolean;
  onNameChange: (v: string) => void;
  onProviderChange: (v: string) => void;
  onModelIdChange: (v: string) => void;
  onBaseUrlChange: (v: string) => void;
  onNewKeyChange: (v: string) => void;
  onSaveModel: () => Promise<void>;
}) {
  return (
    <section className="aeo-panel max-w-3xl">
      <PanelHeader
        icon={<Sliders className="w-4 h-4" />}
        title="Custom Endpoint Config (models.json)"
        subtitle={`Registry file: ${modelsConfigPath} (${endpointsCount} endpoints active)`}
      />
      <div className="p-4 space-y-3">
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="block text-[10.5px] text-[#8a909e] mb-1">Endpoint Name</label>
            <input
              value={epName}
              onChange={(e) => onNameChange(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
            />
          </div>
          <div>
            <label className="block text-[10.5px] text-[#8a909e] mb-1">Provider</label>
            <input
              value={epProvider}
              onChange={(e) => onProviderChange(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
            />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="block text-[10.5px] text-[#8a909e] mb-1">Model ID</label>
            <input
              value={epModelId}
              onChange={(e) => onModelIdChange(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
            />
          </div>
          <div>
            <label className="block text-[10.5px] text-[#8a909e] mb-1">Base URL</label>
            <input
              value={epBaseUrl}
              onChange={(e) => onBaseUrlChange(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
            />
          </div>
        </div>

        <div>
          <label className="block text-[10.5px] text-[#8a909e] mb-1">Add API Key (write-only)</label>
          <input
            type="password"
            value={epNewKey}
            onChange={(e) => onNewKeyChange(e.target.value)}
            placeholder="Optional key to append to endpoint key pool..."
            className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
          />
        </div>

        <button
          type="button"
          disabled={savingModel || !epName.trim() || !epModelId.trim()}
          onClick={() => void onSaveModel()}
          className="aeo-btn-secondary px-4 py-2 text-[12px] inline-flex items-center justify-center gap-1.5"
        >
          <Plus className="w-3.5 h-3.5" />
          <span>{savingModel ? 'Writing models.json...' : 'Upsert Endpoint in models.json'}</span>
        </button>
      </div>
    </section>
  );
}
