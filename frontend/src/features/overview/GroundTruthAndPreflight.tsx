import { CheckSquare, Layers } from 'lucide-react';
import { PanelHeader, StatusPill, toneForStatus } from '../../components/ui';
import type { HealthResponse, ProjectSummary, RepoInspectResult } from '../../types';

export function GroundTruthAndPreflight({
  activeProject,
  targetBranch,
  health,
  inspectResult,
}: {
  activeProject: ProjectSummary | null;
  targetBranch: string;
  health: HealthResponse | null;
  inspectResult: RepoInspectResult | null;
}) {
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

  return (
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
  );
}
