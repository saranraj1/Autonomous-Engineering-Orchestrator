import { useState, useEffect } from 'react';
import {
  CheckSquare,
  ChevronDown,
  ChevronUp,
  FileCode2,
  FolderGit2,
  GitBranch,
  Layers,
  Maximize2,
  Minimize2,
  Play,
  RefreshCw,
  SlidersHorizontal,
} from 'lucide-react';
import { api } from '../api';
import { CopyButton, PanelHeader, StatusPill, toneForStatus } from '../components/ui';
import type { BudgetStrategy } from '../budgetTypes';
import type { HealthResponse, ProjectSummary, RepoInspectResult } from '../types';

const DEFAULT_SPEC = `# Project Implementation Scope

## Objective
Describe the target engineering outcome cleanly and unambiguously.

## Requirements
- Keep changes modular, strictly typed, and grounded in existing interfaces.
- Add comprehensive automated verification tests covering positive and negative paths.

## Acceptance Criteria
- All pytest / test suites pass cleanly.
- Changes stay isolated inside AEO git worktrees prior to integration review.`;

interface OverviewViewProps {
  activeProject: ProjectSummary | null;
  health: HealthResponse | null;
  inspectResult: RepoInspectResult | null;
  busy: string | null;
  errorMsg: string | null;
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
  isNewDraftMode: boolean;
}

