import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  Building2,
  Check,
  Copy,
  CreditCard,
  Download,
  KeyRound,
  Lock,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Users,
} from 'lucide-react';
import { api } from '../api';
import type {
  ApiTokenRecord,
  AuditLogItem,
  AuthStatusResponse,
  BillingSyncResponse,
  OrgMemberItem,
  OrgRole,
  OrgSummary,
} from '../types';

interface TeamBillingViewProps {
  authStatus: AuthStatusResponse | null;
  onRefreshGlobal: () => Promise<void>;
  onStartGithubLogin: () => Promise<void>;
}

const ROLE_OPTIONS: OrgRole[] = ['ADMIN', 'REVIEWER', 'OPERATOR', 'VIEWER'];

function roleBadgeClass(role: string): string {
  switch (role) {
    case 'ADMIN':
      return 'border-[#f4f4f5]/35 bg-[#1b1e28] text-[#f4f4f5]';
    case 'REVIEWER':
      return 'border-[#3b82f6]/40 bg-[#3b82f6]/10 text-[#93c5fd]';
    case 'OPERATOR':
      return 'border-[#22c55e]/40 bg-[#22c55e]/10 text-[#86efac]';
    default:
      return 'border-[#2e3340] bg-[#111319] text-[#9aa0ae]';
  }
}

