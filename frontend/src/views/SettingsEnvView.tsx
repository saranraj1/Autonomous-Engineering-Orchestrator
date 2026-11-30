import { useEffect, useState } from 'react';
import { KeyRound, Plus, Save, ShieldCheck, Sliders, Trash2 } from 'lucide-react';
import { PanelHeader, StatusPill, toneForStatus } from '../components/ui';
import type { BudgetStrategy } from '../budgetTypes';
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
  const [draftValues, setDraftValues] = useState<Record<string, string>>({});
  const [addKeyDrafts, setAddKeyDrafts] = useState<Record<string, string>>({});
  const [savingEnv, setSavingEnv] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  // Add/update custom model endpoint state
  const [epName, setEpName] = useState('vllm_local');
  const [epProvider, setEpProvider] = useState('openai_compatible');
  const [epModelId, setEpModelId] = useState('qwen2.5-coder-32b');
  const [epBaseUrl, setEpBaseUrl] = useState('http://127.0.0.1:8000/v1');
  const [epNewKey, setEpNewKey] = useState('');
  const [savingModel, setSavingModel] = useState(false);

  // Per-project execution preferences (opt-in)
  const [projStrategy, setProjStrategy] = useState<'single' | 'adaptive' | 'squad'>('single');
  const [projBudgetStrategy, setProjBudgetStrategy] = useState<BudgetStrategy>('downgrade_then_pivot');
  const [projSandbox, setProjSandbox] = useState<'worktree_local' | 'docker_container' | 'auto'>('worktree_local');
  const [projPolicy, setProjPolicy] = useState<'MANUAL_REVIEW' | 'DIRECT_MERGE'>('MANUAL_REVIEW');
  const [dockerImage, setDockerImage] = useState('python:3.11-slim');
  const [dockerNetwork, setDockerNetwork] = useState<'none' | 'bridge'>('none');
  const [repoMemory, setRepoMemory] = useState(true);
  const [savingProjPrefs, setSavingProjPrefs] = useState(false);
  const [activeTab, setActiveTab] = useState<'preferences' | 'keys' | 'models' | 'governance'>(
    activeProject ? 'preferences' : 'keys'
  );

  useEffect(() => {
    if (!activeProject) return;
    const m = activeProject.metadata || {};
    setProjStrategy(((m.execution_strategy as string) || 'single') as 'single' | 'adaptive' | 'squad');
    setProjBudgetStrategy(((m.budget_strategy as string) || 'downgrade_then_pivot') as BudgetStrategy);
    setProjSandbox(((m.execution_sandbox as string) || 'worktree_local') as 'worktree_local' | 'docker_container' | 'auto');
    setProjPolicy(((m.integration_policy as string) || 'MANUAL_REVIEW') as 'MANUAL_REVIEW' | 'DIRECT_MERGE');
    setDockerImage(String(m.docker_image || 'python:3.11-slim'));
    setDockerNetwork(((m.docker_network as string) || 'none') as 'none' | 'bridge');
    setRepoMemory(m.repo_memory_enabled !== false);
  }, [activeProject]);

  useEffect(() => {
    const next: Record<string, string> = {};
    for (const e of envEntries) {
      if (!e.secret) {
        next[e.key] = e.value ?? e.default ?? '';
      } else {
        next[e.key] = ''; // Write-only field: never prefilled with raw secret!
      }
    }
    setDraftValues(next);
  }, [envEntries]);

  const groups = Array.from(new Set(envEntries.map((e) => e.group)));

  const handleSaveAllEnv = async () => {
    setSavingEnv(true);
    setFeedback(null);
    setErrMsg(null);
    try {
      const updates: Array<{
        key: string;
        value?: string | null;
        add_keys?: string[];
      }> = [];

      for (const e of envEntries) {
        if (!e.secret) {
          const cur = e.value ?? e.default ?? '';
          if ((draftValues[e.key] ?? '') !== cur) {
            updates.push({ key: e.key, value: draftValues[e.key] ?? '' });
          }
        } else if (e.multi) {
          const added = (addKeyDrafts[e.key] || '').trim();
          const replaced = (draftValues[e.key] || '').trim();
          if (replaced) {
            updates.push({ key: e.key, value: replaced });
          } else if (added) {
            updates.push({ key: e.key, add_keys: added.split(',').map((k) => k.trim()).filter(Boolean) });
          }
        } else {
          const rotated = (draftValues[e.key] || '').trim();
          if (rotated) {
            updates.push({ key: e.key, value: rotated });
          }
        }
      }

      if (updates.length === 0) {
        setFeedback('No pending .env changes to write.');
        return;
      }

      await onSaveEnv(updates);
      setAddKeyDrafts({});
      setFeedback(`Atomically saved ${updates.length} .env setting(s) and reloaded active model registry.`);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingEnv(false);
    }
  };

  const handleRemovePoolKey = async (key: string, idx: number) => {
    setSavingEnv(true);
    setFeedback(null);
    setErrMsg(null);
    try {
      await onSaveEnv([{ key, remove_masked_indices: [idx] }]);
      setFeedback(`Removed rotated key slot #${idx + 1} from ${key}.`);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingEnv(false);
    }
  };

  const handleSaveModel = async () => {
    if (!epName.trim() || !epModelId.trim()) return;
    setSavingModel(true);
    setFeedback(null);
    setErrMsg(null);
    try {
      await onSaveModelEndpoint({
        name: epName.trim(),
        provider: epProvider.trim() || 'openai_compatible',
        model_id: epModelId.trim(),
        base_url: epBaseUrl.trim() || null,
        new_api_keys: epNewKey.trim() ? [epNewKey.trim()] : [],
        replace_keys: false,
        temperature: 0.2,
        max_tokens: 4096,
      });
      setEpNewKey('');
      setFeedback(`Saved endpoint '${epName.trim()}' to models.json and reloaded registry.`);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingModel(false);
    }
  };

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

        {activeTab === 'keys' && (
          <button
            type="button"
            disabled={savingEnv}
            onClick={handleSaveAllEnv}
            className="aeo-btn-primary px-4 py-2 text-[12.5px] inline-flex items-center gap-2"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{savingEnv ? 'Saving & Reloading...' : 'Save .env & Reload Providers'}</span>
          </button>
        )}
      </div>

      {/* 4 Clean View Tabs */}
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
          const isCurrent = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isCurrent}
              onClick={() => setActiveTab(tab.id)}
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

      {feedback && (
        <div className="aeo-panel border-emerald-500/40 bg-emerald-950/20 px-4 py-2 text-[12px] text-emerald-300">
          {feedback}
        </div>
      )}
      {errMsg && (
        <div className="aeo-panel border-red-500/40 bg-red-950/20 px-4 py-2 text-[12px] text-red-300">
          {errMsg}
        </div>
      )}

      {activeTab === 'keys' && (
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
                                  onClick={() => handleRemovePoolKey(e.key, idx)}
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
                              onChange={(ev) => setAddKeyDrafts((prev) => ({ ...prev, [e.key]: ev.target.value }))}
                              placeholder="Append new key(s) to pool..."
                              className="px-2.5 py-1.5 rounded bg-[#050507] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                            />
                            <input
                              type="password"
                              value={draftValues[e.key] || ''}
                              onChange={(ev) => setDraftValues((prev) => ({ ...prev, [e.key]: ev.target.value }))}
                              placeholder="Or replace full comma-separated pool..."
                              className="px-2.5 py-1.5 rounded bg-[#050507] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                            />
                          </div>
                        ) : (
                          <input
                            type={e.secret ? 'password' : 'text'}
                            value={draftValues[e.key] || ''}
                            onChange={(ev) => setDraftValues((prev) => ({ ...prev, [e.key]: ev.target.value }))}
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
      )}

      {activeTab === 'preferences' && (
        <section className="aeo-panel max-w-3xl">
          <PanelHeader
            icon={<Sliders className="w-4 h-4" />}
            title="Project Execution Preferences (Per-Project)"
            subtitle={activeProject ? `Project: ${activeProject.name} (${activeProject.project_id})` : 'Select a project to customize'}
          />
          {!activeProject ? (
            <div className="p-4 text-[12px] text-[#8a909e]">No project selected.</div>
          ) : (
            <div className="p-4 space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <div>
                  <label className="block text-[10.5px] text-[#8a909e] mb-1">Agent Strategy</label>
                  <select
                    value={projStrategy}
                    onChange={(e) => setProjStrategy(e.target.value as 'single' | 'adaptive' | 'squad')}
                    className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                  >
                    <option value="single">single (Default Fast)</option>
                    <option value="adaptive">adaptive (Complexity-Gated)</option>
                    <option value="squad">squad (4 Core + 1 Writer)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[10.5px] text-[#8a909e] mb-1">Execution Sandbox</label>
                  <select
                    value={projSandbox}
                    onChange={(e) => setProjSandbox(e.target.value as 'worktree_local' | 'docker_container' | 'auto')}
                    className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                  >
                    <option value="worktree_local">worktree_local</option>
                    <option value="docker_container">docker_container</option>
                    <option value="auto">auto</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-[10.5px] text-[#8a909e] mb-1">Budget Preservation Strategy</label>
                <select
                  value={projBudgetStrategy}
                  onChange={(e) => setProjBudgetStrategy(e.target.value as BudgetStrategy)}
                  className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                >
                  <option value="downgrade_then_pivot">downgrade_then_pivot (Rescue via Flash/Local -&gt; Pivot)</option>
                  <option value="pivot_only">pivot_only (Strict Model Fidelity -&gt; Defer &amp; Pivot)</option>
                  <option value="strict_halt">strict_halt (Halt Immediately on Budget Shortfall)</option>
                </select>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                <div>
                  <label className="block text-[10.5px] text-[#8a909e] mb-1">Integration Policy</label>
                  <select
                    value={projPolicy}
                    onChange={(e) => setProjPolicy(e.target.value as 'MANUAL_REVIEW' | 'DIRECT_MERGE')}
                    className="w-full px-2 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[11.5px] text-[#f4f4f5]"
                  >
                    <option value="MANUAL_REVIEW">MANUAL_REVIEW</option>
                    <option value="DIRECT_MERGE">DIRECT_MERGE</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[10.5px] text-[#8a909e] mb-1">Docker Image</label>
                  <input
                    value={dockerImage}
                    onChange={(e) => setDockerImage(e.target.value)}
                    className="w-full px-2 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[11.5px] text-[#f4f4f5]"
                  />
                </div>
                <div>
                  <label className="block text-[10.5px] text-[#8a909e] mb-1">Docker Network</label>
                  <select
                    value={dockerNetwork}
                    onChange={(e) => setDockerNetwork(e.target.value as 'none' | 'bridge')}
                    className="w-full px-2 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[11.5px] text-[#f4f4f5]"
                  >
                    <option value="none">none (air-gapped)</option>
                    <option value="bridge">bridge</option>
                  </select>
                </div>
              </div>

              <label className="flex items-center gap-2 text-[12px] text-[#c4c7d0] cursor-pointer">
                <input
                  type="checkbox"
                  checked={repoMemory}
                  onChange={(e) => setRepoMemory(e.target.checked)}
                  className="rounded bg-[#07080a] border-[#262a35]"
                />
                <span>Enable Repo Memory (`.aeo/memory.json` cross-session hints)</span>
              </label>

              <button
                type="button"
                disabled={savingProjPrefs}
                onClick={async () => {
                  setSavingProjPrefs(true);
                  setFeedback(null);
                  setErrMsg(null);
                  try {
                    await onSaveProjectSettings({
                      execution_strategy: projStrategy,
                      budget_strategy: projBudgetStrategy,
                      execution_sandbox: projSandbox,
                      integration_policy: projPolicy,
                      docker_image: dockerImage.trim() || 'python:3.11-slim',
                      docker_network: dockerNetwork,
                      repo_memory_enabled: repoMemory,
                    });
                    setFeedback(`Saved per-project preferences for '${activeProject.name}'.`);
                  } catch (err) {
                    setErrMsg(err instanceof Error ? err.message : String(err));
                  } finally {
                    setSavingProjPrefs(false);
                  }
                }}
                className="aeo-btn-primary px-4 py-2 text-[12px] inline-flex items-center justify-center gap-1.5"
              >
                <Save className="w-3.5 h-3.5" />
                <span>{savingProjPrefs ? 'Saving Preferences...' : 'Save Project Preferences'}</span>
              </button>
            </div>
          )}
        </section>
      )}

      {activeTab === 'models' && (
        <section className="aeo-panel max-w-3xl">
          <PanelHeader
            icon={<Sliders className="w-4 h-4" />}
            title="Custom Endpoint Config (models.json)"
            subtitle={`Registry file: ${modelsConfigPath} (${endpoints.length} endpoints active)`}
          />
          <div className="p-4 space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-[10.5px] text-[#8a909e] mb-1">Endpoint Name</label>
                <input
                  value={epName}
                  onChange={(e) => setEpName(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                />
              </div>
              <div>
                <label className="block text-[10.5px] text-[#8a909e] mb-1">Provider</label>
                <input
                  value={epProvider}
                  onChange={(e) => setEpProvider(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-[10.5px] text-[#8a909e] mb-1">Model ID</label>
                <input
                  value={epModelId}
                  onChange={(e) => setEpModelId(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                />
              </div>
              <div>
                <label className="block text-[10.5px] text-[#8a909e] mb-1">Base URL</label>
                <input
                  value={epBaseUrl}
                  onChange={(e) => setEpBaseUrl(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                />
              </div>
            </div>

            <div>
              <label className="block text-[10.5px] text-[#8a909e] mb-1">Add API Key (write-only)</label>
              <input
                type="password"
                value={epNewKey}
                onChange={(e) => setEpNewKey(e.target.value)}
                placeholder="Optional key to append to endpoint key pool..."
                className="w-full px-2.5 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
              />
            </div>

            <button
              type="button"
              disabled={savingModel || !epName.trim() || !epModelId.trim()}
              onClick={handleSaveModel}
              className="aeo-btn-secondary px-4 py-2 text-[12px] inline-flex items-center justify-center gap-1.5"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{savingModel ? 'Writing models.json...' : 'Upsert Endpoint in models.json'}</span>
            </button>
          </div>
        </section>
      )}

      {activeTab === 'governance' && (
        <section className="aeo-panel max-w-3xl">
          <PanelHeader
            icon={<ShieldCheck className="w-4 h-4" />}
            title="Effective Project Constitution"
            subtitle={activeProject ? `Workspace: ${activeProject.name}` : 'Select a project to inspect rules'}
            right={
              constitution ? (
                <StatusPill
                  label={constitution.is_compliant ? 'COMPLIANT' : 'VIOLATIONS'}
                  tone={constitution.is_compliant ? 'success' : 'danger'}
                />
              ) : undefined
            }
          />
          <div className="p-4 space-y-2 text-[12px]">
            {!constitution ? (
              <div className="text-[#8a909e]">No project selected or constitution audit unavailable.</div>
            ) : (
              <div className="aeo-well divide-y divide-[#161922] font-mono-data text-[11.5px]">
                <div className="px-3 py-2 flex justify-between">
                  <span className="text-[#8a909e]">Version</span>
                  <span className="text-[#f4f4f5]">{constitution.constitution_version}</span>
                </div>
                <div className="px-3 py-2 flex justify-between">
                  <span className="text-[#8a909e]">Rules / Policies</span>
                  <span className="text-[#f4f4f5]">
                    {constitution.rules_count} / {constitution.policies_count}
                  </span>
                </div>
                <div className="px-3 py-2 flex justify-between">
                  <span className="text-[#8a909e]">Checksum</span>
                  <span className="text-[#c4c7d0] truncate max-w-[260px]">{constitution.constitution_checksum}</span>
                </div>
                <div className="px-3 py-2 flex justify-between">
                  <span className="text-[#8a909e]">Risk Level</span>
                  <StatusPill label={constitution.risk_level} tone={toneForStatus(constitution.risk_level)} />
                </div>
              </div>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