export function OverviewView({
  activeProject,
  health,
  inspectResult,
  busy,
  errorMsg,
  onCreateInspectAndPlan,
  onInspectExisting,
  onGenerateExistingPlan,
  isNewDraftMode,
}: OverviewViewProps) {
  const [name, setName] = useState(activeProject && !isNewDraftMode ? activeProject.name : '');
  const [rootPath, setRootPath] = useState(activeProject && !isNewDraftMode ? activeProject.root_path : '');
  const [targetBranch, setTargetBranch] = useState(
    activeProject && !isNewDraftMode ? String(activeProject.metadata?.target_branch || 'master') : 'master'
  );
  const [policy, setPolicy] = useState<'MANUAL_REVIEW' | 'DIRECT_MERGE'>(
    activeProject && !isNewDraftMode
      ? ((activeProject.metadata?.integration_policy as 'MANUAL_REVIEW' | 'DIRECT_MERGE') || 'MANUAL_REVIEW')
      : 'MANUAL_REVIEW'
  );
  const [strategy, setStrategy] = useState<'single' | 'adaptive' | 'squad'>(
    activeProject && !isNewDraftMode
      ? ((activeProject.metadata?.execution_strategy as 'single' | 'adaptive' | 'squad') || 'single')
      : 'single'
  );
  const [sandbox, setSandbox] = useState<'worktree_local' | 'docker_container' | 'auto'>(
    activeProject && !isNewDraftMode
      ? ((activeProject.metadata?.execution_sandbox as 'worktree_local' | 'docker_container' | 'auto') || 'worktree_local')
      : 'worktree_local'
  );
  const [budgetStrategy, setBudgetStrategy] = useState<BudgetStrategy>(
    activeProject && !isNewDraftMode
      ? ((activeProject.metadata?.budget_strategy as BudgetStrategy) || 'downgrade_then_pivot')
      : 'downgrade_then_pivot'
  );
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [ghIssueRef, setGhIssueRef] = useState('');
  const [importingIssue, setImportingIssue] = useState(false);
  const [issueError, setIssueError] = useState<string | null>(null);
  const [spec, setSpec] = useState(
    activeProject && !isNewDraftMode ? activeProject.specification : DEFAULT_SPEC
  );
  const [expandedSpec, setExpandedSpec] = useState(false);

  useEffect(() => {
    if (isNewDraftMode || !activeProject) {
      if (isNewDraftMode) {
        setName('');
        setRootPath('');
        setTargetBranch('master');
        setPolicy('MANUAL_REVIEW');
        setStrategy('single');
        setSandbox('worktree_local');
        setBudgetStrategy('downgrade_then_pivot');
        setGhIssueRef('');
        setSpec(DEFAULT_SPEC);
      }
      return;
    }
    setName(activeProject.name);
    setRootPath(activeProject.root_path);
    setTargetBranch(String(activeProject.metadata?.target_branch || 'master'));
    setPolicy((activeProject.metadata?.integration_policy as 'MANUAL_REVIEW' | 'DIRECT_MERGE') || 'MANUAL_REVIEW');
    setStrategy((activeProject.metadata?.execution_strategy as 'single' | 'adaptive' | 'squad') || 'single');
    setSandbox((activeProject.metadata?.execution_sandbox as 'worktree_local' | 'docker_container' | 'auto') || 'worktree_local');
    setBudgetStrategy((activeProject.metadata?.budget_strategy as BudgetStrategy) || 'downgrade_then_pivot');
    setSpec(activeProject.specification);
  }, [activeProject, isNewDraftMode]);

  const handleImportIssue = async () => {
    if (!ghIssueRef.trim()) return;
    setImportingIssue(true);
    setIssueError(null);
    try {
      const res = await api.fetchGithubIssue({
        issue_ref: ghIssueRef.trim(),
        repo_path: rootPath.trim() || undefined,
      });
      if (!name.trim() && res.suggested_project_name) {
        setName(res.suggested_project_name);
      }
      setSpec(res.specification);
    } catch (err) {
      setIssueError(err instanceof Error ? err.message : String(err));
    } finally {
      setImportingIssue(false);
    }
  };

  const lines = spec.split('\n');
  const observed = inspectResult?.observed_facts || {};
  const isGitRepo = Boolean(observed.is_git_repository ?? inspectResult?.is_git_repository);
  const currentBranch = String(observed.current_branch ?? inspectResult?.current_branch ?? (activeProject ? targetBranch : '—'));
  const filesScanned =
    observed.total_files_discovered !== undefined
      ? String(observed.total_files_discovered)
      : inspectResult?.total_files !== undefined
        ? String(inspectResult.total_files)
        : '—';
  const testFw = String(observed.detected_test_framework ?? inspectResult?.test_framework ?? 'Not scanned yet');

  const canSubmitNew = Boolean(name.trim() && rootPath.trim() && spec.trim());

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">Overview & Intake</h1>
        <p className="text-[12.5px] text-[#8a909e] mt-0.5">
          Project specification, repository intake, and day-1 readiness.
        </p>
      </div>

      {(errorMsg || issueError) && (
        <div className="aeo-panel border-red-500/40 bg-red-950/20 px-4 py-2.5 text-[12px] text-red-300">
          {errorMsg || issueError}
        </div>
      )}

      {(health?.projects_count ?? 1) === 0 && (
        <div className="aeo-panel px-4 py-3 flex flex-wrap items-center justify-between gap-3 border-[#2b3040]">
          <div className="text-[12px] text-[#e4e4e7]">
            <span className="font-mono-data uppercase text-[10.5px] text-[#8a909e] mr-2">First-Run Quickstart</span>
            1. Add Gemini / OpenAI key in <span className="font-mono-data text-[#f4f4f5]">Settings & .env</span> → 2. Enter local repo path below (or import a GH issue) → 3. Inspect, Approve SHA-256 Plan Gate & Execute.
          </div>
          <StatusPill label="Local-First Workbench" tone="neutral" />
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        {/* Left: Workspace Intake */}
        <section className="aeo-panel xl:col-span-7">
          <PanelHeader
            icon={<FileCode2 className="w-4 h-4" />}
            title="Project Specification & Workspace Intake"
            subtitle="Provide the repository, target branch, integration policy, and the detailed specification for this run."
            right={
              activeProject && !isNewDraftMode ? (
                <StatusPill label={activeProject.project_id} tone="neutral" />
              ) : undefined
            }
          />

          <div className="p-4 space-y-3.5">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block font-mono-data text-[10.5px] uppercase tracking-wider text-[#8a909e] mb-1.5">
                  Project Name *
                </label>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  disabled={Boolean(activeProject && !isNewDraftMode)}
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
                    onChange={(e) => setRootPath(e.target.value)}
                    disabled={Boolean(activeProject && !isNewDraftMode)}
                    placeholder="C:\repos\my-service"
                    className="w-full bg-transparent font-mono-data text-[12px] text-[#f4f4f5] disabled:opacity-75"
                  />
                </div>
              </div>
            </div>

            {/* Sensible Defaults Collapsed Inside a Single Clean Line */}
            <div className="aeo-well overflow-hidden">
              <button
                type="button"
                onClick={() => setShowAdvanced((v) => !v)}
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
                        onChange={(e) => setTargetBranch(e.target.value)}
                        disabled={Boolean(activeProject && !isNewDraftMode)}
                        className="w-full px-3 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5] disabled:opacity-75"
                      />
                    </div>

                    <div>
                      <label className="block font-mono-data text-[10.5px] uppercase tracking-wider text-[#8a909e] mb-1.5">
                        Integration Policy *
                      </label>
                      <select
                        value={policy}
                        onChange={(e) => setPolicy(e.target.value as 'MANUAL_REVIEW' | 'DIRECT_MERGE')}
                        disabled={Boolean(activeProject && !isNewDraftMode)}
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
                        onChange={(e) => setStrategy(e.target.value as 'single' | 'adaptive' | 'squad')}
                        disabled={Boolean(activeProject && !isNewDraftMode)}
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
                        onChange={(e) => setBudgetStrategy(e.target.value as BudgetStrategy)}
                        disabled={Boolean(activeProject && !isNewDraftMode)}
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
                        onChange={(e) => setSandbox(e.target.value as 'worktree_local' | 'docker_container' | 'auto')}
                        disabled={Boolean(activeProject && !isNewDraftMode)}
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
                        onChange={(e) => setGhIssueRef(e.target.value)}
                        placeholder="Optional: Import GitHub Issue (#123 or URL via local `gh`)"
                        className="flex-1 min-w-[200px] bg-transparent font-mono-data text-[11.5px] text-[#f4f4f5] focus:outline-none"
                      />
                      <button
                        type="button"
                        disabled={importingIssue || !ghIssueRef.trim()}
                        onClick={handleImportIssue}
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
                    onClick={() => setExpandedSpec((v) => !v)}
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
                  onChange={(e) => setSpec(e.target.value)}
                  readOnly={Boolean(activeProject && !isNewDraftMode)}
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
                  onCreateInspectAndPlan({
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
                  onClick={onInspectExisting}
                  className="aeo-btn-secondary flex-1 py-2 px-3 flex items-center justify-center gap-2 text-[12.5px]"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${busy === 'inspect' ? 'animate-spin' : ''}`} />
                  <span>{busy === 'inspect' ? 'Inspecting...' : 'Re-Inspect Repository'}</span>
                </button>
                <button
                  type="button"
                  disabled={Boolean(busy)}
                  onClick={onGenerateExistingPlan}
                  className="aeo-btn-primary flex-[2] py-2 px-4 flex items-center justify-center gap-2 text-[12.5px]"
                >
                  <Play className="w-3.5 h-3.5" />
                  <span>{busy === 'plan' ? 'Generating Candidate Plan...' : 'Generate New Candidate Plan'}</span>
                </button>
              </div>
            )}
          </div>
        </section>

        {/* Right: Observed Ground Truth & Preflight */}
        <div className="xl:col-span-5 space-y-4">
          <section className="aeo-panel">
            <PanelHeader
              icon={<Layers className="w-4 h-4" />}
              title="Observed Repository Ground Truth"
              subtitle="Verified state of the repository and execution context."
            />
            <div className="divide-y divide-[#171920]">
              {[
                {
                  k: 'GIT REPOSITORY',
                  v: inspectResult ? (
                    <StatusPill label={isGitRepo ? 'Verified' : 'Non-Git Dir'} tone={isGitRepo ? 'success' : 'warning'} dot />
                  ) : (
                    <span className="text-[#8a909e]">Awaiting inspect</span>
                  ),
                },
                {
                  k: 'CURRENT BRANCH',
                  v: <span className="font-mono-data text-[#e4e4e7]">{currentBranch}</span>,
                },
                {
                  k: 'FILES SCANNED',
                  v: <span className="font-mono-data text-[#e4e4e7]">{filesScanned}</span>,
                },
                {
                  k: 'TEST FRAMEWORK',
                  v: <span className="font-mono-data text-[#e4e4e7]">{testFw}</span>,
                },
                {
                  k: 'EXCLUDED SECRETS',
                  v: <span className="font-mono-data text-[#c4c7d0]">.env*, *.pem, *.key, *.p12</span>,
                },
                {
                  k: 'ISOLATION MODE',
                  v: (
                    <span className="font-mono-data text-[#e4e4e7]">
                      {inspectResult ? (isGitRepo ? 'Git Worktree Plumbing' : 'Direct Workspace') : 'Git Worktree Plumbing'}
                    </span>
                  ),
                },
              ].map((row) => (
                <div key={row.k} className="px-4 py-2.5 flex items-center justify-between gap-4 text-[12px]">
                  <span className="font-mono-data text-[11px] uppercase tracking-wider text-[#8a909e]">
                    {row.k}
                  </span>
                  <div className="text-right">{row.v}</div>
                </div>
              ))}
            </div>
          </section>

          <section className="aeo-panel">
            <PanelHeader
              icon={<CheckSquare className="w-4 h-4" />}
              title="Day-1 Preflight & Provider Readiness"
              subtitle="Environment, providers, and local storage checks before planning."
            />
            <div className="divide-y divide-[#171920]">
              {(health?.preflight_checks || []).map((chk) => (
                <div key={chk.id} className="px-4 py-2.5 flex items-center justify-between gap-3 text-[12.5px]">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span
                      className={`w-4 h-4 rounded-[3px] flex items-center justify-center text-[10px] font-bold shrink-0 ${
                        chk.ok ? 'bg-[#e4e4e7] text-[#09090b]' : 'bg-[#1a1d26] text-[#8a909e]'
                      }`}
                    >
                      {chk.ok ? '✓' : '—'}
                    </span>
                    <span className="text-[#e4e4e7] truncate" title={chk.detail || chk.label}>{chk.label}</span>
                  </div>
                  <StatusPill label={chk.status} tone={toneForStatus(chk.status)} dot />
                </div>
              ))}
              {health?.docker_sandbox && (
                <div className="px-4 py-2.5 flex items-center justify-between gap-3 text-[12.5px]">
                  <span className="text-[#e4e4e7]">Container Sandbox (Docker Daemon)</span>
                  <StatusPill
                    label={health.docker_sandbox.available ? 'Ready' : health.docker_sandbox.docker_binary ? 'Daemon Stopped' : 'Standby'}
                    tone={health.docker_sandbox.available ? 'success' : 'neutral'}
                    dot
                  />
                </div>
              )}
              {health?.distributed_gate && (
                <div className="px-4 py-2.5 flex items-center justify-between gap-3 text-[12.5px]">
                  <span className="text-[#e4e4e7]">Distributed Workers Gate</span>
                  <StatusPill
                    label={
                      health.distributed_gate.enabled
                        ? `Active (${Number(health.distributed_gate.details?.online_nodes ?? 0)} nodes)`
                        : 'Single-Node Opt-Out'
                    }
                    tone={health.distributed_gate.enabled ? 'success' : 'neutral'}
                    dot
                  />
                </div>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
