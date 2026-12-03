import { Activity, CreditCard, Download } from 'lucide-react';
import { api } from '../../api';
import type { AuditLogItem, BillingSyncResponse, OrgSummary } from '../../types';

export function BillingAuditLogPanel({
  selectedOrg,
  filteredLogs,
  auditFilter,
  auditViewMode,
  syncResult,
  actionBusy,
  onAuditFilterChange,
  onAuditViewModeChange,
  onSyncBilling,
}: {
  selectedOrg: OrgSummary | null;
  filteredLogs: AuditLogItem[];
  auditFilter: string;
  auditViewMode: 'table' | 'jsonl';
  syncResult: BillingSyncResponse | null;
  actionBusy: string | null;
  onAuditFilterChange: (v: string) => void;
  onAuditViewModeChange: (m: 'table' | 'jsonl') => void;
  onSyncBilling: () => Promise<void>;
}) {
  return (
    <div className="aeo-panel p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Activity className="w-4 h-4 text-[#9aa0ae]" />
          <h2 className="text-[14px] font-semibold text-[#f4f4f5]">
            SIEM Audit Stream &amp; Stripe Billing Export
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={auditFilter}
            onChange={(e) => onAuditFilterChange(e.target.value)}
            placeholder="Filter audit actions..."
            aria-label="Filter SIEM audit stream"
            className="bg-[#07080a] border border-[#242834] rounded-[5px] px-2.5 py-1 text-[12px] text-[#f4f4f5]"
          />
          <div className="inline-flex rounded-[5px] border border-[#242834] overflow-hidden">
            <button
              type="button"
              onClick={() => onAuditViewModeChange('table')}
              className={`px-2.5 py-1 text-[11px] ${
                auditViewMode === 'table' ? 'bg-[#1b1e28] text-[#f4f4f5]' : 'bg-[#07080a] text-[#8a909e]'
              }`}
            >
              Table
            </button>
            <button
              type="button"
              onClick={() => onAuditViewModeChange('jsonl')}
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
            onClick={() => void onSyncBilling()}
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
                    <td className="py-1.5 px-3 font-mono-data text-[#8a909e] whitespace-nowrap">{log.created_at}</td>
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
  );
}
