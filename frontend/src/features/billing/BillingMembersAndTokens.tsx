import { Check, Copy, CreditCard, KeyRound, Trash2, Users } from 'lucide-react';
import type { ApiTokenRecord, OrgMemberItem, OrgRole } from '../../types';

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

export function BillingMembersAndTokens({
  actionBusy,
  budgetCapInput,
  onBudgetCapChange,
  onUpdateBudget,
  memberLogin,
  memberRole,
  members,
  onMemberLoginChange,
  onMemberRoleChange,
  onBindMember,
  onChangeMemberRole,
  tokenLabel,
  mintedToken,
  copiedToken,
  tokens,
  onTokenLabelChange,
  onMintToken,
  onDismissMintedToken,
  onCopyMintedToken,
  onRevokeToken,
}: {
  actionBusy: string | null;
  budgetCapInput: string;
  onBudgetCapChange: (v: string) => void;
  onUpdateBudget: (e: React.FormEvent) => Promise<void>;
  memberLogin: string;
  memberRole: OrgRole;
  members: OrgMemberItem[];
  onMemberLoginChange: (v: string) => void;
  onMemberRoleChange: (r: OrgRole) => void;
  onBindMember: (e: React.FormEvent) => Promise<void>;
  onChangeMemberRole: (m: OrgMemberItem, r: OrgRole) => Promise<void>;
  tokenLabel: string;
  mintedToken: string | null;
  copiedToken: boolean;
  tokens: ApiTokenRecord[];
  onTokenLabelChange: (v: string) => void;
  onMintToken: (e: React.FormEvent) => Promise<void>;
  onDismissMintedToken: () => void;
  onCopyMintedToken: () => void;
  onRevokeToken: (id: string) => Promise<void>;
}) {
  return (
    <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
      <div className="xl:col-span-7 aeo-panel p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Users className="w-4 h-4 text-[#9aa0ae]" />
            <h2 className="text-[14px] font-semibold text-[#f4f4f5]">
              Organization Budget &amp; RBAC Role Bindings
            </h2>
          </div>
          <span className="text-[11px] text-[#8a909e]">
            Separation of Duties: Plan authors cannot self-approve
          </span>
        </div>

        <form
          onSubmit={(e) => void onUpdateBudget(e)}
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
              onChange={(e) => onBudgetCapChange(e.target.value)}
              className="w-28 bg-[#050507] border border-[#242834] rounded-[4px] px-2 py-1 text-[12px] font-mono-data text-[#f4f4f5]"
            />
          </div>
          <button type="submit" disabled={actionBusy === 'budget'} className="aeo-btn-secondary px-2.5 py-1 text-[11.5px]">
            {actionBusy === 'budget' ? 'Saving...' : 'Update Budget Cap'}
          </button>
        </form>

        <form onSubmit={(e) => void onBindMember(e)} className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={memberLogin}
            onChange={(e) => onMemberLoginChange(e.target.value)}
            placeholder="GitHub username (e.g. octocat)"
            aria-label="Member GitHub login"
            className="flex-1 min-w-[180px] bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] text-[#f4f4f5]"
          />
          <select
            value={memberRole}
            onChange={(e) => onMemberRoleChange(e.target.value as OrgRole)}
            aria-label="Member role"
            className="bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] font-mono-data text-[#f4f4f5]"
          >
            {ROLE_OPTIONS.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
          <button type="submit" disabled={actionBusy === 'bind-member'} className="aeo-btn-primary px-3 py-1.5 text-[12px]">
            {actionBusy === 'bind-member' ? 'Binding...' : 'Bind Member Role'}
          </button>
        </form>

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
                      <span className={`inline-block px-2 py-0.5 rounded border font-mono-data text-[10.5px] ${roleBadgeClass(m.role)}`}>
                        {m.role}
                      </span>
                    </td>
                    <td className="py-2 px-3 text-right">
                      <select
                        value={m.role}
                        disabled={actionBusy === `role-${m.user_id}`}
                        onChange={(e) => void onChangeMemberRole(m, e.target.value as OrgRole)}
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

      <div className="xl:col-span-5 aeo-panel p-4 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <KeyRound className="w-4 h-4 text-[#9aa0ae]" />
            <h2 className="text-[14px] font-semibold text-[#f4f4f5]">
              Personal &amp; CI API Tokens
            </h2>
          </div>
          <span className="text-[11px] font-mono-data text-[#8a909e]">SHA-256 Hashed</span>
        </div>

        <form onSubmit={(e) => void onMintToken(e)} className="flex items-center gap-2">
          <input
            type="text"
            value={tokenLabel}
            onChange={(e) => onTokenLabelChange(e.target.value)}
            placeholder="Token label (e.g. github-actions-ci)"
            aria-label="API token label"
            className="flex-1 bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1.5 text-[12.5px] text-[#f4f4f5]"
          />
          <button type="submit" disabled={actionBusy === 'mint-token'} className="aeo-btn-primary px-3 py-1.5 text-[12px] whitespace-nowrap">
            {actionBusy === 'mint-token' ? 'Minting...' : 'Mint API Token'}
          </button>
        </form>

        {mintedToken && (
          <div className="aeo-well border-[#22c55e]/45 p-3 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11.5px] font-semibold text-[#86efac]">
                One-Time Token Secret (copy now — shown once):
              </span>
              <button type="button" onClick={onDismissMintedToken} className="text-[11px] text-[#8a909e] hover:text-[#f4f4f5]">
                Dismiss
              </button>
            </div>
            <div className="flex items-center gap-2">
              <code className="flex-1 bg-[#050507] border border-[#1d2028] rounded px-2 py-1 text-[11.5px] font-mono-data text-[#f4f4f5] break-all">
                {mintedToken}
              </code>
              <button type="button" onClick={onCopyMintedToken} className="aeo-btn-secondary px-2 py-1 text-[11px] inline-flex items-center gap-1">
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
                            onClick={() => void onRevokeToken(tok.id)}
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
  );
}
