import { Save, Sliders } from 'lucide-react';
import type { BudgetStrategy } from '../../budgetTypes';
import { PanelHeader } from '../../components/ui';
import type { ProjectSummary } from '../../types';

export function ProjectPreferencesPanel({
  activeProject,
  projStrategy,
  projBudgetStrategy,
  projSandbox,
  projPolicy,
  dockerImage,
  dockerNetwork,
  repoMemory,
  savingProjPrefs,
  onStrategyChange,
  onBudgetStrategyChange,
  onSandboxChange,
  onPolicyChange,
  onDockerImageChange,
  onDockerNetworkChange,
  onRepoMemoryChange,
  onSave,
}: {
  activeProject: ProjectSummary | null;
  projStrategy: 'single' | 'adaptive' | 'squad';
  projBudgetStrategy: BudgetStrategy;
  projSandbox: 'worktree_local' | 'docker_container' | 'auto';
  projPolicy: 'MANUAL_REVIEW' | 'DIRECT_MERGE';
  dockerImage: string;
  dockerNetwork: 'none' | 'bridge';
  repoMemory: boolean;
  savingProjPrefs: boolean;
  onStrategyChange: (v: 'single' | 'adaptive' | 'squad') => void;
  onBudgetStrategyChange: (v: BudgetStrategy) => void;
  onSandboxChange: (v: 'worktree_local' | 'docker_container' | 'auto') => void;
  onPolicyChange: (v: 'MANUAL_REVIEW' | 'DIRECT_MERGE') => void;
  onDockerImageChange: (v: string) => void;
  onDockerNetworkChange: (v: 'none' | 'bridge') => void;
  onRepoMemoryChange: (v: boolean) => void;
  onSave: () => Promise<void>;
}) {
  return (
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
                onChange={(e) => onStrategyChange(e.target.value as 'single' | 'adaptive' | 'squad')}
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
                onChange={(e) => onSandboxChange(e.target.value as 'worktree_local' | 'docker_container' | 'auto')}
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
              onChange={(e) => onBudgetStrategyChange(e.target.value as BudgetStrategy)}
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
                onChange={(e) => onPolicyChange(e.target.value as 'MANUAL_REVIEW' | 'DIRECT_MERGE')}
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
                onChange={(e) => onDockerImageChange(e.target.value)}
                className="w-full px-2 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[11.5px] text-[#f4f4f5]"
              />
            </div>
            <div>
              <label className="block text-[10.5px] text-[#8a909e] mb-1">Docker Network</label>
              <select
                value={dockerNetwork}
                onChange={(e) => onDockerNetworkChange(e.target.value as 'none' | 'bridge')}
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
              onChange={(e) => onRepoMemoryChange(e.target.checked)}
              className="rounded bg-[#07080a] border-[#262a35]"
            />
            <span>Enable Repo Memory (`.aeo/memory.json` cross-session hints)</span>
          </label>

          <button
            type="button"
            disabled={savingProjPrefs}
            onClick={() => void onSave()}
            className="aeo-btn-primary px-4 py-2 text-[12px] inline-flex items-center justify-center gap-1.5"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{savingProjPrefs ? 'Saving Preferences...' : 'Save Project Preferences'}</span>
          </button>
        </div>
      )}
    </section>
  );
}
