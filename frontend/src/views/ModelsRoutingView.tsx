import { useState } from 'react';
import { Activity, Coins, GitCompare, Play, RefreshCw, Shield, Wifi } from 'lucide-react';
import { EmptyNotice, PanelHeader, StatusPill, toneForStatus } from '../components/ui';
import type { EconomicsSummary, EndpointSummary, ProjectSummary } from '../types';

interface ModelsRoutingViewProps {
  activeProject: ProjectSummary | null;
  primaryRuntime: Record<string, unknown> | null;
  endpoints: EndpointSummary[];
  economics: EconomicsSummary | null;
  intelligence: Record<string, unknown> | null;
  policiesState: { active_policy: Record<string, unknown>; scorecards: Array<Record<string, unknown>> } | null;
  onPing: (name: string) => Promise<{ provider: string; status: string; reachable: boolean; latency_ms: number; detail: string }>;
  onDryRun: (title: string, desc: string) => Promise<Record<string, unknown>>;
  onMutateBudget: (newLimit: number, reason: string) => Promise<void>;
  onRollbackPolicy: (targetVersion: string, reason: string) => Promise<void>;
}

export function ModelsRoutingView({
  activeProject,
  primaryRuntime,
  endpoints,
  economics,
  intelligence,
  policiesState,
  onPing,
  onDryRun,
  onMutateBudget,
  onRollbackPolicy,
}: ModelsRoutingViewProps) {
  const [pingMap, setPingMap] = useState<Record<string, { status: string; reachable: boolean; latency_ms: number; detail: string }>>({});
  const [pinging, setPinging] = useState<string | null>(null);

  const [dryTitle, setDryTitle] = useState('Implement PostgreSQL schema migration and JWT verification');
  const [dryResult, setDryResult] = useState<Record<string, unknown> | null>(null);
  const [runningDry, setRunningDry] = useState(false);

  const [budgetLimit, setBudgetLimit] = useState(String(economics?.budget_limit_usd ?? 25.0));
  const [budgetReason, setBudgetReason] = useState('Adjust budget limit for multi-task verification run.');
  const [budgetBusy, setBudgetBusy] = useState(false);

  const [rollbackVer, setRollbackVer] = useState('v1.0.0');
  const [rollbackReason, setRollbackReason] = useState('Revert routing policy version via control plane.');
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const handlePing = async (name: string) => {
    setPinging(name);
    try {
      const res = await onPing(name);
      setPingMap((prev) => ({ ...prev, [name]: res }));
    } finally {
      setPinging(null);
    }
  };

  const handleDryRun = async () => {
    if (!dryTitle.trim()) return;
    setRunningDry(true);
    try {
      const res = await onDryRun(dryTitle.trim(), dryTitle.trim());
      setDryResult(res);
    } finally {
      setRunningDry(false);
    }
  };

  const handleMutateBudget = async () => {
    const val = Number(budgetLimit);
    if (!Number.isFinite(val) || val <= 0 || !budgetReason.trim()) return;
    setBudgetBusy(true);
    setStatusMsg(null);
    try {
      await onMutateBudget(val, budgetReason.trim());
      setStatusMsg(`Budget ceiling updated cleanly to $${val.toFixed(2)}.`);
    } finally {
      setBudgetBusy(false);
    }
  };

  const spend = economics?.total_estimated_spend_usd ?? 0;
  const maxSpend = economics?.budget_limit_usd ?? 100;
  const spendPct = maxSpend > 0 ? Math.min(100, (spend / maxSpend) * 100) : 0;
  const tokens = economics?.total_tokens ?? 0;
  const maxTokens = economics?.max_tokens_total ?? 10_000_000;
  const tokensPct = maxTokens > 0 ? Math.min(100, (tokens / maxTokens) * 100) : 0;

  const candidates = (dryResult?.candidate_scores as Array<Record<string, unknown>> | undefined) || [];
  const activePolicy = (policiesState?.active_policy || {}) as Record<string, unknown>;
  const providerStats = ((intelligence?.intelligence as Record<string, unknown> | undefined)?.provider_metrics as Array<Record<string, unknown>>) || [];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">Models & Routing</h1>
        <p className="text-[12.5px] text-[#8a909e] mt-0.5">
          Provider management, DynamicModelRouter scoring, cost controls, and policy governance.
        </p>
      </div>

      {statusMsg && (
        <div className="aeo-panel border-emerald-500/40 bg-emerald-950/20 px-4 py-2 text-[12px] text-emerald-300">
          {statusMsg}
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
        {/* Card 1: Fallback Chain & Key Pool */}
        <section className="aeo-panel">
          <PanelHeader
            icon={<Wifi className="w-4 h-4" />}
            title="Multi-Provider Fallback Chain & Key Pool"
            subtitle="Configured inference endpoints, masked key pools, and live reachability checks."
          />
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[12px]">
              <thead className="border-b border-[#1d2028] text-[10.5px] font-mono-data uppercase text-[#8a909e] bg-[#07080a]">
                <tr>
                  <th className="px-3.5 py-2">Tier</th>
                  <th className="px-3.5 py-2">Provider / Model</th>
                  <th className="px-3.5 py-2">Key Pool & Status</th>
                  <th className="px-3.5 py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#171920]">
                {primaryRuntime && (
                  <tr>
                    <td className="px-3.5 py-2.5 font-mono-data text-[#8a909e]">1</td>
                    <td className="px-3.5 py-2.5">
                      <div className="font-medium text-[#f4f4f5]">Antigravity SDK</div>
                      <div className="font-mono-data text-[11px] text-[#8a909e]">{String(primaryRuntime.model_id || 'primary-sdk')}</div>
                    </td>
                    <td className="px-3.5 py-2.5">
                      <StatusPill label={pingMap['antigravity']?.status || 'ACTIVE / HEALTHY'} tone="success" dot />
                      <div className="font-mono-data text-[11px] text-[#8a909e] mt-1">
                        {pingMap['antigravity'] ? `${pingMap['antigravity'].latency_ms} ms` : '(sdk, local)'}
                      </div>
                    </td>
                    <td className="px-3.5 py-2.5 text-right">
                      <button
                        type="button"
                        disabled={pinging === 'antigravity'}
                        onClick={() => handlePing('antigravity')}
                        className="aeo-btn-secondary px-2.5 py-1 text-[11px] inline-flex items-center gap-1"
                      >
                        <Play className="w-3 h-3" />
                        <span>{pinging === 'antigravity' ? 'Pinging...' : 'Test Ping'}</span>
                      </button>
                    </td>
                  </tr>
                )}
                {endpoints.map((ep, idx) => {
                  const ping = pingMap[ep.name];
                  return (
                    <tr key={ep.name}>
                      <td className="px-3.5 py-2.5 font-mono-data text-[#8a909e]">{idx + 2}</td>
                      <td className="px-3.5 py-2.5">
                        <div className="font-medium text-[#f4f4f5]">
                          {ep.name.toLowerCase() === ep.provider.toLowerCase() ? ep.name : `${ep.name} (${ep.provider})`}
                        </div>
                        <div className="font-mono-data text-[11px] text-[#8a909e]">{ep.model_id}</div>
                      </td>
                      <td className="px-3.5 py-2.5">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <StatusPill
                            label={ping ? ping.status : ep.key_count > 0 || ep.provider === 'ollama' ? 'CONFIGURED' : 'STANDBY'}
                            tone={toneForStatus(ping ? ping.status : ep.key_count > 0 || ep.provider === 'ollama' ? 'PASS' : 'STANDBY')}
                            dot
                          />
                          <span className="font-mono-data text-[11px] text-[#c4c7d0]">{ep.key_count} key(s)</span>
                        </div>
                        {ep.masked_keys.length > 0 && (
                          <div className="font-mono-data text-[10.5px] text-[#8a909e] mt-1">
                            {ep.masked_keys.slice(0, 2).join(' • ')}
                            {ep.masked_keys.length > 2 ? ` +${ep.masked_keys.length - 2} more` : ''}
                          </div>
                        )}
                        {ping && (
                          <div className="font-mono-data text-[10.5px] text-[#8a909e] mt-0.5">
                            {ping.latency_ms} ms — {ping.detail}
                          </div>
                        )}
                      </td>
                      <td className="px-3.5 py-2.5 text-right">
                        <button
                          type="button"
                          disabled={pinging === ep.name}
                          onClick={() => handlePing(ep.name)}
                          className="aeo-btn-secondary px-2.5 py-1 text-[11px] inline-flex items-center gap-1"
                        >
                          <Play className="w-3 h-3" />
                          <span>{pinging === ep.name ? 'Pinging...' : 'Test Ping'}</span>
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        {/* Card 2: DynamicModelRouter Dry-Run */}
        <section className="aeo-panel">
          <PanelHeader
            icon={<GitCompare className="w-4 h-4" />}
            title="DynamicModelRouter Dry-Run & Circuit Breakers"
            subtitle="Classify task complexity, evaluate multi-factor scores, and preview routing without spending tokens."
          />
          <div className="p-4 space-y-3">
            <div className="flex gap-2">
              <input
                value={dryTitle}
                onChange={(e) => setDryTitle(e.target.value)}
                placeholder="Enter synthetic or real task title to score..."
                className="flex-1 px-3 py-1.5 rounded bg-[#07080a] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
              />
              <button
                type="button"
                disabled={runningDry || !dryTitle.trim()}
                onClick={handleDryRun}
                className="aeo-btn-secondary px-3 py-1.5 text-[12px] inline-flex items-center gap-1.5 shrink-0"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${runningDry ? 'animate-spin' : ''}`} />
                <span>{runningDry ? 'Scoring...' : 'Dry-Run'}</span>
              </button>
            </div>

            {dryResult && (
              <div className="aeo-well p-3 space-y-2 text-[12px]">
                <div className="flex flex-wrap items-center justify-between gap-2 font-mono-data text-[11px]">
                  <span>
                    Category: <strong className="text-[#f4f4f5]">{String(dryResult.category ?? dryResult.task_category ?? 'UNKNOWN')}</strong>
                  </span>
                  <span>
                    Risk: <strong className="text-[#f4f4f5]">{String(dryResult.risk_level ?? 'HIGH_RISK')}</strong>
                  </span>
                  <span>
                    Complexity: <strong className="text-[#f4f4f5]">{String(dryResult.complexity_score ?? '')} ({String(dryResult.complexity_tier ?? '')})</strong>
                  </span>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-[#161922] font-mono-data text-[11px]">
                  <span>
                    Selected: <strong className="text-[#4ade80]">{String(dryResult.selected_provider)} / {String(dryResult.selected_model)}</strong>
                  </span>
                  <StatusPill
                    label={`Circuit: ${String(dryResult.circuit_breaker_status || 'CLOSED')}`}
                    tone={toneForStatus(String(dryResult.circuit_breaker_status || 'CLOSED'))}
                  />
                </div>
              </div>
            )}

            <div className="aeo-well overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead className="border-b border-[#1d2028] font-mono-data text-[10px] uppercase text-[#8a909e]">
                  <tr>
                    <th className="px-2.5 py-2">Candidate</th>
                    <th className="px-2 py-2 text-right whitespace-nowrap">Cap</th>
                    <th className="px-2 py-2 text-right whitespace-nowrap">Cost</th>
                    <th className="px-2 py-2 text-right whitespace-nowrap">Lat</th>
                    <th className="px-2 py-2 text-right whitespace-nowrap">Health</th>
                    <th className="px-2.5 py-2 text-right whitespace-nowrap">Total</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#161922] font-mono-data">
                  {candidates.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-3 py-4 text-center text-[#8a909e]">
                        Click Dry-Run to score live candidate endpoints.
                      </td>
                    </tr>
                  ) : (
                    candidates.map((c, idx) => {
                      const qualScore = Number(c.quality_score ?? c.capability_score ?? 0);
                      const healthPen = Number(c.health_penalty ?? 0);
                      const healthScore = c.health_score !== undefined ? Number(c.health_score) : (healthPen === 0 ? 1.0 : 0.0);
                      const eligible = c.is_eligible !== false;
                      const isSelected = String(c.provider) === String(dryResult?.selected_provider) && String(c.model) === String(dryResult?.selected_model);
                      return (
                      <tr key={idx} className={!eligible ? 'opacity-60' : ''}>
                        <td className="px-2.5 py-2 text-[#f4f4f5] max-w-[190px] truncate" title={`${String(c.provider)} / ${String(c.model)}${c.disqualification_reason ? ` (${String(c.disqualification_reason)})` : ''}`}>
                          <span>{String(c.provider)} / {String(c.model)}</span>
                          {c.disqualification_reason ? (
                            <span className="ml-1.5 text-[10px] text-amber-400">({String(c.disqualification_reason)})</span>
                          ) : null}
                        </td>
                        <td className="px-2 py-2 text-right text-[#c4c7d0] whitespace-nowrap">{qualScore.toFixed(2)}</td>
                        <td className="px-2 py-2 text-right text-[#c4c7d0] whitespace-nowrap">{Number(c.cost_score ?? 0).toFixed(2)}</td>
                        <td className="px-2 py-2 text-right text-[#c4c7d0] whitespace-nowrap">{Number(c.latency_score ?? 0).toFixed(2)}</td>
                        <td className={`px-2 py-2 text-right whitespace-nowrap ${healthScore >= 0.99 ? 'text-[#4ade80]' : 'text-red-400'}`}>{healthScore.toFixed(2)}</td>
                        <td className={`px-2.5 py-2 text-right font-semibold whitespace-nowrap ${isSelected ? 'text-[#4ade80]' : 'text-[#f4f4f5]'}`}>
                          {Number(c.total_score ?? 0).toFixed(3)}
                        </td>
                      </tr>
                    );})
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </section>

        {/* Card 3: Execution Economics & Budget Guard */}
        <section className="aeo-panel">
          <PanelHeader
            icon={<Coins className="w-4 h-4" />}
            title="Execution Economics & Budget Guard"
            subtitle="Track project spend, tokens, reservation tickets, and enforce spend ceilings."
          />
          {!activeProject || !economics ? (
            <div className="p-4">
              <EmptyNotice title="No Project Selected" description="Select a project to inspect economics and mutate budget ceilings." />
            </div>
          ) : (
            <div className="p-4 space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="aeo-well p-3 space-y-2">
                  <div>
                    <div className="text-[11px] text-[#8a909e]">Spend (USD)</div>
                    <div className="font-mono-data text-[15px] font-semibold text-[#f4f4f5] mt-0.5">
                      ${spend.toFixed(4)} <span className="text-[11.5px] font-normal text-[#8a909e]">/ ${maxSpend.toFixed(2)} ({spendPct.toFixed(1)}%)</span>
                    </div>
                    <div className="h-1.5 bg-[#151821] rounded-full mt-1.5 overflow-hidden">
                      <div className="h-full bg-[#e4e4e7]" style={{ width: `${spendPct}%` }} />
                    </div>
                  </div>
                  <div className="pt-1">
                    <div className="text-[11px] text-[#8a909e]">Tokens (Total)</div>
                    <div className="font-mono-data text-[14px] font-semibold text-[#f4f4f5] mt-0.5">
                      {tokens.toLocaleString()} <span className="text-[11.5px] font-normal text-[#8a909e]">/ {maxTokens.toLocaleString()} ({tokensPct.toFixed(1)}%)</span>
                    </div>
                    <div className="h-1.5 bg-[#151821] rounded-full mt-1.5 overflow-hidden">
                      <div className="h-full bg-[#c4c7d0]" style={{ width: `${tokensPct}%` }} />
                    </div>
                  </div>
                </div>

                <div className="aeo-well divide-y divide-[#161922] text-[12px]">
                  <div className="px-3 py-2 text-[11px] font-semibold text-[#c4c7d0]">Reservation States</div>
                  {[
                    { k: 'Committed', v: economics.reservations_by_status?.COMMITTED ?? 0 },
                    { k: 'Released', v: economics.reservations_by_status?.RELEASED ?? 0 },
                    { k: 'Pending', v: economics.reservations_by_status?.PENDING ?? 0 },
                    { k: 'Reconciliation Required', v: economics.reservations_by_status?.RECONCILIATION_REQUIRED ?? 0 },
                  ].map((r) => (
                    <div key={r.k} className="px-3 py-2 flex items-center justify-between">
                      <span className="text-[#8a909e]">{r.k}</span>
                      <span className="font-mono-data text-[#f4f4f5] font-semibold">{r.v}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="aeo-well p-3 space-y-2.5">
                <div className="text-[12px] font-semibold text-[#f4f4f5]">Mutate Budget Limit</div>
                <div className="flex flex-wrap gap-2 items-end">
                  <div className="w-32">
                    <label className="block text-[10.5px] text-[#8a909e] mb-1">New Max USD *</label>
                    <input
                      type="number"
                      step="1"
                      min="1"
                      value={budgetLimit}
                      onChange={(e) => setBudgetLimit(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded bg-[#050507] border border-[#1d2028] font-mono-data text-[12px] text-[#f4f4f5]"
                    />
                  </div>
                  <div className="flex-1 min-w-[180px]">
                    <label className="block text-[10.5px] text-[#8a909e] mb-1">Operator Reason *</label>
                    <input
                      value={budgetReason}
                      onChange={(e) => setBudgetReason(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded bg-[#050507] border border-[#1d2028] text-[12px] text-[#f4f4f5]"
                    />
                  </div>
                  <button
                    type="button"
                    disabled={budgetBusy || !budgetReason.trim()}
                    onClick={handleMutateBudget}
                    className="aeo-btn-primary px-3.5 py-1.5 text-[12px]"
                  >
                    {budgetBusy ? 'Updating...' : 'Update Limit'}
                  </button>
                </div>
              </div>
            </div>
          )}
        </section>

        {/* Card 4: Routing Policy Governance & Benchmarks */}
        <section className="aeo-panel">
          <PanelHeader
            icon={<Shield className="w-4 h-4" />}
            title="Routing Policy Governance & Telemetry"
            subtitle="Active routing policy checksum, invariants, and historical execution stats."
          />
          <div className="p-4 space-y-3">
            <div className="aeo-well px-3 py-2.5 flex items-center justify-between gap-2 text-[12px]">
              <div>
                <div className="font-mono-data text-[#f4f4f5]">
                  Active Policy: {String(activePolicy.active_version || 'v1.0.0')}
                </div>
                <div className="text-[11px] text-[#8a909e]">
                  Non-Downgrade Invariant enforced on CRITICAL / HIGH_RISK tasks
                </div>
              </div>
              <StatusPill label="VERIFIED" tone="success" />
            </div>

            <div className="aeo-well overflow-x-auto">
              <table className="w-full text-left text-[11.5px]">
                <thead className="border-b border-[#1d2028] font-mono-data text-[10px] uppercase text-[#8a909e]">
                  <tr>
                    <th className="px-3 py-2">Provider Telemetry</th>
                    <th className="px-3 py-2 text-right">Success Rate</th>
                    <th className="px-3 py-2 text-right">Runs</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#161922] font-mono-data">
                  {providerStats.length === 0 ? (
                    <tr>
                      <td colSpan={3} className="px-3 py-4 text-center text-[#8a909e]">
                        <Activity className="w-3.5 h-3.5 inline mr-1.5" />
                        No routed model invocations recorded for this graph version yet.
                      </td>
                    </tr>
                  ) : (
                    providerStats.map((ps, i) => (
                      <tr key={i}>
                        <td className="px-3 py-2 text-[#f4f4f5]">{String(ps.provider)} / {String(ps.model)}</td>
                        <td className="px-3 py-2 text-right text-[#4ade80]">{(Number(ps.success_rate ?? 1) * 100).toFixed(1)}%</td>
                        <td className="px-3 py-2 text-right text-[#c4c7d0]">{String(ps.invocations_count ?? 0)}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            <div className="aeo-well p-3 flex flex-wrap gap-2 items-center">
              <input
                value={rollbackVer}
                onChange={(e) => setRollbackVer(e.target.value)}
                placeholder="v1.0.0"
                className="w-24 px-2.5 py-1.5 rounded bg-[#050507] border border-[#1d2028] font-mono-data text-[11.5px] text-[#f4f4f5]"
              />
              <input
                value={rollbackReason}
                onChange={(e) => setRollbackReason(e.target.value)}
                placeholder="Rollback rationale..."
                className="flex-1 min-w-[160px] px-2.5 py-1.5 rounded bg-[#050507] border border-[#1d2028] text-[11.5px] text-[#f4f4f5]"
              />
              <button
                type="button"
                onClick={() => onRollbackPolicy(rollbackVer.trim(), rollbackReason.trim())}
                className="aeo-btn-secondary px-3 py-1.5 text-[11.5px]"
              >
                Rollback Policy
              </button>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
