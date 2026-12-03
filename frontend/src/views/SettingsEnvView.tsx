import { Save } from 'lucide-react';
import type { BudgetStrategy } from '../budgetTypes';
import { ConstitutionPanel } from '../features/settings/ConstitutionPanel';
import { CustomModelsPanel } from '../features/settings/CustomModelsPanel';
import { EnvKeysPanel } from '../features/settings/EnvKeysPanel';
import { ProjectPreferencesPanel } from '../features/settings/ProjectPreferencesPanel';
import { useSettingsEnv } from '../features/settings/useSettingsEnv';
import type { ConstitutionAudit, EndpointSummary, EnvEntry, ProjectSummary } from '../types';

interface SettingsEnvViewProps {
  activeProject: ProjectSummary | null;
  constitution: ConstitutionAudit | null;
  envEntries: EnvEntry[];
  envPath: string;
  modelsConfigPath: string;
  endpoints: EndpointSummary[];
  onSaveEnv: (
    updates: Array<{
      key: string;
      value?: string | null;
      add_keys?: string[];
      remove_masked_indices?: number[];
      clear?: boolean;
    }>
  ) => Promise<void>;
  onSaveModelEndpoint: (ep: {
    name: string;
    provider: string;
    model_id: string;
    base_url: string | null;
    new_api_keys: string[];
    replace_keys: boolean;
    temperature: number;
    max_tokens: number;
  }) => Promise<void>;
  onSaveProjectSettings: (body: {
    execution_strategy: 'single' | 'adaptive' | 'squad';
    budget_strategy: BudgetStrategy;
    execution_sandbox: 'worktree_local' | 'docker_container' | 'auto';
    integration_policy: 'MANUAL_REVIEW' | 'DIRECT_MERGE';
    docker_image: string;
    docker_network: 'none' | 'bridge';
    repo_memory_enabled: boolean;
  }) => Promise<void>;
}

export function SettingsEnvView({
  activeProject,
  constitution,
  envEntries,
  envPath,
  modelsConfigPath,
  endpoints,
  onSaveEnv,
  onSaveModelEndpoint,
  onSaveProjectSettings,
}: SettingsEnvViewProps) {
  const s = useSettingsEnv({
    activeProject,
    envEntries,
    onSaveEnv,
    onSaveModelEndpoint,
    onSaveProjectSettings,
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">
            Settings &amp; Governance
          </h1>
          <p className="text-[12.5px] text-[#8a909e] mt-0.5">
            Project runtime preferences, pooled API keys, custom model endpoints, and Constitution guardrails.
          </p>
        </div>

        {s.activeTab === 'keys' && (
          <button
            type="button"
            disabled={s.savingEnv}
            onClick={() => void s.handleSaveAllEnv()}
            className="aeo-btn-primary px-4 py-2 text-[12.5px] inline-flex items-center gap-2"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{s.savingEnv ? 'Saving & Reloading...' : 'Save .env & Reload Providers'}</span>
          </button>
        )}
      </div>

      <div
        role="tablist"
        aria-label="Settings sections"
        className="flex flex-wrap items-center gap-1 border-b border-[#1d2028] pb-0"
      >
        {(
          [
            { id: 'preferences', label: 'Project Preferences' },
            { id: 'keys', label: 'API Keys & .env' },
            { id: 'models', label: `Custom Models (${endpoints.length})` },
            { id: 'governance', label: 'Governance & Constitution' },
          ] as const
        ).map((tab) => {
          const isCurrent = s.activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isCurrent}
              onClick={() => s.setActiveTab(tab.id)}
              className={`relative px-3.5 py-2 text-[12px] font-medium transition-colors ${
                isCurrent ? 'text-[#f4f4f5]' : 'text-[#7f8594] hover:text-[#d4d4d8]'
              }`}
            >
              {tab.label}
              {isCurrent && (
                <span className="absolute inset-x-2 bottom-0 h-[2px] rounded-full bg-[#f4f4f5]" />
              )}
            </button>
          );
        })}
      </div>

      {s.feedback && (
        <div className="aeo-panel border-emerald-500/40 bg-emerald-950/20 px-4 py-2 text-[12px] text-emerald-300">
          {s.feedback}
        </div>
      )}
      {s.errMsg && (
        <div className="aeo-panel border-red-500/40 bg-red-950/20 px-4 py-2 text-[12px] text-red-300">
          {s.errMsg}
        </div>
      )}

      {s.activeTab === 'keys' && (
        <EnvKeysPanel
          envEntries={envEntries}
          envPath={envPath}
          draftValues={s.draftValues}
          addKeyDrafts={s.addKeyDrafts}
          onDraftChange={(k, v) => s.setDraftValues((prev) => ({ ...prev, [k]: v }))}
          onAddKeyDraftChange={(k, v) => s.setAddKeyDrafts((prev) => ({ ...prev, [k]: v }))}
          onRemovePoolKey={s.handleRemovePoolKey}
        />
      )}

      {s.activeTab === 'preferences' && (
        <ProjectPreferencesPanel
          activeProject={activeProject}
          projStrategy={s.projStrategy}
          projBudgetStrategy={s.projBudgetStrategy}
          projSandbox={s.projSandbox}
          projPolicy={s.projPolicy}
          dockerImage={s.dockerImage}
          dockerNetwork={s.dockerNetwork}
          repoMemory={s.repoMemory}
          savingProjPrefs={s.savingProjPrefs}
          onStrategyChange={s.setProjStrategy}
          onBudgetStrategyChange={s.setProjBudgetStrategy}
          onSandboxChange={s.setProjSandbox}
          onPolicyChange={s.setProjPolicy}
          onDockerImageChange={s.setDockerImage}
          onDockerNetworkChange={s.setDockerNetwork}
          onRepoMemoryChange={s.setRepoMemory}
          onSave={s.handleSaveProjPrefs}
        />
      )}

      {s.activeTab === 'models' && (
        <CustomModelsPanel
          modelsConfigPath={modelsConfigPath}
          endpointsCount={endpoints.length}
          epName={s.epName}
          epProvider={s.epProvider}
          epModelId={s.epModelId}
          epBaseUrl={s.epBaseUrl}
          epNewKey={s.epNewKey}
          savingModel={s.savingModel}
          onNameChange={s.setEpName}
          onProviderChange={s.setEpProvider}
          onModelIdChange={s.setEpModelId}
          onBaseUrlChange={s.setEpBaseUrl}
          onNewKeyChange={s.setEpNewKey}
          onSaveModel={s.handleSaveModel}
        />
      )}

      {s.activeTab === 'governance' && (
        <ConstitutionPanel activeProject={activeProject} constitution={constitution} />
      )}
    </div>
  );
}
