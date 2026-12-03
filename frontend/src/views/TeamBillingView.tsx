import { Plus } from 'lucide-react';
import { BillingAuditLogPanel } from '../features/billing/BillingAuditLogPanel';
import { BillingMembersAndTokens } from '../features/billing/BillingMembersAndTokens';
import { BillingOrgControls } from '../features/billing/BillingOrgControls';
import { useBillingData } from '../features/billing/useBillingData';
import type { AuthStatusResponse } from '../types';

interface TeamBillingViewProps {
  authStatus: AuthStatusResponse | null;
  onRefreshGlobal: () => Promise<void>;
  onStartGithubLogin: () => Promise<void>;
}

export function TeamBillingView({
  authStatus,
  onRefreshGlobal,
  onStartGithubLogin,
}: TeamBillingViewProps) {
  const b = useBillingData({ authStatus, onRefreshGlobal });

  return (
    <div className="space-y-4">
      <BillingOrgControls
        authStatus={authStatus}
        teamEnabled={b.teamEnabled}
        loading={b.loading}
        actionBusy={b.actionBusy}
        orgs={b.orgs}
        selectedOrg={b.selectedOrg}
        selectedOrgId={b.selectedOrgId}
        members={b.members}
        tokens={b.tokens}
        auditLogs={b.auditLogs}
        showCreateOrg={b.showCreateOrg}
        newOrgName={b.newOrgName}
        newOrgSlug={b.newOrgSlug}
        newOrgCap={b.newOrgCap}
        onSelectOrg={b.setSelectedOrgId}
        onToggleCreateOrg={() => b.setShowCreateOrg((v) => !v)}
        onNewOrgNameChange={b.setNewOrgName}
        onNewOrgSlugChange={b.setNewOrgSlug}
        onNewOrgCapChange={b.setNewOrgCap}
        onCreateOrg={b.handleCreateOrg}
        onRefresh={b.loadAll}
        onStartGithubLogin={onStartGithubLogin}
      />

      {b.errorMsg && (
        <div className="aeo-panel border-[#ef4444]/40 bg-[#ef4444]/10 px-3 py-2 text-[12px] text-[#fca5a5]">
          {b.errorMsg}
        </div>
      )}
      {b.noticeMsg && (
        <div className="aeo-panel border-[#22c55e]/35 bg-[#22c55e]/10 px-3 py-2 text-[12px] text-[#86efac]">
          {b.noticeMsg}
        </div>
      )}

      {b.orgs.length === 0 ? (
        <div className="aeo-panel p-6 text-center space-y-2">
          <div className="text-[14px] font-semibold text-[#f4f4f5]">No Organizations Provisioned Yet</div>
          <p className="text-[12px] text-[#8a909e] max-w-lg mx-auto">
            Create an organization tenant to manage RBAC member bindings (Admin, Reviewer, Operator, Viewer), monthly AI spend caps, scoped API bearer tokens, and SIEM audit exports.
          </p>
          <button
            type="button"
            onClick={() => b.setShowCreateOrg(true)}
            className="aeo-btn-primary inline-flex items-center gap-1.5 px-3.5 py-1.5 text-[12px] mt-1"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Provision First Organization</span>
          </button>
        </div>
      ) : (
        <>
          <BillingMembersAndTokens
            actionBusy={b.actionBusy}
            budgetCapInput={b.budgetCapInput}
            onBudgetCapChange={b.setBudgetCapInput}
            onUpdateBudget={b.handleUpdateBudget}
            memberLogin={b.memberLogin}
            memberRole={b.memberRole}
            members={b.members}
            onMemberLoginChange={b.setMemberLogin}
            onMemberRoleChange={b.setMemberRole}
            onBindMember={b.handleBindMember}
            onChangeMemberRole={b.handleChangeMemberRole}
            tokenLabel={b.tokenLabel}
            mintedToken={b.mintedToken}
            copiedToken={b.copiedToken}
            tokens={b.tokens}
            onTokenLabelChange={b.setTokenLabel}
            onMintToken={b.handleMintToken}
            onDismissMintedToken={() => b.setMintedToken(null)}
            onCopyMintedToken={() => {
              if (b.mintedToken) {
                void navigator.clipboard?.writeText(b.mintedToken);
                b.setCopiedToken(true);
              }
            }}
            onRevokeToken={b.handleRevokeToken}
          />

          <BillingAuditLogPanel
            selectedOrg={b.selectedOrg}
            filteredLogs={b.filteredLogs}
            auditFilter={b.auditFilter}
            auditViewMode={b.auditViewMode}
            syncResult={b.syncResult}
            actionBusy={b.actionBusy}
            onAuditFilterChange={b.setAuditFilter}
            onAuditViewModeChange={b.setAuditViewMode}
            onSyncBilling={b.handleSyncBilling}
          />
        </>
      )}
    </div>
  );
}
