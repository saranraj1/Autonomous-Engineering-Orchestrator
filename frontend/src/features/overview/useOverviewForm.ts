import { useEffect, useState } from 'react';
import { api } from '../../api';
import type { BudgetStrategy } from '../../budgetTypes';
import type { ProjectSummary } from '../../types';

export const DEFAULT_SPEC = `# Project Implementation Scope

## Objective
Describe the target engineering outcome cleanly and unambiguously.

## Requirements
- Keep changes modular, strictly typed, and grounded in existing interfaces.
- Add comprehensive automated verification tests covering positive and negative paths.

## Acceptance Criteria
- All pytest / test suites pass cleanly.
- Changes stay isolated inside AEO git worktrees prior to integration review.`;

export function useOverviewForm({
  activeProject,
  isNewDraftMode,
}: {
  activeProject: ProjectSummary | null;
  isNewDraftMode: boolean;
}) {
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

  return {
    name,
    setName,
    rootPath,
    setRootPath,
    targetBranch,
    setTargetBranch,
    policy,
    setPolicy,
    strategy,
    setStrategy,
    sandbox,
    setSandbox,
    budgetStrategy,
    setBudgetStrategy,
    showAdvanced,
    setShowAdvanced,
    ghIssueRef,
    setGhIssueRef,
    importingIssue,
    issueError,
    spec,
    setSpec,
    expandedSpec,
    setExpandedSpec,
    handleImportIssue,
    canSubmitNew: Boolean(name.trim() && rootPath.trim() && spec.trim()),
  };
}
