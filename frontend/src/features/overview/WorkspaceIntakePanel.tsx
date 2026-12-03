import {
  ChevronDown,
  ChevronUp,
  FileCode2,
  FolderGit2,
  GitBranch,
  Maximize2,
  Minimize2,
  Play,
  RefreshCw,
  SlidersHorizontal,
} from 'lucide-react';
import type { BudgetStrategy } from '../../budgetTypes';
import { CopyButton, PanelHeader, StatusPill } from '../../components/ui';
import type { ProjectSummary } from '../../types';

export function WorkspaceIntakePanel({
  activeProject,
  isNewDraftMode,
  busy,
  name,
  rootPath,
  targetBranch,
  policy,
  strategy,
  sandbox,
  budgetStrategy,
  showAdvanced,
  ghIssueRef,
  importingIssue,
  spec,
  expandedSpec,
  canSubmitNew,
  onNameChange,
  onRootPathChange,
  onTargetBranchChange,
  onPolicyChange,
  onStrategyChange,
  onSandboxChange,
  onBudgetStrategyChange,
  onToggleAdvanced,
  onGhIssueRefChange,
  onImportIssue,
  onSpecChange,
  onToggleExpandedSpec,
  onCreateInspectAndPlan,
  onInspectExisting,
  onGenerateExistingPlan,
}: {
  activeProject: ProjectSummary | null;
  isNewDraftMode: boolean;
  busy: string | null;
  name: string;
  rootPath: string;
  targetBranch: string;
  policy: 'MANUAL_REVIEW' | 'DIRECT_MERGE';
  strategy: 'single' | 'adaptive' | 'squad';
  sandbox: 'worktree_local' | 'docker_container' | 'auto';
  budgetStrategy: BudgetStrategy;
  showAdvanced: boolean;
  ghIssueRef: string;
  importingIssue: boolean;
  spec: string;
  expandedSpec: boolean;
  canSubmitNew: boolean;
  onNameChange: (v: string) => void;
  onRootPathChange: (v: string) => void;
  onTargetBranchChange: (v: string) => void;
  onPolicyChange: (v: 'MANUAL_REVIEW' | 'DIRECT_MERGE') => void;
  onStrategyChange: (v: 'single' | 'adaptive' | 'squad') => void;
  onSandboxChange: (v: 'worktree_local' | 'docker_container' | 'auto') => void;
  onBudgetStrategyChange: (v: BudgetStrategy) => void;
  onToggleAdvanced: () => void;
  onGhIssueRefChange: (v: string) => void;
  onImportIssue: () => Promise<void>;
  onSpecChange: (v: string) => void;
  onToggleExpandedSpec: () => void;
  onCreateInspectAndPlan: (input: {
    name: string;
    root_path: string;
    target_branch: string;
    integration_policy: 'MANUAL_REVIEW' | 'DIRECT_MERGE';
    execution_strategy: 'single' | 'adaptive' | 'squad';
    budget_strategy: BudgetStrategy;
    execution_sandbox: 'worktree_local' | 'docker_container' | 'auto';
    specification: string;
  }) => Promise<void>;
  onInspectExisting: () => Promise<void>;
  onGenerateExistingPlan: () => Promise<void>;
}) {
  const lines = spec.split('\n');
  const readOnly = Boolean(activeProject && !isNewDraftMode);

  return (
    <section className="aeo-panel xl:col-span-7">
      <PanelHeader
        icon={<FileCode2 className="w-4 h-4" />}
        title="Project Specification & Workspace Intake"
        subtitle="Provide the repository, target branch, integration policy, and the detailed specification for this run."
        right={activeProject && !isNewDraftMode ? <StatusPill label={activeProject.project_id} tone="neutral" /> : undefined}
      />

      <div className="p-4 space-y-3.5">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="block font-mono-data text-[10.5px] uppercase tracking-wider text-[#8a909e] mb-1.5">
              Project Name *
            </label>
            <input
              value={name}
              onChange={(e) => onNameChange(e.target.value)}
              disabled={readOnly}
              placeholder="e.g. payment-gateway"
              className="w-full px-3 py-1.5 rounded bg-[#07080a] border border-[#1d2028] text-[12.5px] text-[#f4f4f5] disabled:opacity-75"
            />
          </div>

          <div>
            <label className="block font-mono-data text-[10.5px] uppercase tracking-wider text-[#8a909e] mb-1.5">
              Repository Path *
            </label>
            <div className="flex items-center gap-2 px-3 py-1.5 rounded bg-[#07080a] border border-[#1d2028]">
              <FolderGit2 className="w-3.5 h-3.5 text-[#8a909e] shrink-0" />
              <input
                value={rootPath}
                onChange={(e) => onRootPathChange(e.target.value)}
                disabled={readOnly}
                placeholder="C:\repos\my-service"
                className="w-full bg-transparent font-mono-data text-[12px] text-[#f4f4f5] disabled:opacity-75"
              />
            </div>
          </div>
        </div>

        <div className="aeo-well overflow-hidden">
          <button
            type="button"
            onClick={onToggleAdvanced}
            className="w-full px-3 py-2 flex items-center justify-between gap-2 text-left hover:bg-[#0d0f14] transition-colors"
          >
            <div className="flex items-center gap-2 min-w-0">
              <SlidersHorizontal className="w-3.5 h-3.5 text-[#7f8594] shrink-0" />
              <span className="text-[11.5px] font-medium text-[#d4d4d8] shrink-0">Execution &amp; Git Options</span>
              <span className="font-mono-data text-[11px] text-[#7f8594] truncate">
                · {targetBranch} · {policy} · {strategy} · {budgetStrategy} · {sandbox}
              </span>
            </div>
            <span className="inline-flex items-center gap-1 text-[11px] text-[#9aa0ae] shrink-0">
              <span>{showAdvanced ? 'Hide' : 'Customize'}</span>
              {showAdvanced ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
            </span>
          </button>

          {showAdvanced && (
            <div className="p-3 border-t border-[#161922] space-y-3 bg-[#060709]">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-mono-data text-[10.5px] uppercase tracking-wider text-[#8a909e] mb-1.5">
                    Target Branch *
                  </label>
                  <input
                    value={targetBranch}
                    onChange={(e) => onTargetBranchChange(e.target.value)}
                    disabled={readOnly}
                    className="w-full px-3 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5] disabled:opacity-75"
                  />
                </div>

                <div>
                  <label className="block font-mono-data text-[10.5px] uppercase tracking-wider text-[#8a909e] mb-1.5">
                    Integration Policy *
                  </label>
                  <select
                    value={policy}
                    onChange={(e) => onPolicyChange(e.target.value as 'MANUAL_REVIEW' | 'DIRECT_MERGE')}
                    disabled={readOnly}
                    className="w-full px-3 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5] disabled:opacity-75"
                  >
                    <option value="MANUAL_REVIEW">MANUAL_REVIEW (Worktree Isolated)</option>
                    <option value="DIRECT_MERGE">DIRECT_MERGE (Authorized Merge Gate)</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block font-mono-data text-[10.5px] uppercase tracking-wider text-[#8a909e] mb-1.5">
                    Execution Strategy
                  </label>
                  <select
                    value={strategy}
                    onChange={(e) => onStrategyChange(e.target.value as 'single' | 'adaptive' | 'squad')}
                    disabled={readOnly}
                    className="w-full px-3 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5] disabled:opacity-75"
                  >
                    <option value="single">Single Agent (Default Fast)</option>
                    <option value="adaptive">Adaptive (Complexity-Gated)</option>
                    <option value="squad">Multi-Agent Squad</option>
                  </select>
                </div>

                <div>
                  <label className="block font-mono-data text-[10.5px] uppercase tracking-wider text-[#8a909e] mb-1.5">
                    Budget Strategy
                  </label>
                  <select
                    value={budgetStrategy}
                    onChange={(e) => onBudgetStrategyChange(e.target.value as BudgetStrategy)}
                    disabled={readOnly}
                    className="w-full px-3 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5] disabled:opacity-75"
                  >
                    <option value="downgrade_then_pivot">downgrade_then_pivot</option>
                    <option value="pivot_only">pivot_only</option>
                    <option value="strict_halt">strict_halt</option>
                  </select>
                </div>

                <div>
                  <label className="block font-mono-data text-[10.5px] uppercase tracking-wider text-[#8a909e] mb-1.5">
                    Execution Sandbox
                  </label>
                  <select
                    value={sandbox}
                    onChange={(e) => onSandboxChange(e.target.value as 'worktree_local' | 'docker_container' | 'auto')}
                    disabled={readOnly}
                    className="w-full px-3 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5] disabled:opacity-75"
                  >
                    <option value="worktree_local">Git Worktree Local</option>
                    <option value="docker_container">Docker Container</option>
                    <option value="auto">Auto</option>
                  </select>
                </div>
              </div>

              {(isNewDraftMode || !activeProject) && (
                <div className="px-3 py-2 rounded border border-[#1d2028] bg-[#07080a] flex flex-wrap items-center gap-2">
                  <GitBranch className="w-3.5 h-3.5 text-[#8a909e] shrink-0" />
                  <input
                    value={ghIssueRef}
                    onChange={(e) => onGhIssueRefChange(e.target.value)}
                    placeholder="Optional: Import GitHub Issue (#123 or URL via local `gh`)"
                    className="flex-1 min-w-[200px] bg-transparent font-mono-data text-[11.5px] text-[#f4f4f5] focus:outline-none"
                  />
                  <button
                    type="button"
                    disabled={importingIssue || !ghIssueRef.trim()}
                    onClick={() => void onImportIssue()}
                    className="aeo-btn-secondary px-2.5 py-1 text-[11px]"
                  >
                    {importingIssue ? 'Fetching...' : 'Import GH Issue'}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>

        <div>
          <div className="flex items-center justify-between mb-1.5">
            <label className="font-mono-data text-[10.5px] uppercase tracking-wider text-[#8a909e]">
              Specification (Markdown) *
            </label>
            <div className="flex items-center gap-1.5">
              <span className="px-2 py-0.5 rounded bg-[#0d0f14] border border-[#1d2028] font-mono-data text-[10.5px] text-[#8a909e]">
                Markdown
              </span>
              <CopyButton value={spec} label="Copy specification" />
              <button
                type="button"
                onClick={onToggleExpandedSpec}
                className="aeo-btn-secondary p-1 text-[#c4c7d0]"
                aria-label={expandedSpec ? 'Collapse specification editor' : 'Expand specification editor'}
              >
                {expandedSpec ? <Minimize2 className="w-3 h-3" /> : <Maximize2 className="w-3 h-3" />}
              </button>
            </div>
          </div>

          <div className="aeo-well flex overflow-hidden">
            <div
              aria-hidden="true"
              className="py-3 px-2.5 select-none border-r border-[#161820] bg-[#060709] font-mono-data text-[11.5px] leading-[1.55] text-[#555b68] text-right min-w-[38px]"
            >
              {lines.slice(0, expandedSpec ? 40 : 18).map((_, idx) => (
                <div key={idx}>{idx + 1}</div>
              ))}
            </div>
            <textarea
              value={spec}
              onChange={(e) => onSpecChange(e.target.value)}
              readOnly={readOnly}
              rows={expandedSpec ? 22 : 13}
              spellCheck={false}
              className="w-full p-3 bg-transparent font-mono-data text-[12px] leading-[1.55] text-[#e4e4e7] resize-y focus:outline-none"
            />
          </div>
        </div>

        {isNewDraftMode || !activeProject ? (
          <button
            type="button"
            disabled={!canSubmitNew || busy === 'intake'}
            onClick={() =>
              void onCreateInspectAndPlan({
                name: name.trim(),
                root_path: rootPath.trim(),
                target_branch: targetBranch.trim() || 'master',
                integration_policy: policy,
                execution_strategy: strategy,
                budget_strategy: budgetStrategy,
                execution_sandbox: sandbox,
                specification: spec.trim(),
              })
            }
            className="aeo-btn-primary w-full py-2.5 px-4 flex items-center justify-center gap-2 text-[13px]"
          >
            <Play className="w-3.5 h-3.5" />
            <span>{busy === 'intake' ? 'Inspecting Repo & Generating Plan...' : 'Inspect Repo & Generate Plan'}</span>
          </button>
        ) : (
          <div className="flex flex-wrap gap-2.5">
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => void onInspectExisting()}
              className="aeo-btn-secondary flex-1 py-2 px-3 flex items-center justify-center gap-2 text-[12.5px]"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${busy === 'inspect' ? 'animate-spin' : ''}`} />
              <span>{busy === 'inspect' ? 'Inspecting...' : 'Re-Inspect Repository'}</span>
            </button>
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => void onGenerateExistingPlan()}
              className="aeo-btn-primary flex-[2] py-2 px-4 flex items-center justify-center gap-2 text-[12.5px]"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{busy === 'plan' ? 'Generating Candidate Plan...' : 'Generate New Candidate Plan'}</span>
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
