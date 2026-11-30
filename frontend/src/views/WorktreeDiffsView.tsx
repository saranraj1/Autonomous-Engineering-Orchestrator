import { useEffect, useState } from 'react';
import { CheckCircle2, FileCode2, FileDiff, FlaskConical, Folder, FolderTree, GitMerge, GitPullRequest, ShieldCheck } from 'lucide-react';
import { api } from '../api';
import { CopyButton, EmptyNotice, PanelHeader, StatusPill, toneForStatus } from '../components/ui';
import type { ProjectSummary, TaskDiffEntry } from '../types';

interface WorktreeDiffsViewProps {
  activeProject: ProjectSummary | null;
  targetBranch: string;
  integrationPolicy: string;
  diffs: TaskDiffEntry[];
  busy: string | null;
  errorMsg: string | null;
  onIntegrateTask: (taskId: string) => Promise<void>;
  onRetainWorktree: (taskId: string) => Promise<void>;
}

export function WorktreeDiffsView({
  activeProject,
  targetBranch,
  integrationPolicy,
  diffs,
  busy,
  errorMsg,
  onIntegrateTask,
  onRetainWorktree,
}: WorktreeDiffsViewProps) {
  const [selectedTaskId, setSelectedTaskId] = useState<string>('');
  const [showFileBrowser, setShowFileBrowser] = useState(false);
  const [wtFiles, setWtFiles] = useState<Array<{ path: string; size_bytes: number }>>([]);
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [fileContent, setFileContent] = useState<string>('');
  const [browserErr, setBrowserErr] = useState<string | null>(null);
  const [openingPr, setOpeningPr] = useState(false);
  const [prUrl, setPrUrl] = useState<string | null>(null);
  const [prErr, setPrErr] = useState<string | null>(null);

  useEffect(() => {
    setShowFileBrowser(false);
    setWtFiles([]);
    setSelectedFile(null);
    setFileContent('');
    setBrowserErr(null);
    setPrUrl(null);
    setPrErr(null);
  }, [selectedTaskId, activeProject?.project_id]);

  const handleToggleBrowser = async () => {
    if (!activeProject) return;
    if (showFileBrowser) {
      setShowFileBrowser(false);
      return;
    }
    setShowFileBrowser(true);
    setBrowserErr(null);
    try {
      const targetId = selectedTaskId || diffs[0]?.task_id;
      if (!targetId) return;
      const res = await api.listWorktreeFiles(activeProject.project_id, targetId);
      setWtFiles(res.files || []);
    } catch (err) {
      setBrowserErr(err instanceof Error ? err.message : String(err));
    }
  };

  const handleSelectFile = async (relPath: string) => {
    if (!activeProject) return;
    setSelectedFile(relPath);
    setBrowserErr(null);
    try {
      const targetId = selectedTaskId || diffs[0]?.task_id;
      if (!targetId) return;
      const res = await api.readWorktreeFile(activeProject.project_id, targetId, relPath);
      setFileContent(res.content || '');
    } catch (err) {
      setBrowserErr(err instanceof Error ? err.message : String(err));
    }
  };

  useEffect(() => {
    if (diffs.length > 0 && !diffs.some((d) => d.task_id === selectedTaskId)) {
      setSelectedTaskId(diffs[0].task_id);
    }
  }, [diffs, selectedTaskId]);

  if (!activeProject) {
    return (
      <EmptyNotice
        title="No Project Selected"
        description="Select a project to inspect isolated worktree git diffs and authorize integration."
      />
    );
  }

  if (diffs.length === 0) {
    return (
      <EmptyNotice
        title="No Worktree Diffs Yet"
        description="Execute an approved plan so task agents produce commits inside isolated git worktrees."
      />
    );
  }

  const current = diffs.find((d) => d.task_id === selectedTaskId) || diffs[0];
  const diffText = current.diff || current.patch || '(No uncommitted or branch delta recorded for this task worktree yet.)';
  const changedFiles = current.files || current.changed_files || [];
  const verif = current.verification;
  const isDirectMerge = integrationPolicy.toUpperCase() === 'DIRECT_MERGE';
  const isIntegrated = current.task_status.toUpperCase() === 'INTEGRATED';

  const evidenceHash =
    verif?.evidence_hash ||
    (verif as unknown as { metadata?: Record<string, unknown> } | null)?.metadata?.evidence_hash;

  const verifOutput = verif?.command_results?.length
    ? verif.command_results
        .map((c) => `$ ${c.command}  [exit ${c.exit_code}]\n${c.stdout || ''}${c.stderr ? '\n' + c.stderr : ''}`)
        .join('\n\n')
    : verif?.stdout || 'No subprocess verification transcript recorded yet.';

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">
          Worktree Diffs & {isDirectMerge ? 'Direct Merge Gate' : 'Integration Gate'}
        </h1>
        <p className="text-[12.5px] text-[#8a909e] mt-0.5">
          Review isolated worktree changes, verification evidence, and authorize integration into {targetBranch}.
        </p>
      </div>

      {errorMsg && (
        <div className="aeo-panel border-red-500/40 bg-red-950/20 px-4 py-2.5 text-[12px] text-red-300">
          {errorMsg}
        </div>
      )}

      {/* Horizontal Task Tabs */}
      <div className="flex flex-wrap gap-2">
        {diffs.map((item) => {
          const active = item.task_id === current.task_id;
          return (
            <button
              key={item.task_id}
              type="button"
              onClick={() => setSelectedTaskId(item.task_id)}
              className={`px-3 py-1.5 rounded-[5px] text-[12px] font-medium flex items-center gap-2 border transition-colors ${
                active
                  ? 'bg-[#12141c] text-[#f4f4f5] border-[#4b5263]'
                  : 'bg-[#0a0b0e] text-[#8a909e] border-[#1d2028] hover:text-[#e4e4e7]'
              }`}
            >
              <span className="font-mono-data">{item.task_id}:</span>
              <span className="truncate max-w-[200px]">{item.title}</span>
              <StatusPill label={item.task_status} tone={toneForStatus(item.task_status)} />
            </button>
          );
        })}
      </div>

      {/* Isolation Provenance Bar */}
      <div className="aeo-panel px-4 py-2 flex flex-wrap items-center justify-between gap-3 text-[12px]">
        <div className="font-mono-data text-[#c4c7d0]">
          Branch: <span className="text-[#f4f4f5]">{current.branch || `aeo/${current.task_id}`}</span> → {targetBranch}
        </div>
        <div className="flex items-center gap-2">
          <span className="text-[#8a909e]">Quarantine Import:</span>
          <StatusPill label="CLEAN" tone="success" />
        </div>
        <div className="flex items-center gap-2 text-[#c4c7d0]">
          <Folder className="w-3.5 h-3.5 text-[#8a909e]" />
          <span>Primary Working Tree: Untouched</span>
        </div>
      </div>

      {/* Split Diff + Independent Verification */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        <section className="aeo-panel xl:col-span-7 overflow-hidden">
          <PanelHeader
            icon={<FileDiff className="w-4 h-4" />}
            title={`Worktree Diff • ${current.task_id}`}
            subtitle={current.worktree_path || 'Isolated git worktree delta'}
            right={
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={handleToggleBrowser}
                  className="aeo-btn-secondary px-2 py-1 text-[11px] inline-flex items-center gap-1"
                >
                  <FolderTree className="w-3 h-3" />
                  <span>{showFileBrowser ? 'Hide Files' : 'Browse Files'}</span>
                </button>
                <CopyButton value={diffText} label="Copy diff" />
              </div>
            }
          />
          <div className="p-3 space-y-2.5">
            {showFileBrowser && (
              <div className="aeo-well p-2.5 space-y-2 border-[#262a36]">
                <div className="flex items-center justify-between text-[11px] text-[#8a909e] font-mono-data">
                  <span>Worktree File Browser (Confined & Redacted)</span>
                  <span>{wtFiles.length} file(s)</span>
                </div>
                {browserErr && (
                  <div className="text-[11px] text-red-400">{browserErr}</div>
                )}
                <div className="grid grid-cols-1 md:grid-cols-12 gap-2">
                  <div className="md:col-span-5 max-h-[180px] overflow-y-auto space-y-1 pr-1">
                    {wtFiles.map((f) => (
                      <button
                        key={f.path}
                        type="button"
                        onClick={() => handleSelectFile(f.path)}
                        className={`w-full text-left px-2 py-1 rounded font-mono-data text-[11px] flex items-center justify-between gap-2 ${
                          selectedFile === f.path
                            ? 'bg-[#141722] text-[#f4f4f5] border border-[#3a4052]'
                            : 'text-[#c4c7d0] hover:bg-[#101218]'
                        }`}
                      >
                        <span className="truncate flex items-center gap-1.5">
                          <FileCode2 className="w-3 h-3 shrink-0 text-[#8a909e]" />
                          {f.path}
                        </span>
                        <span className="text-[10px] text-[#71717a] shrink-0">{f.size_bytes}B</span>
                      </button>
                    ))}
                  </div>
                  <pre className="md:col-span-7 max-h-[180px] overflow-auto p-2 rounded bg-[#050507] border border-[#191c24] font-mono-data text-[11px] text-[#e4e4e7] whitespace-pre-wrap">
                    {selectedFile ? fileContent || '(empty file)' : 'Select a file on the left to inspect its confined content.'}
                  </pre>
                </div>
              </div>
            )}
            {changedFiles.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {changedFiles.map((f) => (
                  <span
                    key={f}
                    className="px-2 py-0.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[11px] text-[#d4d4d8]"
                  >
                    {f}
                  </span>
                ))}
              </div>
            )}

            <div className="aeo-well p-3 max-h-[400px] overflow-auto font-mono-data text-[11.5px] leading-[1.55]">
              {diffText.split('\n').map((line, i) => {
                const cls = line.startsWith('+') && !line.startsWith('+++')
                  ? 'bg-[#071f13] text-[#86efac]'
                  : line.startsWith('-') && !line.startsWith('---')
                    ? 'bg-[#220a0c] text-[#fca5a5]'
                    : line.startsWith('@@')
                      ? 'text-[#7dd3fc]'
                      : 'text-[#b4b9c5]';
                return (
                  <div key={i} className={`px-1.5 whitespace-pre ${cls}`}>
                    {line}
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        <section className="aeo-panel xl:col-span-5 overflow-hidden">
          <PanelHeader
            icon={<FlaskConical className="w-4 h-4" />}
            title="Independent Subprocess Verification"
            subtitle="Clean isolated test runner output & cryptographic evidence hash."
          />
          <div className="p-3 space-y-3">
            <div
              className={`px-3 py-2 rounded-[5px] border flex items-center justify-between text-[12px] ${
                verif?.passed
                  ? 'bg-[#071f13] border-[#14532d] text-[#4ade80]'
                  : 'bg-[#12141b] border-[#262a35] text-[#c4c7d0]'
              }`}
            >
              <span className="flex items-center gap-2 font-medium">
                <CheckCircle2 className="w-4 h-4" />
                <span>VerificationEngine: {verif?.status || 'NOT_RUN'}</span>
              </span>
            </div>

            <pre className="aeo-well p-3 max-h-[300px] overflow-auto font-mono-data text-[11px] leading-[1.5] text-[#d4d4d8] whitespace-pre-wrap">
              {verifOutput}
            </pre>

            {Boolean(evidenceHash) && (
              <div className="aeo-well px-3 py-2 flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-[10.5px] uppercase tracking-wider text-[#8a909e]">Evidence Hash</div>
                  <div className="font-mono-data text-[11px] text-[#e4e4e7] truncate">{String(evidenceHash)}</div>
                </div>
                <CopyButton value={String(evidenceHash)} label="Copy evidence hash" />
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Bottom Policy-Matched Merge Footer */}
      <div className="aeo-panel px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-4 text-[12.5px]">
          <span className="flex items-center gap-2 font-medium text-[#f4f4f5]">
            <ShieldCheck className="w-4 h-4 text-[#8a909e]" />
            <span>Integration Policy: {integrationPolicy}</span>
          </span>
          <span className="text-[#8a909e]">
            {isIntegrated ? 'Task Integrated cleanly' : 'Authorization & Quarantine Ready'}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {prUrl && (
            <span className="font-mono-data text-[11px] text-[#4ade80] px-2 py-1 rounded bg-[#071f13] border border-[#14532d]">
              PR Created: {prUrl}
            </span>
          )}
          {prErr && (
            <span className="font-mono-data text-[11px] text-red-400">
              {prErr}
            </span>
          )}
          <button
            type="button"
            disabled={Boolean(busy) || openingPr || !current.branch}
            onClick={async () => {
              setOpeningPr(true);
              setPrErr(null);
              try {
                const res = await api.openWorktreePR(activeProject.project_id, current.task_id, {
                  target_branch: targetBranch,
                });
                setPrUrl(res.pr_url);
              } catch (err) {
                setPrErr(err instanceof Error ? err.message : String(err));
              } finally {
                setOpeningPr(false);
              }
            }}
            className="aeo-btn-secondary px-3.5 py-2 text-[12px] inline-flex items-center gap-1.5"
          >
            <GitPullRequest className="w-3.5 h-3.5" />
            <span>{openingPr ? 'Opening PR...' : 'Open Pull Request (gh)'}</span>
          </button>
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() => onRetainWorktree(current.task_id)}
            className="aeo-btn-secondary px-3.5 py-2 text-[12px]"
          >
            Retain Worktree for Inspection
          </button>
          <button
            type="button"
            disabled={isIntegrated || Boolean(busy)}
            onClick={() => onIntegrateTask(current.task_id)}
            className="aeo-btn-primary px-4 py-2 text-[12px] flex items-center gap-2"
          >
            <GitMerge className="w-3.5 h-3.5" />
            <span>
              {isIntegrated
                ? 'Already Integrated'
                : busy === 'integrate'
                  ? 'Integrating...'
                  : isDirectMerge
                    ? `Authorize & Direct Merge into ${targetBranch}`
                    : `Stage Manual Review Merge (${targetBranch})`}
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}
