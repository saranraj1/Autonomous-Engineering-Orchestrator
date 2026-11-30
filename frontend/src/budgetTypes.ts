export type BudgetStrategy = 'downgrade_then_pivot' | 'pivot_only' | 'strict_halt';

export type BudgetAdmissionVerdict =
  | 'ADMIT_PRIMARY'
  | 'ADMIT_DOWNGRADED'
  | 'DEFER_LOW_BUDGET'
  | 'BLOCKED_HIGH_RISK'
  | 'COMPLETED';

export interface RemainingBudgetSnapshot {
  project_id: string;
  max_spend_usd: number;
  spent_usd: number;
  pending_reserved_usd: number;
  remaining_usd: number;
  max_tokens_total: number;
  tokens_consumed: number;
  remaining_tokens: number;
  utilization_usd_pct: number;
  utilization_tokens_pct: number;
  is_exhausted: boolean;
}

export interface BudgetAdmissionTaskPreview {
  task_id: string;
  title: string;
  priority: string;
  status: string;
  is_required: boolean;
  budget_deferred: boolean;
  verdict: BudgetAdmissionVerdict;
  is_admitted: boolean;
  selected_provider: string | null;
  selected_model: string | null;
  downgraded_from_provider: string | null;
  downgraded_from_model: string | null;
  allow_downgrade: boolean;
  complexity_tier: string;
  risk_level: string;
  estimated_cost_usd: number;
  estimated_total_tokens: number;
  shortfall_usd: number;
  shortfall_tokens: number;
  reason: string;
}

export interface BudgetAdmissionPreviewResponse {
  project_id: string;
  graph_version: number;
  budget_strategy: BudgetStrategy;
  remaining_budget: RemainingBudgetSnapshot;
  tasks: BudgetAdmissionTaskPreview[];
  summary: {
    admit_primary: number;
    admit_downgraded: number;
    defer_low_budget: number;
    blocked_high_risk: number;
    deferred_count: number;
  };
}

export interface MorningDossierDeferredTask {
  task_id: string;
  title: string;
  is_required: boolean;
  shortfall_usd: number;
  shortfall_tokens: number;
  reason: string;
}
