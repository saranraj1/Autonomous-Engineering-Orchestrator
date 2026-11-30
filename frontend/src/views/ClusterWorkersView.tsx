import { useState } from 'react';
import { Activity, KeyRound, Lock, PowerOff, RefreshCw, Server, Shield, ShieldCheck } from 'lucide-react';
import type {
  AuthStatusResponse,
  ClusterLeaseItem,
  ClusterNodeItem,
  IsolationTierStatus,
} from '../types';

interface ClusterWorkersViewProps {
  distributedEnabled: boolean;
  gateInfo: Record<string, unknown> | null;
  nodes: ClusterNodeItem[];
  leases: ClusterLeaseItem[];
  recommendedTier: string;
  isolationMatrix: Record<string, IsolationTierStatus>;
  authStatus: AuthStatusResponse | null;
  busy: string | null;
  onRefreshCluster: () => Promise<void>;
  onDrainNode: (nodeId: string) => Promise<void>;
  onStartGithubLogin: () => Promise<void>;
}

const TIER_ORDER = [
  'enterprise_container_sandbox',
  'docker_container',
  'windows_multi_sid_pool',
  'qemu_whpx_vm',
  'worktree_local',
];

export function ClusterWorkersView({
  distributedEnabled,
  gateInfo,
  nodes,
  leases,
  recommendedTier,
  isolationMatrix,
  authStatus,
  busy,
  onRefreshCluster,
  onDrainNode,
  onStartGithubLogin,
}: ClusterWorkersViewProps) {
  const [drainingId, setDrainingId] = useState<string | null>(null);

  const gateReason =
    String(gateInfo?.reason || '') ||
    'Disabled by default (AEO_DISTRIBUTED_ENABLED != true); running local single-node mode.';

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">
            Cluster, Workers & Tiered Isolation
          </h1>
          <p className="text-[12.5px] text-[#8a909e] mt-0.5">
            Resource-gated mTLS distributed worker nodes, active leases, 5-tier isolation matrix, and team control-plane auth.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void onRefreshCluster()}
          disabled={Boolean(busy)}
          className="aeo-btn-secondary inline-flex items-center gap-1.5 px-3 py-1.5 text-[12px]"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${busy === 'cluster' ? 'animate-spin' : ''}`} />
          <span>Refresh Cluster Probe</span>
        </button>
      </div>

      {/* Resource-Gated Distributed Banner */}
      <div
        className={`aeo-card p-3.5 flex flex-wrap items-center justify-between gap-3 ${
          distributedEnabled ? 'border-[#22c55e]/35' : 'border-[#2d3240]'
        }`}
      >
        <div className="flex items-start gap-2.5">
          <Server className={`w-4 h-4 mt-0.5 ${distributedEnabled ? 'text-[#22c55e]' : 'text-[#9aa0ae]'}`} />
          <div>
            <div className="text-[13px] font-semibold text-[#f4f4f5] flex items-center gap-2">
              <span>
                {distributedEnabled
                  ? 'Distributed Cluster Active (mTLS + PostgreSQL Leases)'
                  : 'Distributed Disabled — Local Mode'}
              </span>
              <span
                className={`aeo-badge font-mono-data text-[10px] ${
                  distributedEnabled
                    ? 'border-[#22c55e]/40 text-[#86efac]'
                    : 'border-[#2c313e] text-[#9aa0ae]'
                }`}
              >
                {distributedEnabled ? 'CLUSTER_ONLINE' : 'LOCAL_DEFAULT'}
              </span>
            </div>
            <p className="text-[11.5px] text-[#8a909e] mt-0.5">{gateReason}</p>
          </div>
        </div>

        <div className="flex items-center gap-4 text-[11px] font-mono-data text-[#c4c7d0]">
          <span>DB: {String(gateInfo?.backend_type || 'sqlite')}</span>
          <span>Free RAM: {String(gateInfo?.free_ram_mb ?? '—')} MiB</span>
          <span>CPUs: {String(gateInfo?.cpu_count ?? '—')}</span>
        </div>
      </div>

      {/* Main Grid: Worker Nodes & Active Leases + Tiered Isolation Matrix */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        {/* Left: Nodes + Leases */}
        <section className="xl:col-span-7 space-y-4">
          <div className="aeo-card overflow-hidden">
            <div className="px-4 py-3 border-b border-[#1b1e26] flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Activity className="w-4 h-4 text-[#c4c7d0]" />
                <h2 className="text-[13.5px] font-semibold text-[#f4f4f5]">
                  Registered mTLS Worker Nodes ({nodes.length})
                </h2>
              </div>
              <span className="font-mono-data text-[10.5px] text-[#7e8594]">
                CLI: aeo worker join --control-plane host:port
              </span>
            </div>

            {nodes.length === 0 ? (
              <div className="p-6 text-center text-[12px] text-[#7e8594]">
                No remote mTLS worker daemons connected. Local tasks execute safely inside host Git worktrees.
              </div>
            ) : (
              <div className="divide-y divide-[#171920]">
                {nodes.map((node) => (
                  <div key={node.node_id} className="px-4 py-3 flex flex-wrap items-center justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span
                          className={`w-2 h-2 rounded-full ${
                            node.status === 'ONLINE'
                              ? 'bg-[#22c55e]'
                              : node.status === 'DRAINING'
                                ? 'bg-[#eab308]'
                                : 'bg-[#6b7280]'
                          }`}
                        />
                        <span className="font-mono-data text-[12px] text-[#f4f4f5] font-medium">
                          {node.node_id}
                        </span>
                        <span className="text-[11px] text-[#8a909e]">
                          ({node.address}:{node.port})
                        </span>
                      </div>
                      <div className="text-[11px] font-mono-data text-[#7e8594] mt-1">
                        {node.capabilities?.cpu_cores ?? '?'}c / {node.capabilities?.ram_mb ?? '?'} MiB •{' '}
                        {node.capabilities?.os_platform ?? 'unknown'} • runtimes:{' '}
                        {(node.capabilities?.runtimes || []).join(', ') || 'python'}
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <span className="aeo-badge font-mono-data text-[10px] border-[#272c38] text-[#c4c7d0]">
                        {node.status}
                      </span>
                      {node.status === 'ONLINE' && (
                        <button
                          type="button"
                          disabled={drainingId === node.node_id}
                          onClick={async () => {
                            setDrainingId(node.node_id);
                            try {
                              await onDrainNode(node.node_id);
                            } finally {
                              setDrainingId(null);
                            }
                          }}
                          className="aeo-btn-secondary inline-flex items-center gap-1 px-2 py-1 text-[11px] text-[#f59e0b]"
                        >
                          <PowerOff className="w-3 h-3" />
                          <span>Drain</span>
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="aeo-card overflow-hidden">
            <div className="px-4 py-3 border-b border-[#1b1e26] flex items-center justify-between">
              <h2 className="text-[13.5px] font-semibold text-[#f4f4f5]">
                Active Distributed Task Leases ({leases.length})
              </h2>
              <span className="font-mono-data text-[10.5px] text-[#7e8594]">Fenced • Heartbeat Renewed</span>
            </div>
            {leases.length === 0 ? (
              <div className="p-5 text-center text-[12px] text-[#7e8594]">
                No active remote leases held.
              </div>
            ) : (
              <div className="divide-y divide-[#171920]">
                {leases.map((lease) => (
                  <div key={lease.lease_id} className="px-4 py-2.5 flex items-center justify-between text-[11.5px] font-mono-data">
                    <div>
                      <span className="text-[#f4f4f5]">{lease.task_id}</span>
                      <span className="text-[#7e8594] ml-2">→ {lease.node_id}</span>
                    </div>
                    <div className="text-[#9aa0ae]">
                      lease #{lease.lease_id.slice(0, 8)} • {lease.duration_seconds}s • exp {lease.expires_at.slice(11, 19)}Z
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Right: Tiered Isolation Matrix & Team SSO Status */}
        <section className="xl:col-span-5 space-y-4">
          <div className="aeo-card p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Shield className="w-4 h-4 text-[#c4c7d0]" />
                <h2 className="text-[13.5px] font-semibold text-[#f4f4f5]">
                  5-Tier Execution Isolation Matrix
                </h2>
              </div>
              <span className="aeo-badge font-mono-data text-[10px] border-[#22c55e]/40 text-[#86efac]">
                auto → {recommendedTier || 'worktree_local'}
              </span>
            </div>

            <div className="space-y-2">
              {TIER_ORDER.map((tierKey) => {
                const item = isolationMatrix[tierKey];
                if (!item) return null;
                return (
                  <div
                    key={tierKey}
                    className="p-2.5 rounded-[5px] bg-[#0a0b0e] border border-[#1a1d26] flex items-start justify-between gap-3"
                  >
                    <div className="min-w-0">
                      <div className="font-mono-data text-[11.5px] text-[#f4f4f5] font-medium">
                        {tierKey}
                      </div>
                      <div className="text-[11px] text-[#7e8594] mt-0.5">{item.security_profile}</div>
                      <div className="text-[10.5px] text-[#666c7a] mt-0.5">{item.detail}</div>
                    </div>
                    <span
                      className={`shrink-0 px-2 py-0.5 rounded font-mono-data text-[10px] border ${
                        item.available
                          ? 'border-[#22c55e]/35 text-[#86efac] bg-[#0c1a12]'
                          : 'border-[#262a35] text-[#8a909e] bg-[#090a0d]'
                      }`}
                    >
                      {item.available ? 'READY' : 'UNPROVISIONED'}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="aeo-card p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                {authStatus?.team_auth_enabled ? (
                  <ShieldCheck className="w-4 h-4 text-[#22c55e]" />
                ) : (
                  <Lock className="w-4 h-4 text-[#9aa0ae]" />
                )}
                <h2 className="text-[13.5px] font-semibold text-[#f4f4f5]">
                  Commercial Team Auth & RBAC
                </h2>
              </div>
              <span className="aeo-badge font-mono-data text-[10px] border-[#262a35] text-[#c4c7d0]">
                {authStatus?.team_auth_enabled ? 'TEAM_RBAC' : 'SOLO_LOCAL'}
              </span>
            </div>

            {!authStatus?.team_auth_enabled ? (
              <p className="text-[11.5px] text-[#8a909e]">
                Running in single-player local loopback mode (<code className="font-mono-data text-[#c4c7d0]">AEO_TEAM_AUTH_ENABLED != true</code>). Enable GitHub OAuth + PostgreSQL RBAC in Settings/.env when deploying for teams.
              </p>
            ) : authStatus.authenticated && authStatus.actor ? (
              <div className="text-[12px] text-[#d4d4d8] space-y-1">
                <div>
                  Signed in as <span className="font-mono-data text-[#f4f4f5]">@{authStatus.actor.github_login}</span> • Role{' '}
                  <span className="aeo-badge font-mono-data text-[10px]">{authStatus.actor.role}</span>
                </div>
                <div className="text-[11px] text-[#7e8594]">
                  Organization: {authStatus.actor.org_id || 'org-default'} • Auth: {authStatus.actor.auth_method}
                </div>
              </div>
            ) : (
              <div className="flex items-center justify-between gap-2 pt-1">
                <span className="text-[11.5px] text-[#f59e0b]">Sign-in required for protected org actions.</span>
                <button
                  type="button"
                  onClick={() => void onStartGithubLogin()}
                  className="aeo-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-[11.5px]"
                >
                  <KeyRound className="w-3.5 h-3.5" />
                  <span>Sign in with GitHub</span>
                </button>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
