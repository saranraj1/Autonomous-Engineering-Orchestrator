import { useEffect, useMemo, useState } from 'react';
import {
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import {
  AlertTriangle,
  Box,
  CheckCircle2,
  GitFork,
  Layers,
  Network,
  Play,
  ShieldCheck,
} from 'lucide-react';
import { CopyButton, EmptyNotice, PanelHeader, StatusPill, toneForStatus } from '../components/ui';
import type { BudgetAdmissionPreviewResponse, BudgetAdmissionTaskPreview } from '../budgetTypes';
import type { ConstitutionAudit, ProjectSummary, ReviewPresentation, TaskGraphPayload, TaskNodeData } from '../types';
import { Topology3DCanvas } from './Topology3DCanvas';

interface PlanDagViewProps {
  activeProject: ProjectSummary | null;
  graph: TaskGraphPayload | null;
  review: ReviewPresentation | null;
  constitution: ConstitutionAudit | null;
  admissionPreview?: BudgetAdmissionPreviewResponse | null;
  busy: string | null;
  errorMsg: string | null;
  onGeneratePlan: () => Promise<void>;
  onApprovePlan: (hash: string, notes: string) => Promise<void>;
  onRequestChanges: (hash: string, feedback: string) => Promise<void>;
  onRejectPlan: (hash: string, reason: string) => Promise<void>;
  onExecutePlan: () => Promise<void>;
}

function TaskGraphNode({ data }: NodeProps) {
  const payload = data as unknown as {
    task: TaskNodeData;
    selected: boolean;
    admission?: BudgetAdmissionTaskPreview;
  };
  const { task, selected, admission } = payload;
  const tone = toneForStatus(task.status);

  const badgeText = !admission
    ? ''
    : admission.verdict === 'COMPLETED'
      ? 'Done'
      : admission.verdict === 'ADMIT_DOWNGRADED'
        ? `Rescue -> ${admission.selected_model || 'cheap'} ($${admission.estimated_cost_usd.toFixed(3)})`
        : admission.verdict === 'DEFER_LOW_BUDGET'
          ? `Defer +$${admission.shortfall_usd.toFixed(3)}`
          : admission.verdict === 'BLOCKED_HIGH_RISK'
            ? `Lock +$${admission.shortfall_usd.toFixed(3)}`
            : `Fit $${admission.estimated_cost_usd.toFixed(3)}`;

  return (
    <div
      className={`w-[248px] rounded-[6px] p-3 bg-[#0a0b0e] border text-left transition-colors ${
        selected ? 'border-[#e4e4e7]' : 'border-[#252936] hover:border-[#3b4154]'
      }`}
    >
      <Handle type="target" position={Position.Left} className="!w-2 !h-2 !bg-[#525866] !border-[#0a0b0e]" />
      <div className="flex items-start justify-between gap-2">
        <div className="font-mono-data text-[11px] font-semibold text-[#f4f4f5] leading-snug">
          {task.id}: <span className="font-sans font-semibold">{task.title}</span>
        </div>
      </div>

      <div className="mt-2 flex items-center justify-between gap-2">
        <StatusPill label={task.status} tone={tone} dot />
        <span
          className={`font-mono-data text-[10px] truncate ${
            admission
              ? admission.verdict === 'ADMIT_DOWNGRADED'
                ? 'text-amber-300'
                : admission.verdict === 'DEFER_LOW_BUDGET' || admission.verdict === 'BLOCKED_HIGH_RISK'
                  ? 'text-red-300'
                  : 'text-[#8a909e]'
              : 'text-[#8a909e]'
          }`}
        >
          {admission ? badgeText : (task.priority || 'MEDIUM').toUpperCase()}
        </span>
      </div>

      {task.verification_commands && task.verification_commands.length > 0 && (
        <div className="mt-2 pt-2 border-t border-[#161922] font-mono-data text-[10.5px] text-[#8a909e] truncate">
          &gt; {task.verification_commands[0]}
        </div>
      )}
      <Handle type="source" position={Position.Right} className="!w-2 !h-2 !bg-[#525866] !border-[#0a0b0e]" />
    </div>
  );
}

const nodeTypes = { aeoTask: TaskGraphNode };

export function PlanDagView({
  activeProject,
  graph,
  review,
  constitution,
  admissionPreview,
  busy,
  errorMsg,
  onGeneratePlan,
  onApprovePlan,
  onRequestChanges,
  onRejectPlan,
  onExecutePlan,
}: PlanDagViewProps) {
  const [viewMode, setViewMode] = useState<'2d' | '3d'>('2d');
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [reviewerNote, setReviewerNote] = useState('Approved for isolated worktree execution.');

  useEffect(() => {
    if (graph?.tasks?.length && !selectedTaskId) {
      setSelectedTaskId(graph.tasks[0].id);
    }
  }, [graph, selectedTaskId]);

  const admissionByTask = useMemo(() => {
    const map: Record<string, BudgetAdmissionTaskPreview> = {};
    for (const item of admissionPreview?.tasks || []) {
      map[item.task_id] = item;
    }
    return map;
  }, [admissionPreview]);

  const { nodes, edges, tierColumns } = useMemo(() => {
    if (!graph) return { nodes: [] as Node[], edges: [] as Edge[], tierColumns: [] as number[] };
    const byTier = new Map<number, TaskNodeData[]>();
    for (const t of graph.tasks) {
      const list = byTier.get(t.tier || 1) || [];
      list.push(t);
      byTier.set(t.tier || 1, list);
    }
    const tiers = Array.from(byTier.keys()).sort((a, b) => a - b);

    const rfNodes: Node[] = [];
    for (const tier of tiers) {
      const col = byTier.get(tier) || [];
      col.forEach((task, rowIdx) => {
        rfNodes.push({
          id: task.id,
          type: 'aeoTask',
          position: { x: (tier - 1) * 305 + 24, y: rowIdx * 145 + 36 },
          data: { task, selected: task.id === selectedTaskId, admission: admissionByTask[task.id] },
        });
      });
    }

    const rfEdges: Edge[] = graph.edges.map((e, i) => ({
      id: `edge-${i}-${e.source}-${e.target}`,
      source: e.source,
      target: e.target,
      type: 'smoothstep',
      style: { stroke: '#4a5060', strokeWidth: 1.5 },
    }));

    return { nodes: rfNodes, edges: rfEdges, tierColumns: tiers };
  }, [graph, selectedTaskId, admissionByTask]);

  const selectedTask = graph?.tasks.find((t) => t.id === selectedTaskId) || graph?.tasks[0] || null;
  const contentHash = review?.content_hash || '';
  const hardViolations = constitution?.critical_violations_count ?? 0;
  const warningsCount = review?.quality_warnings?.length ?? 0;
  const graphStatus = (graph?.status || '').toUpperCase();
  const canApprove = graphStatus === 'DRAFT' && Boolean(contentHash) && Boolean(reviewerNote.trim());
  const isApprovedOrActive = graphStatus === 'APPROVED' || graphStatus === 'ACTIVE';

  if (!activeProject) {
    return (
      <EmptyNotice
        title="No Project Selected"
        description="Select a workspace from the top bar or complete Overview & Intake to inspect and authorize a task graph."
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">Plan & DAG Gate</h1>
          <p className="text-[12.5px] text-[#8a909e] mt-0.5">
            Review, verify, and authorize the model-generated execution plan before worktree execution.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-[5px] bg-[#0a0b0e] border border-[#1d2028] p-0.5">
            <button
              type="button"
              onClick={() => setViewMode('2d')}
              className={`px-2.5 py-1 rounded text-[11.5px] font-medium flex items-center gap-1.5 ${
                viewMode === '2d' ? 'bg-[#171a23] text-[#f4f4f5]' : 'text-[#8a909e] hover:text-[#e4e4e7]'
              }`}
            >
              <Network className="w-3.5 h-3.5" />
              <span>2D Graph</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('3d')}
              className={`px-2.5 py-1 rounded text-[11.5px] font-medium flex items-center gap-1.5 ${
                viewMode === '3d' ? 'bg-[#171a23] text-[#f4f4f5]' : 'text-[#8a909e] hover:text-[#e4e4e7]'
              }`}
            >
              <Box className="w-3.5 h-3.5" />
              <span>3D Topology</span>
            </button>
          </div>
          {isApprovedOrActive && (
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={onExecutePlan}
              className="aeo-btn-primary px-3.5 py-1.5 text-[12px] flex items-center gap-1.5"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{busy === 'execute' ? 'Starting...' : 'Execute Plan in Worktrees'}</span>
            </button>
          )}
        </div>
      </div>

      {errorMsg && (
        <div className="aeo-panel border-red-500/40 bg-red-950/20 px-4 py-2.5 text-[12px] text-red-300">
          {errorMsg}
        </div>
      )}

      {!graph ? (
        <EmptyNotice
          title="No Task Graph Generated Yet"
          description="Generate a candidate DAG for this project to inspect execution tiers, Constitution compliance, and cryptographic sign-off hash."
          action={
            <button type="button" disabled={Boolean(busy)} onClick={onGeneratePlan} className="aeo-btn-primary px-4 py-2 text-[12.5px]">
              {busy === 'plan' ? 'Generating Plan...' : 'Generate Candidate Plan'}
            </button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
          {/* Left: Candidate Task Graph */}
          <section className="aeo-panel xl:col-span-8 overflow-hidden">
            <PanelHeader
              icon={<GitFork className="w-4 h-4" />}
              title={`Candidate Task Graph • v${graph.version} ${graph.status}`}
              subtitle="Model-generated execution plan with dependencies, risk, and verification strategy."
              right={
                <div className="flex items-center gap-2">
                  <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[11px] text-[#c4c7d0]">
                    <Layers className="w-3 h-3 text-[#8a909e]" />
                    <span>{String(review?.source || graph.metadata?.planner_source || 'live_planner')}</span>
                  </span>
                  <StatusPill
                    label={`${hardViolations} Hard Violations`}
                    tone={hardViolations === 0 ? 'success' : 'danger'}
                    dot
                  />
                </div>
              }
            />

            <div className="p-3 space-y-3">
              {admissionPreview && (
                <div className="rounded-[5px] border border-[#1d2028] bg-[#07080a] px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-[11.5px] font-mono-data">
                  <div className="flex flex-wrap items-center gap-3 text-[#c4c7d0]">
                    <span className="text-[#7dd3fc] font-semibold">
                      Budget Forecast ({admissionPreview.budget_strategy})
                    </span>
                    <span>
                      Rem: ${admissionPreview.remaining_budget.remaining_usd.toFixed(4)} /{' '}
                      {admissionPreview.remaining_budget.remaining_tokens.toLocaleString()} tok
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="px-2 py-0.5 rounded bg-emerald-950/30 border border-emerald-500/30 text-emerald-300">
                      {admissionPreview.summary.admit_primary} Primary
                    </span>
                    <span className="px-2 py-0.5 rounded bg-amber-950/30 border border-amber-500/30 text-amber-300">
                      {admissionPreview.summary.admit_downgraded} Rescued
                    </span>
                    <span className="px-2 py-0.5 rounded bg-red-950/30 border border-red-500/30 text-red-300">
                      {admissionPreview.summary.defer_low_budget + admissionPreview.summary.blocked_high_risk}{' '}
                      Deferred/Locked
                    </span>
                  </div>
                </div>
              )}

              {/* Tier column strip */}
              {tierColumns.length > 0 && viewMode === '2d' && (
                <div className="flex flex-wrap gap-2">
                  {tierColumns.map((t) => (
                    <span
                      key={t}
                      className="px-2.5 py-1 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[10.5px] uppercase tracking-wider text-[#8a909e]"
                    >
                      Tier {t} (Depth {t})
                    </span>
                  ))}
                </div>
              )}

              {viewMode === '2d' ? (
                <div className="w-full h-[430px] rounded-[5px] overflow-hidden border border-[#1d2028]">
                  <ReactFlow
                    nodes={nodes}
                    edges={edges}
                    nodeTypes={nodeTypes}
                    onNodeClick={(_, n) => setSelectedTaskId(n.id)}
                    fitView
                    fitViewOptions={{ padding: 0.18 }}
                  >
                    <Background color="#181b23" gap={20} size={1} />
                    <Controls showInteractive={false} />
                  </ReactFlow>
                </div>
              ) : (
                <Topology3DCanvas
                  graph={graph}
                  selectedTaskId={selectedTask?.id || null}
                  onSelectTask={(t) => setSelectedTaskId(t.id)}
                />
              )}

              {/* Selected Node Detail Bar */}
              {selectedTask && (
                <div className="aeo-well px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12px]">
                  <div className="min-w-0 flex-1">
                    <div className="font-mono-data text-[11px] text-[#f4f4f5]">
                      Selected: <span className="font-semibold">{selectedTask.id}</span> — {selectedTask.title}
                    </div>
                    <div className="text-[11.5px] text-[#8a909e] truncate mt-0.5">{selectedTask.description}</div>
                  </div>
                  <div className="font-mono-data text-[11px] text-[#c4c7d0] shrink-0">
                    Deps: {selectedTask.dependencies.length ? selectedTask.dependencies.join(', ') : 'None (Root)'}
                  </div>
                </div>
              )}

              {/* Graph Summary Bar */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1">
                {[
                  { label: 'Tasks', val: String(graph.metrics.tasks_count) },
                  { label: 'Max Depth', val: String(graph.metrics.max_depth) },
                  { label: 'Fanout (max)', val: String(graph.metrics.max_fanout) },
                  { label: 'Constitution', val: constitution?.risk_level || 'LOW' },
                ].map((m) => (
                  <div key={m.label} className="aeo-well px-3 py-2 flex items-center justify-between">
                    <span className="text-[11px] text-[#8a909e]">{m.label}</span>
                    <span className="font-mono-data text-[13px] font-semibold text-[#f4f4f5]">{m.val}</span>
                  </div>
                ))}
              </div>
            </div>
          </section>

          {/* Right: Human Plan Gate */}
          <aside className="aeo-panel xl:col-span-4">
            <PanelHeader
              icon={<ShieldCheck className="w-4 h-4" />}
              title="Human Plan Gate • Cryptographic Sign-off"
              subtitle="Final human authorization for isolated worktree execution."
            />

            <div className="p-4 space-y-4">
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <span className="text-[11.5px] font-medium text-[#c4c7d0]">Canonical Graph Hash</span>
                  {contentHash && <CopyButton value={contentHash} label="Copy canonical graph hash" />}
                </div>
                <div className="aeo-well p-2.5 font-mono-data text-[11px] text-[#e4e4e7] break-all select-all">
                  {contentHash || '—'}
                </div>
              </div>

              <div className="aeo-well p-3 space-y-2">
                <div className="text-[11.5px] font-semibold text-[#f4f4f5]">Compliance & Metrics</div>
                <div className="flex items-center justify-between text-[12px]">
                  <span className="flex items-center gap-1.5 text-[#c4c7d0]">
                    <CheckCircle2 className="w-3.5 h-3.5 text-[#8a909e]" />
                    <span>Constitution Compliance</span>
                  </span>
                  <StatusPill
                    label={constitution?.is_compliant ? 'PASS' : 'VIOLATION'}
                    tone={constitution?.is_compliant ? 'success' : 'danger'}
                  />
                </div>
                <div className="flex items-center justify-between text-[12px] text-[#c4c7d0]">
                  <span>Tasks • Depth • Fanout</span>
                  <span className="font-mono-data text-[#f4f4f5]">
                    {graph.metrics.tasks_count} • {graph.metrics.max_depth} • {graph.metrics.max_fanout}
                  </span>
                </div>
                <div className="flex items-center justify-between text-[12px] text-[#c4c7d0]">
                  <span className="flex items-center gap-1.5">
                    <AlertTriangle className="w-3.5 h-3.5 text-[#8a909e]" />
                    <span>Quality Warnings</span>
                  </span>
                  <span className="font-mono-data text-[#f4f4f5]">{warningsCount}</span>
                </div>
              </div>

              <div>
                <label className="block text-[11.5px] font-medium text-[#c4c7d0] mb-1.5">
                  Reviewer Note *
                </label>
                <textarea
                  value={reviewerNote}
                  onChange={(e) => setReviewerNote(e.target.value)}
                  rows={3}
                  className="w-full p-2.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#e4e4e7] resize-y"
                  placeholder="Enter authorization note, change request feedback, or rejection reason..."
                />
              </div>

              <div className="space-y-2">
                <button
                  type="button"
                  disabled={!canApprove || Boolean(busy)}
                  onClick={() => onApprovePlan(contentHash, reviewerNote.trim())}
                  className="aeo-btn-primary w-full py-2.5 px-3 text-[12.5px] flex items-center justify-center gap-2"
                >
                  <ShieldCheck className="w-4 h-4" />
                  <span>
                    {isApprovedOrActive
                      ? `Plan ${graphStatus}`
                      : busy === 'approve'
                        ? 'Signing Plan...'
                        : 'Cryptographically Approve Plan'}
                  </span>
                </button>

                <button
                  type="button"
                  disabled={graphStatus !== 'DRAFT' || Boolean(busy)}
                  onClick={() => onRequestChanges(contentHash, reviewerNote.trim() || 'Changes requested.')}
                  className="aeo-btn-secondary w-full py-2 px-3 text-[12px]"
                >
                  Request Plan Changes
                </button>

                <button
                  type="button"
                  disabled={graphStatus !== 'DRAFT' || Boolean(busy)}
                  onClick={() => onRejectPlan(contentHash, reviewerNote.trim() || 'Rejected by operator.')}
                  className="w-full py-1.5 text-[11.5px] text-[#f87171] hover:underline disabled:opacity-40"
                >
                  Reject Plan
                </button>
              </div>
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
