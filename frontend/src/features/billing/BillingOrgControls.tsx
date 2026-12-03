import { Building2, KeyRound, Lock, Plus, RefreshCw, ShieldCheck } from 'lucide-react';
import type { ApiTokenRecord, AuditLogItem, AuthStatusResponse, OrgMemberItem, OrgSummary } from '../../types';

export function BillingOrgControls({
  authStatus,
  teamEnabled,
  loading,
  actionBusy,
  orgs,
  selectedOrg,
  selectedOrgId,
  members,
  tokens,
  auditLogs,
  showCreateOrg,
  newOrgName,
  newOrgSlug,
  newOrgCap,
  onSelectOrg,
  onToggleCreateOrg,
  onNewOrgNameChange,
  onNewOrgSlugChange,
  onNewOrgCapChange,
  onCreateOrg,
  onRefresh,
  onStartGithubLogin,
}: {
  authStatus: AuthStatusResponse | null;
  teamEnabled: boolean;
  loading: boolean;
  actionBusy: string | null;
  orgs: OrgSummary[];
  selectedOrg: OrgSummary | null;
  selectedOrgId: string;
  members: OrgMemberItem[];
  tokens: ApiTokenRecord[];
  auditLogs: AuditLogItem[];
  showCreateOrg: boolean;
  newOrgName: string;
  newOrgSlug: string;
  newOrgCap: string;
  onSelectOrg: (id: string) => void;
  onToggleCreateOrg: () => void;
  onNewOrgNameChange: (v: string) => void;
  onNewOrgSlugChange: (v: string) => void;
  onNewOrgCapChange: (v: string) => void;
  onCreateOrg: (e: React.FormEvent) => Promise<void>;
  onRefresh: () => Promise<void>;
  onStartGithubLogin: () => Promise<void>;
}) {
  const monthlySpend = Number(selectedOrg?.monthly_spend_usd ?? 0);
  const monthlyLimit = Number(selectedOrg?.monthly_spend_limit_usd ?? 0);
  const utilizationPct = monthlyLimit > 0 ? Math.min(100, Math.round((monthlySpend / monthlyLimit) * 100)) : 0;
  const overBudget = monthlyLimit > 0 && monthlySpend > monthlyLimit;
  const activeTokensCount = tokens.filter((t) => !t.revoked_at).length;

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight text-[#f4f4f5]">
            Team Governance, RBAC & Billing
          </h1>
          <p className="text-[12.5px] text-[#8a909e] mt-0.5">
            Multi-tenant organizations, separation-of-duties role bindings, API bearer tokens, SIEM JSONL audit trail, and Stripe metered billing sync.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`px-2.5 py-1 rounded-[5px] border font-mono-data text-[10.5px] inline-flex items-center gap-1.5 ${
              teamEnabled
                ? 'border-[#22c55e]/40 bg-[#22c55e]/10 text-[#86efac]'
                : 'border-[#272b38] bg-[#0a0b0e] text-[#9aa0ae]'
            }`}
          >
            {teamEnabled ? <ShieldCheck className="w-3.5 h-3.5" /> : <Lock className="w-3.5 h-3.5" />}
            <span>{teamEnabled ? 'TEAM AUTH ACTIVE' : 'SOLO MODE (Local Admin)'}</span>
          </span>

          {teamEnabled && !authStatus?.authenticated && (
            <button
              type="button"
              onClick={() => void onStartGithubLogin()}
              className="aeo-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-[12px]"
            >
              <KeyRound className="w-3.5 h-3.5" />
              <span>Sign in with GitHub</span>
            </button>
          )}

          <button
            type="button"
            onClick={onToggleCreateOrg}
            className="aeo-btn-secondary inline-flex items-center gap-1.5 px-3 py-1.5 text-[12px]"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>New Organization</span>
          </button>

          <button
            type="button"
            onClick={() => void onRefresh()}
            disabled={loading}
            className="aeo-btn-secondary inline-flex items-center gap-1.5 px-3 py-1.5 text-[12px]"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {showCreateOrg && (
        <form onSubmit={(e) => void onCreateOrg(e)} className="aeo-panel p-4 space-y-3">
          <div className="text-[13px] font-semibold text-[#f4f4f5] flex items-center gap-2">
            <Building2 className="w-4 h-4 text-[#9aa0ae]" />
            <span>Create Organization Tenant</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5">
            <input
              type="text"
              value={newOrgName}
              onChange={(e) => onNewOrgNameChange(e.target.value)}
              placeholder="Organization name (e.g. Acme Engineering)"
              aria-label="Organization name"
              className="sm:col-span-2 bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] text-[#f4f4f5]"
            />
            <input
              type="text"
              value={newOrgSlug}
              onChange={(e) => onNewOrgSlugChange(e.target.value)}
              placeholder="Slug (e.g. acme-eng)"
              aria-label="Organization slug"
              className="bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] font-mono-data text-[#f4f4f5]"
            />
            <input
              type="number"
              min="0"
              step="0.01"
              value={newOrgCap}
              onChange={(e) => onNewOrgCapChange(e.target.value)}
              placeholder="Monthly cap USD"
              aria-label="Monthly cap USD"
              className="bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] font-mono-data text-[#f4f4f5]"
            />
          </div>
          <div className="flex items-center justify-end gap-2">
            <button type="button" onClick={onToggleCreateOrg} className="aeo-btn-secondary px-3 py-1.5 text-[12px]">
              Cancel
            </button>
            <button type="submit" disabled={actionBusy === 'create-org'} className="aeo-btn-primary px-3 py-1.5 text-[12px]">
              {actionBusy === 'create-org' ? 'Creating...' : 'Create Organization'}
            </button>
          </div>
        </form>
      )}

      {orgs.length > 0 && (
        <>
          <div className="aeo-panel p-3.5 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <Building2 className="w-4 h-4 text-[#9aa0ae]" />
              <label htmlFor="org-select" className="text-[12px] font-medium text-[#9aa0ae]">
                Active Tenant:
              </label>
              <select
                id="org-select"
                value={selectedOrgId}
                onChange={(e) => onSelectOrg(e.target.value)}
                className="bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1 text-[12.5px] font-medium text-[#f4f4f5]"
              >
                {orgs.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.name} ({o.slug})
                  </option>
                ))}
              </select>
            </div>
            {selectedOrg && (
              <div className="flex items-center gap-3 text-[11.5px] font-mono-data text-[#8a909e]">
                <span>ID: {selectedOrg.id}</span>
                <span>Projects: {selectedOrg.projects_count ?? 0}</span>
              </div>
            )}
          </div>

          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="aeo-panel p-3.5 space-y-1.5">
              <div className="text-[11px] uppercase tracking-wider text-[#8a909e]">Monthly Spend vs Cap</div>
              <div className={`text-[18px] font-semibold font-mono-data ${overBudget ? 'text-[#fca5a5]' : 'text-[#f4f4f5]'}`}>
                ${monthlySpend.toFixed(2)}{' '}
                <span className="text-[12px] text-[#8a909e]">
                  / {monthlyLimit > 0 ? `$${monthlyLimit.toFixed(2)}` : 'Uncapped'}
                </span>
              </div>
              <div className="h-1.5 rounded-full bg-[#13151d] overflow-hidden">
                <div
                  className={`h-full transition-all ${overBudget ? 'bg-[#ef4444]' : 'bg-[#22c55e]'}`}
                  style={{ width: `${monthlyLimit > 0 ? utilizationPct : 0}%` }}
                />
              </div>
            </div>

            <div className="aeo-panel p-3.5 space-y-1">
              <div className="text-[11px] uppercase tracking-wider text-[#8a909e]">Bound Members</div>
              <div className="text-[18px] font-semibold font-mono-data text-[#f4f4f5]">{members.length}</div>
              <div className="text-[11px] text-[#8a909e]">RBAC SoD Enforced</div>
            </div>

            <div className="aeo-panel p-3.5 space-y-1">
              <div className="text-[11px] uppercase tracking-wider text-[#8a909e]">Active API Tokens</div>
              <div className="text-[18px] font-semibold font-mono-data text-[#f4f4f5]">{activeTokensCount}</div>
              <div className="text-[11px] text-[#8a909e]">{tokens.length} total issued</div>
            </div>

            <div className="aeo-panel p-3.5 space-y-1">
              <div className="text-[11px] uppercase tracking-wider text-[#8a909e]">SIEM Audit Events</div>
              <div className="text-[18px] font-semibold font-mono-data text-[#f4f4f5]">{auditLogs.length}</div>
              <div className="text-[11px] text-[#8a909e]">Immutable JSONL Stream</div>
            </div>
          </div>
        </>
      )}
    </>
  );
}
