import { ShieldCheck } from 'lucide-react';
import { PanelHeader, StatusPill, toneForStatus } from '../../components/ui';
import type { ConstitutionAudit, ProjectSummary } from '../../types';

export function ConstitutionPanel({
  activeProject,
  constitution,
}: {
  activeProject: ProjectSummary | null;
  constitution: ConstitutionAudit | null;
}) {
  return (
    <section className="aeo-panel max-w-3xl">
      <PanelHeader
        icon={<ShieldCheck className="w-4 h-4" />}
        title="Effective Project Constitution"
        subtitle={activeProject ? `Workspace: ${activeProject.name}` : 'Select a project to inspect rules'}
        right={
          constitution ? (
            <StatusPill
              label={constitution.is_compliant ? 'COMPLIANT' : 'VIOLATIONS'}
              tone={constitution.is_compliant ? 'success' : 'danger'}
            />
          ) : undefined
        }
      />
      <div className="p-4 space-y-2 text-[12px]">
        {!constitution ? (
          <div className="text-[#8a909e]">No project selected or constitution audit unavailable.</div>
        ) : (
          <div className="aeo-well divide-y divide-[#161922] font-mono-data text-[11.5px]">
            <div className="px-3 py-2 flex justify-between">
              <span className="text-[#8a909e]">Version</span>
              <span className="text-[#f4f4f5]">{constitution.constitution_version}</span>
            </div>
            <div className="px-3 py-2 flex justify-between">
              <span className="text-[#8a909e]">Rules / Policies</span>
              <span className="text-[#f4f4f5]">
                {constitution.rules_count} / {constitution.policies_count}
              </span>
            </div>
            <div className="px-3 py-2 flex justify-between">
              <span className="text-[#8a909e]">Checksum</span>
              <span className="text-[#c4c7d0] truncate max-w-[260px]">{constitution.constitution_checksum}</span>
            </div>
            <div className="px-3 py-2 flex justify-between">
              <span className="text-[#8a909e]">Risk Level</span>
              <StatusPill label={constitution.risk_level} tone={toneForStatus(constitution.risk_level)} />
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