export function TeamBillingView({
  authStatus,
  onRefreshGlobal,
  onStartGithubLogin,
}: TeamBillingViewProps) {
  const [orgs, setOrgs] = useState<OrgSummary[]>([]);
  const [selectedOrgId, setSelectedOrgId] = useState<string>('');
  const [members, setMembers] = useState<OrgMemberItem[]>([]);
  const [tokens, setTokens] = useState<ApiTokenRecord[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);

  const [loading, setLoading] = useState(false);
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);

  // Create Organization inline panel
  const [showCreateOrg, setShowCreateOrg] = useState(false);
  const [newOrgName, setNewOrgName] = useState('');
  const [newOrgSlug, setNewOrgSlug] = useState('');
  const [newOrgCap, setNewOrgCap] = useState('250');

  // Budget editing
  const [budgetCapInput, setBudgetCapInput] = useState('0');

  // Bind member form
  const [memberLogin, setMemberLogin] = useState('');
  const [memberRole, setMemberRole] = useState<OrgRole>('OPERATOR');

  // Token mint form & one-time reveal
  const [tokenLabel, setTokenLabel] = useState('');
  const [mintedToken, setMintedToken] = useState<string | null>(null);
  const [copiedToken, setCopiedToken] = useState(false);

  // Billing sync & audit stream view
  const [syncResult, setSyncResult] = useState<BillingSyncResponse | null>(null);
  const [auditViewMode, setAuditViewMode] = useState<'table' | 'jsonl'>('table');
  const [auditFilter, setAuditFilter] = useState('');

  const teamEnabled = Boolean(authStatus?.team_auth_enabled);

  const selectedOrg = useMemo(
    () => orgs.find((o) => o.id === selectedOrgId) || null,
    [orgs, selectedOrgId]
  );

  const loadOrgDetails = useCallback(async (orgId: string) => {
    if (!orgId) {
      setMembers([]);
      setTokens([]);
      setAuditLogs([]);
      return;
    }
    const [mRes, tRes, aRes] = await Promise.all([
      api.listOrgMembers(orgId).catch(() => ({ org_id: orgId, members: [] as OrgMemberItem[] })),
      api.listApiTokens(orgId).catch(() => ({ tokens: [] as ApiTokenRecord[] })),
      api.getOrgAuditLogs(orgId, 100).catch(() => ({ org_id: orgId, logs: [] as AuditLogItem[] })),
    ]);
    setMembers(mRes.members || []);
    setTokens(tRes.tokens || []);
    setAuditLogs(aRes.logs || []);
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await api.listOrgs();
      const loaded = res.orgs || [];
      setOrgs(loaded);
      const nextOrgId =
        selectedOrgId && loaded.some((o) => o.id === selectedOrgId)
          ? selectedOrgId
          : loaded[0]?.id || '';
      if (nextOrgId !== selectedOrgId) {
        setSelectedOrgId(nextOrgId);
      }
      if (nextOrgId) {
        const chosen = loaded.find((o) => o.id === nextOrgId);
        setBudgetCapInput(String(chosen?.monthly_spend_limit_usd ?? 0));
        await loadOrgDetails(nextOrgId);
      } else {
        setMembers([]);
        setTokens([]);
        setAuditLogs([]);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [loadOrgDetails, selectedOrgId]);

  useEffect(() => {
    void loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!selectedOrg) return;
    setBudgetCapInput(String(selectedOrg.monthly_spend_limit_usd ?? 0));
    void loadOrgDetails(selectedOrg.id);
  }, [selectedOrg?.id, loadOrgDetails]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleCreateOrg = async (e: React.FormEvent) => {
    e.preventDefault();
    const name = newOrgName.trim();
    const slug = (newOrgSlug.trim() || name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''));
    const limit = Number(newOrgCap || 0);
    if (!name || !slug) {
      setErrorMsg('Organization name and slug are required.');
      return;
    }
    setActionBusy('create-org');
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const created = await api.createOrg({
        name,
        slug,
        monthly_spend_limit_usd: Number.isFinite(limit) && limit >= 0 ? limit : 0,
      });
      setNewOrgName('');
      setNewOrgSlug('');
      setShowCreateOrg(false);
      setSelectedOrgId(created.organization.id);
      setNoticeMsg(`Organization "${created.organization.name}" created.`);
      await loadAll();
      await onRefreshGlobal();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setActionBusy(null);
    }
  };

  const handleUpdateBudget = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedOrg) return;
    const limit = Number(budgetCapInput);
    if (!Number.isFinite(limit) || limit < 0) {
      setErrorMsg('Monthly cap must be a non-negative number.');
      return;
    }
    setActionBusy('budget');
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      await api.updateOrgBudget(selectedOrg.id, limit);
      setNoticeMsg(`Monthly spend cap updated to $${limit.toFixed(2)}.`);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setActionBusy(null);
    }
  };

  const handleBindMember = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedOrg) return;
    const login = memberLogin.trim();
    if (!login) {
      setErrorMsg('GitHub login is required to bind a member role.');
      return;
    }
    setActionBusy('bind-member');
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      await api.bindOrgMember(selectedOrg.id, { github_login: login, role: memberRole });
      setMemberLogin('');
      setNoticeMsg(`Bound @${login} as ${memberRole} in ${selectedOrg.name}.`);
      await loadOrgDetails(selectedOrg.id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setActionBusy(null);
    }
  };

  const handleChangeMemberRole = async (member: OrgMemberItem, role: OrgRole) => {
    if (!selectedOrg) return;
    setActionBusy(`role-${member.user_id}`);
    setErrorMsg(null);
    try {
      await api.bindOrgMember(selectedOrg.id, { user_id: member.user_id, role });
      setNoticeMsg(`Updated @${member.github_login} role to ${role}.`);
      await loadOrgDetails(selectedOrg.id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setActionBusy(null);
    }
  };

  const handleMintToken = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedOrg) return;
    const label = tokenLabel.trim() || 'ci-token';
    setActionBusy('mint-token');
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const res = await api.createApiToken({ org_id: selectedOrg.id, label });
      setMintedToken(res.token);
      setCopiedToken(false);
      setTokenLabel('');
      await loadOrgDetails(selectedOrg.id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setActionBusy(null);
    }
  };

  const handleRevokeToken = async (tokenId: string) => {
    if (!selectedOrg) return;
    setActionBusy(`revoke-${tokenId}`);
    setErrorMsg(null);
    try {
      await api.revokeApiToken(tokenId);
      setNoticeMsg('API token revoked immediately.');
      await loadOrgDetails(selectedOrg.id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setActionBusy(null);
    }
  };

  const handleSyncBilling = async () => {
    if (!selectedOrg) return;
    setActionBusy('sync-billing');
    setErrorMsg(null);
    try {
      const res = await api.syncOrgBillingUsage(selectedOrg.id);
      setSyncResult(res);
      setNoticeMsg(`Billing usage synced (${res.signature_mode}).`);
      await loadOrgDetails(selectedOrg.id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setActionBusy(null);
    }
  };

  const monthlySpend = Number(selectedOrg?.monthly_spend_usd ?? 0);
  const monthlyLimit = Number(selectedOrg?.monthly_spend_limit_usd ?? 0);
  const utilizationPct = monthlyLimit > 0 ? Math.min(100, Math.round((monthlySpend / monthlyLimit) * 100)) : 0;
  const overBudget = monthlyLimit > 0 && monthlySpend > monthlyLimit;
  const activeTokensCount = tokens.filter((t) => !t.revoked_at).length;

  const filteredLogs = useMemo(() => {
    const q = auditFilter.trim().toLowerCase();
    if (!q) return auditLogs;
    return auditLogs.filter(
      (item) =>
        item.action.toLowerCase().includes(q) ||
        item.actor_user_id.toLowerCase().includes(q) ||
        item.target_id.toLowerCase().includes(q) ||
        JSON.stringify(item.payload || {}).toLowerCase().includes(q)
    );
  }, [auditLogs, auditFilter]);

  return (
    <div className="space-y-4">
      {/* Header */}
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
            onClick={() => setShowCreateOrg((v) => !v)}
            className="aeo-btn-secondary inline-flex items-center gap-1.5 px-3 py-1.5 text-[12px]"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>New Organization</span>
          </button>

          <button
            type="button"
            onClick={() => void loadAll()}
            disabled={loading}
            className="aeo-btn-secondary inline-flex items-center gap-1.5 px-3 py-1.5 text-[12px]"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Inline Feedback Banners */}
      {errorMsg && (
        <div className="aeo-panel border-[#ef4444]/40 bg-[#ef4444]/10 px-3 py-2 text-[12px] text-[#fca5a5]">
          {errorMsg}
        </div>
      )}
      {noticeMsg && (
        <div className="aeo-panel border-[#22c55e]/35 bg-[#22c55e]/10 px-3 py-2 text-[12px] text-[#86efac]">
          {noticeMsg}
        </div>
      )}

      {/* Create Organization Form */}
      {showCreateOrg && (
        <form onSubmit={(e) => void handleCreateOrg(e)} className="aeo-panel p-4 space-y-3">
          <div className="text-[13px] font-semibold text-[#f4f4f5] flex items-center gap-2">
            <Building2 className="w-4 h-4 text-[#9aa0ae]" />
            <span>Create Organization Tenant</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5">
            <input
              type="text"
              value={newOrgName}
              onChange={(e) => setNewOrgName(e.target.value)}
              placeholder="Organization name (e.g. Acme Engineering)"
              aria-label="Organization name"
              className="sm:col-span-2 bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] text-[#f4f4f5]"
            />
            <input
              type="text"
              value={newOrgSlug}
              onChange={(e) => setNewOrgSlug(e.target.value)}
              placeholder="Slug (e.g. acme-eng)"
              aria-label="Organization slug"
              className="bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] font-mono-data text-[#f4f4f5]"
            />
            <input
              type="number"
              min="0"
              step="0.01"
              value={newOrgCap}
              onChange={(e) => setNewOrgCap(e.target.value)}
              placeholder="Monthly cap USD"
              aria-label="Monthly cap USD"
              className="bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] font-mono-data text-[#f4f4f5]"
            />
          </div>
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowCreateOrg(false)}
              className="aeo-btn-secondary px-3 py-1.5 text-[12px]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={actionBusy === 'create-org'}
              className="aeo-btn-primary px-3 py-1.5 text-[12px]"
            >
              {actionBusy === 'create-org' ? 'Creating...' : 'Create Organization'}
            </button>
          </div>
        </form>
      )}

      {/* Organization Selector & Empty State */}
      {orgs.length === 0 ? (
        <div className="aeo-panel p-6 text-center space-y-2">
          <div className="text-[14px] font-semibold text-[#f4f4f5]">No Organizations Provisioned Yet</div>
          <p className="text-[12px] text-[#8a909e] max-w-lg mx-auto">
            Create an organization tenant to manage RBAC member bindings (Admin, Reviewer, Operator, Viewer), monthly AI spend caps, scoped API bearer tokens, and SIEM audit exports.
          </p>
          <button
            type="button"
            onClick={() => setShowCreateOrg(true)}
            className="aeo-btn-primary inline-flex items-center gap-1.5 px-3.5 py-1.5 text-[12px] mt-1"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Provision First Organization</span>
          </button>
        </div>
      ) : (
        <>
          {/* Org Switcher & 4 KPI Cards */}
          <div className="aeo-panel p-3.5 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <Building2 className="w-4 h-4 text-[#9aa0ae]" />
              <label htmlFor="org-select" className="text-[12px] font-medium text-[#9aa0ae]">
                Active Tenant:
              </label>
              <select
                id="org-select"
                value={selectedOrgId}
                onChange={(e) => setSelectedOrgId(e.target.value)}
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
              <div className="text-[11px] uppercase tracking-wider text-[#8a909e]">
                Monthly Spend vs Cap
              </div>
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
              <div className="text-[11px] uppercase tracking-wider text-[#8a909e]">
                Bound Members
              </div>
              <div className="text-[18px] font-semibold font-mono-data text-[#f4f4f5]">
                {members.length}
              </div>
              <div className="text-[11px] text-[#8a909e]">RBAC SoD Enforced</div>
            </div>

            <div className="aeo-panel p-3.5 space-y-1">
              <div className="text-[11px] uppercase tracking-wider text-[#8a909e]">
                Active API Tokens
              </div>
              <div className="text-[18px] font-semibold font-mono-data text-[#f4f4f5]">
                {activeTokensCount}
              </div>
              <div className="text-[11px] text-[#8a909e]">{tokens.length} total issued</div>
            </div>

            <div className="aeo-panel p-3.5 space-y-1">
              <div className="text-[11px] uppercase tracking-wider text-[#8a909e]">
                SIEM Audit Events
              </div>
              <div className="text-[18px] font-semibold font-mono-data text-[#f4f4f5]">
                {auditLogs.length}
              </div>
              <div className="text-[11px] text-[#8a909e]">Immutable JSONL Stream</div>
            </div>
          </div>

          {/* Governance 2-Column Grid */}
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
            {/* Left: Organization Budget & RBAC Role Bindings */}
            <div className="xl:col-span-7 aeo-panel p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Users className="w-4 h-4 text-[#9aa0ae]" />
                  <h2 className="text-[14px] font-semibold text-[#f4f4f5]">
                    Organization Budget & RBAC Role Bindings
                  </h2>
                </div>
                <span className="text-[11px] text-[#8a909e]">
                  Separation of Duties: Plan authors cannot self-approve
                </span>
              </div>

              {/* Monthly Cap Form */}
              <form
                onSubmit={(e) => void handleUpdateBudget(e)}
                className="aeo-well p-3 flex flex-wrap items-center justify-between gap-2"
              >
                <div className="flex items-center gap-2">
                  <CreditCard className="w-3.5 h-3.5 text-[#8a909e]" />
                  <label htmlFor="org-budget-cap" className="text-[12px] text-[#c4c7d0]">
                    Monthly Spend Cap (USD):
                  </label>
                  <input
                    id="org-budget-cap"
                    type="number"
                    min="0"
                    step="0.01"
                    value={budgetCapInput}
                    onChange={(e) => setBudgetCapInput(e.target.value)}
                    className="w-28 bg-[#050507] border border-[#242834] rounded-[4px] px-2 py-1 text-[12px] font-mono-data text-[#f4f4f5]"
                  />
                </div>
                <button
                  type="submit"
                  disabled={actionBusy === 'budget'}
                  className="aeo-btn-secondary px-2.5 py-1 text-[11.5px]"
                >
                  {actionBusy === 'budget' ? 'Saving...' : 'Update Budget Cap'}
                </button>
              </form>

              {/* Add / Bind Member Form */}
              <form onSubmit={(e) => void handleBindMember(e)} className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  value={memberLogin}
                  onChange={(e) => setMemberLogin(e.target.value)}
                  placeholder="GitHub username (e.g. octocat)"
                  aria-label="Member GitHub login"
                  className="flex-1 min-w-[180px] bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] text-[#f4f4f5]"
                />
                <select
                  value={memberRole}
                  onChange={(e) => setMemberRole(e.target.value as OrgRole)}
                  aria-label="Member role"
                  className="bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] font-mono-data text-[#f4f4f5]"
                >
                  {ROLE_OPTIONS.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
                <button
                  type="submit"
                  disabled={actionBusy === 'bind-member'}
                  className="aeo-btn-primary px-3 py-1.5 text-[12px]"
                >
                  {actionBusy === 'bind-member' ? 'Binding...' : 'Bind Member Role'}
                </button>
              </form>

              {/* Member Table */}
              <div className="overflow-x-auto border border-[#1d2028] rounded-[5px]">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-[#07080a] border-b border-[#1d2028] text-[11px] uppercase tracking-wider text-[#8a909e]">
                      <th className="py-2 px-3">GitHub Login</th>
                      <th className="py-2 px-3">Display Name</th>
                      <th className="py-2 px-3">Role</th>
                      <th className="py-2 px-3 text-right">Change Role</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#161922] text-[12px]">
                    {members.length === 0 ? (
                      <tr>
                        <td colSpan={4} className="py-4 px-3 text-center text-[#8a909e]">
                          No members bound to this organization yet.
                        </td>
                      </tr>
                    ) : (
                      members.map((m) => (
                        <tr key={m.user_id} className="hover:bg-[#0d0f14]">
                          <td className="py-2 px-3 font-mono-data text-[#f4f4f5]">@{m.github_login}</td>
                          <td className="py-2 px-3 text-[#c4c7d0]">{m.display_name || '—'}</td>
                          <td className="py-2 px-3">
                            <span
                              className={`inline-block px-2 py-0.5 rounded border font-mono-data text-[10.5px] ${roleBadgeClass(
                                m.role
                              )}`}
                            >
                              {m.role}
                            </span>
                          </td>
                          <td className="py-2 px-3 text-right">
                            <select
                              value={m.role}
                              disabled={actionBusy === `role-${m.user_id}`}
                              onChange={(e) => void handleChangeMemberRole(m, e.target.value as OrgRole)}
                              aria-label={`Change role for ${m.github_login}`}
                              className="bg-[#07080a] border border-[#242834] rounded px-2 py-0.5 text-[11px] font-mono-data text-[#e4e4e7]"
                            >
                              {ROLE_OPTIONS.map((r) => (
                                <option key={r} value={r}>
                                  {r}
                                </option>
                              ))}
                            </select>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Right: Personal & CI API Tokens */}
            <div className="xl:col-span-5 aeo-panel p-4 space-y-4">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <KeyRound className="w-4 h-4 text-[#9aa0ae]" />
                  <h2 className="text-[14px] font-semibold text-[#f4f4f5]">
                    Personal & CI API Tokens
                  </h2>
                </div>
                <span className="text-[11px] font-mono-data text-[#8a909e]">SHA-256 Hashed</span>
              </div>

              <form onSubmit={(e) => void handleMintToken(e)} className="flex items-center gap-2">
                <input
                  type="text"
                  value={tokenLabel}
                  onChange={(e) => setTokenLabel(e.target.value)}
                  placeholder="Token label (e.g. github-actions-ci)"
                  aria-label="API token label"
                  className="flex-1 bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] text-[#f4f4f5]"
                />
                <button
                  type="submit"
                  disabled={actionBusy === 'mint-token'}
                  className="aeo-btn-primary px-3 py-1.5 text-[12px] whitespace-nowrap"
                >
                  {actionBusy === 'mint-token' ? 'Minting...' : 'Mint API Token'}
                </button>
              </form>

              {mintedToken && (
                <div className="aeo-well border-[#22c55e]/45 p-3 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11.5px] font-semibold text-[#86efac]">
                      One-Time Token Secret (copy now — shown once):
                    </span>
                    <button
                      type="button"
                      onClick={() => setMintedToken(null)}
                      className="text-[11px] text-[#8a909e] hover:text-[#f4f4f5]"
                    >
                      Dismiss
                    </button>
                  </div>
                  <div className="flex items-center gap-2">
                    <code className="flex-1 bg-[#050507] border border-[#1d2028] rounded px-2 py-1 text-[11.5px] font-mono-data text-[#f4f4f5] break-all">
                      {mintedToken}
                    </code>
                    <button
                      type="button"
                      onClick={() => {
                        void navigator.clipboard?.writeText(mintedToken);
                        setCopiedToken(true);
                      }}
                      className="aeo-btn-secondary px-2 py-1 text-[11px] inline-flex items-center gap-1"
                    >
                      {copiedToken ? <Check className="w-3.5 h-3.5 text-[#22c55e]" /> : <Copy className="w-3.5 h-3.5" />}
                      <span>{copiedToken ? 'Copied' : 'Copy'}</span>
                    </button>
                  </div>
                </div>
              )}

              <div className="overflow-x-auto border border-[#1d2028] rounded-[5px]">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-[#07080a] border-b border-[#1d2028] text-[11px] uppercase tracking-wider text-[#8a909e]">
                      <th className="py-2 px-3">Label</th>
                      <th className="py-2 px-3">Status</th>
                      <th className="py-2 px-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#161922] text-[12px]">
                    {tokens.length === 0 ? (
                      <tr>
                        <td colSpan={3} className="py-4 px-3 text-center text-[#8a909e]">
                          No API bearer tokens minted for this organization.
                        </td>
                      </tr>
                    ) : (
                      tokens.map((tok) => {
                        const revoked = Boolean(tok.revoked_at);
                        return (
                          <tr key={tok.id} className="hover:bg-[#0d0f14]">
                            <td className="py-2 px-3">
                              <div className="font-medium text-[#f4f4f5]">{tok.label || 'cli-token'}</div>
                              <div className="text-[10.5px] font-mono-data text-[#7f8594]">
                                {(tok.scopes || []).join(', ') || 'read, write'}
                              </div>
                            </td>
                            <td className="py-2 px-3">
                              <span
                                className={`inline-block px-2 py-0.5 rounded border font-mono-data text-[10px] ${
                                  revoked
                                    ? 'border-[#ef4444]/35 bg-[#ef4444]/10 text-[#fca5a5]'
                                    : 'border-[#22c55e]/35 bg-[#22c55e]/10 text-[#86efac]'
                                }`}
                              >
                                {revoked ? 'REVOKED' : 'ACTIVE'}
                              </span>
                            </td>
                            <td className="py-2 px-3 text-right">
                              {!revoked && (
                                <button
                                  type="button"
                                  disabled={actionBusy === `revoke-${tok.id}`}
                                  onClick={() => void handleRevokeToken(tok.id)}
                                  className="aeo-btn-danger px-2 py-1 text-[11px] inline-flex items-center gap-1"
                                >
                                  <Trash2 className="w-3 h-3" />
                                  <span>Revoke</span>
                                </button>
                              )}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          {/* Bottom Full-Width Card: SIEM Audit Stream & Billing Sync/Export */}
          <div className="aeo-panel p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Activity className="w-4 h-4 text-[#9aa0ae]" />
                <h2 className="text-[14px] font-semibold text-[#f4f4f5]">
                  SIEM Audit Stream & Stripe Billing Export
                </h2>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  value={auditFilter}
                  onChange={(e) => setAuditFilter(e.target.value)}
                  placeholder="Filter audit actions..."
                  aria-label="Filter SIEM audit stream"
                  className="bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1 text-[12px] text-[#f4f4f5]"
                />
                <div className="inline-flex rounded-[5px] border border-[#242834] overflow-hidden">
                  <button
                    type="button"
                    onClick={() => setAuditViewMode('table')}
                    className={`px-2.5 py-1 text-[11px] ${
                      auditViewMode === 'table' ? 'bg-[#1b1e28] text-[#f4f4f5]' : 'bg-[#07080a] text-[#8a909e]'
                    }`}
                  >
                    Table
                  </button>
                  <button
                    type="button"
                    onClick={() => setAuditViewMode('jsonl')}
                    className={`px-2.5 py-1 text-[11px] font-mono-data ${
                      auditViewMode === 'jsonl' ? 'bg-[#1b1e28] text-[#f4f4f5]' : 'bg-[#07080a] text-[#8a909e]'
                    }`}
                  >
                    JSONL
                  </button>
                </div>

                <button
                  type="button"
                  disabled={actionBusy === 'sync-billing'}
                  onClick={() => void handleSyncBilling()}
                  className="aeo-btn-primary inline-flex items-center gap-1.5 px-2.5 py-1 text-[11.5px]"
                >
                  <CreditCard className="w-3.5 h-3.5" />
                  <span>{actionBusy === 'sync-billing' ? 'Syncing...' : 'Sync Stripe Usage'}</span>
                </button>

                {selectedOrg && (
                  <>
                    <a
                      href={api.getOrgBillingCsvUrl(selectedOrg.id)}
                      download={`${selectedOrg.slug}-billing.csv`}
                      className="aeo-btn-secondary inline-flex items-center gap-1.5 px-2.5 py-1 text-[11.5px]"
                    >
                      <Download className="w-3.5 h-3.5" />
                      <span>Billing CSV</span>
                    </a>
                    <a
                      href={api.getOrgAuditJsonlUrl(selectedOrg.id)}
                      download={`${selectedOrg.slug}-siem-audit.jsonl`}
                      className="aeo-btn-secondary inline-flex items-center gap-1.5 px-2.5 py-1 text-[11.5px]"
                    >
                      <Download className="w-3.5 h-3.5" />
                      <span>SIEM JSONL</span>
                    </a>
                  </>
                )}
              </div>
            </div>

            {syncResult && (
              <div className="aeo-well p-2.5 flex flex-wrap items-center justify-between gap-2 text-[11.5px] font-mono-data text-[#c4c7d0]">
                <span>
                  Synced <strong className="text-[#f4f4f5]">${syncResult.usage.monthly_spend_usd.toFixed(4)}</strong> (
                  {syncResult.usage.utilization_pct}% of cap)
                </span>
                <span className="text-[#8a909e]">
                  Mode: {syncResult.signature_mode} | SHA-256: {syncResult.payload_sha256.slice(0, 16)}...
                </span>
              </div>
            )}

            {auditViewMode === 'jsonl' ? (
              <pre className="aeo-well p-3 max-h-64 overflow-auto text-[11px] font-mono-data text-[#c4c7d0] whitespace-pre-wrap">
                {filteredLogs.length === 0
                  ? '# No SIEM audit events match filter'
                  : filteredLogs.map((l) => JSON.stringify(l)).join('\n')}
              </pre>
            ) : (
              <div className="overflow-x-auto max-h-64 border border-[#1d2028] rounded-[5px]">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-[#07080a] border-b border-[#1d2028] text-[11px] uppercase tracking-wider text-[#8a909e]">
                      <th className="py-2 px-3">Timestamp</th>
                      <th className="py-2 px-3">Action</th>
                      <th className="py-2 px-3">Actor</th>
                      <th className="py-2 px-3">Target</th>
                      <th className="py-2 px-3">Payload</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#161922] text-[11.5px]">
                    {filteredLogs.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="py-4 px-3 text-center text-[#8a909e]">
                          No SIEM audit events recorded for this organization yet.
                        </td>
                      </tr>
                    ) : (
                      filteredLogs.map((log) => (
                        <tr key={log.id} className="hover:bg-[#0d0f14]">
                          <td className="py-1.5 px-3 font-mono-data text-[#8a909e] whitespace-nowrap">
                            {log.created_at}
                          </td>
                          <td className="py-1.5 px-3 font-mono-data text-[#f4f4f5]">{log.action}</td>
                          <td className="py-1.5 px-3 font-mono-data text-[#c4c7d0]">{log.actor_user_id}</td>
                          <td className="py-1.5 px-3 font-mono-data text-[#8a909e]">
                            {log.target_type ? `${log.target_type}:${log.target_id}` : log.target_id || '—'}
                          </td>
                          <td className="py-1.5 px-3 font-mono-data text-[#8a909e] max-w-xs truncate">
                            {JSON.stringify(log.payload || {})}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
