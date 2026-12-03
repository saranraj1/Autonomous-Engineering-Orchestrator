import { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../../api';
import type {
  ApiTokenRecord,
  AuditLogItem,
  AuthStatusResponse,
  BillingSyncResponse,
  OrgMemberItem,
  OrgRole,
  OrgSummary,
} from '../../types';

export function useBillingData({
  authStatus,
  onRefreshGlobal,
}: {
  authStatus: AuthStatusResponse | null;
  onRefreshGlobal: () => Promise<void>;
}) {
  const [orgs, setOrgs] = useState<OrgSummary[]>([]);
  const [selectedOrgId, setSelectedOrgId] = useState<string>('');
  const [members, setMembers] = useState<OrgMemberItem[]>([]);
  const [tokens, setTokens] = useState<ApiTokenRecord[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);

  const [loading, setLoading] = useState(false);
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);

  const [showCreateOrg, setShowCreateOrg] = useState(false);
  const [newOrgName, setNewOrgName] = useState('');
  const [newOrgSlug, setNewOrgSlug] = useState('');
  const [newOrgCap, setNewOrgCap] = useState('250');

  const [budgetCapInput, setBudgetCapInput] = useState('0');
  const [memberLogin, setMemberLogin] = useState('');
  const [memberRole, setMemberRole] = useState<OrgRole>('OPERATOR');

  const [tokenLabel, setTokenLabel] = useState('');
  const [mintedToken, setMintedToken] = useState<string | null>(null);
  const [copiedToken, setCopiedToken] = useState(false);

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
    const slug = newOrgSlug.trim() || name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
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

  return {
    orgs,
    selectedOrg,
    selectedOrgId,
    setSelectedOrgId,
    members,
    tokens,
    auditLogs,
    filteredLogs,
    loading,
    actionBusy,
    errorMsg,
    noticeMsg,
    teamEnabled,
    showCreateOrg,
    setShowCreateOrg,
    newOrgName,
    setNewOrgName,
    newOrgSlug,
    setNewOrgSlug,
    newOrgCap,
    setNewOrgCap,
    budgetCapInput,
    setBudgetCapInput,
    memberLogin,
    setMemberLogin,
    memberRole,
    setMemberRole,
    tokenLabel,
    setTokenLabel,
    mintedToken,
    setMintedToken,
    copiedToken,
    setCopiedToken,
    syncResult,
    auditViewMode,
    setAuditViewMode,
    auditFilter,
    setAuditFilter,
    loadAll,
    handleCreateOrg,
    handleUpdateBudget,
    handleBindMember,
    handleChangeMemberRole,
    handleMintToken,
    handleRevokeToken,
    handleSyncBilling,
  };
}
