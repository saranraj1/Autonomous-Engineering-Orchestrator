import { useEffect, useState } from 'react';
import type { BudgetStrategy } from '../../budgetTypes';
import type { EnvEntry, ProjectSummary } from '../../types';

export type SettingsTab = 'preferences' | 'keys' | 'models' | 'governance';

export function useSettingsEnv({
  activeProject,
  envEntries,
  onSaveEnv,
  onSaveModelEndpoint,
  onSaveProjectSettings,
}: {
  activeProject: ProjectSummary | null;
  envEntries: EnvEntry[];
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
}) {
  const [draftValues, setDraftValues] = useState<Record<string, string>>({});
  const [addKeyDrafts, setAddKeyDrafts] = useState<Record<string, string>>({});
  const [savingEnv, setSavingEnv] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const [epName, setEpName] = useState('vllm_local');
  const [epProvider, setEpProvider] = useState('openai_compatible');
  const [epModelId, setEpModelId] = useState('qwen2.5-coder-32b');
  const [epBaseUrl, setEpBaseUrl] = useState('http://127.0.0.1:8000/v1');
  const [epNewKey, setEpNewKey] = useState('');
  const [savingModel, setSavingModel] = useState(false);

  const [projStrategy, setProjStrategy] = useState<'single' | 'adaptive' | 'squad'>('single');
  const [projBudgetStrategy, setProjBudgetStrategy] = useState<BudgetStrategy>('downgrade_then_pivot');
  const [projSandbox, setProjSandbox] = useState<'worktree_local' | 'docker_container' | 'auto'>('worktree_local');
  const [projPolicy, setProjPolicy] = useState<'MANUAL_REVIEW' | 'DIRECT_MERGE'>('MANUAL_REVIEW');
  const [dockerImage, setDockerImage] = useState('python:3.11-slim');
  const [dockerNetwork, setDockerNetwork] = useState<'none' | 'bridge'>('none');
  const [repoMemory, setRepoMemory] = useState(true);
  const [savingProjPrefs, setSavingProjPrefs] = useState(false);
  const [activeTab, setActiveTab] = useState<SettingsTab>(activeProject ? 'preferences' : 'keys');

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
      next[e.key] = e.secret ? '' : e.value ?? e.default ?? '';
    }
    setDraftValues(next);
  }, [envEntries]);

  const handleSaveAllEnv = async () => {
    setSavingEnv(true);
    setFeedback(null);
    setErrMsg(null);
    try {
      const updates: Array<{ key: string; value?: string | null; add_keys?: string[] }> = [];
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

  const handleSaveProjPrefs = async () => {
    if (!activeProject) return;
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
  };

  return {
    activeTab,
    setActiveTab,
    feedback,
    errMsg,
    draftValues,
    setDraftValues,
    addKeyDrafts,
    setAddKeyDrafts,
    savingEnv,
    handleSaveAllEnv,
    handleRemovePoolKey,
    epName,
    setEpName,
    epProvider,
    setEpProvider,
    epModelId,
    setEpModelId,
    epBaseUrl,
    setEpBaseUrl,
    epNewKey,
    setEpNewKey,
    savingModel,
    handleSaveModel,
    projStrategy,
    setProjStrategy,
    projBudgetStrategy,
    setProjBudgetStrategy,
    projSandbox,
    setProjSandbox,
    projPolicy,
    setProjPolicy,
    dockerImage,
    setDockerImage,
    dockerNetwork,
    setDockerNetwork,
    repoMemory,
    setRepoMemory,
    savingProjPrefs,
    handleSaveProjPrefs,
  };
}
