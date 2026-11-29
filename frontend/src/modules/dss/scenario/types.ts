
import type { ScenarioSummary } from '../../simulasi/types';
import type { KpiEvaluationItem } from '../../evaluasi/evaluationTypes';

export type SweepStatus =
  | 'pending'
  | 'running'
  | 'done'
  | 'failed'
  | 'cancelled';

export type CandidateStatus =
  | 'done'
  | 'failed'
  | 'excluded';

export type CriterionKey =
  | 'role_match'
  | 'available_capacity'
  | 'current_work'
  | 'kpi_effect';

export type SweepSummary = {
  sweep_id: number;
  run_id: number;
  situation: ScenarioSummary['situation'];
  lever: string;
  lever_label: string;
  status: SweepStatus;
  total_candidates: number;
  completed_candidates: number;
  error: string | null;
  created_by: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
};

export type DssScenario = {
  scenario: ScenarioSummary;
  run_id: number;
  run_created_at: string;
  is_stale: boolean;
  sweep: SweepSummary | null;
};

export type CandidateSummary = {
  candidate_id: number;
  position: number;
  rank: number | null;
  status: CandidateStatus;
  value: string | number | null;
  label: string;
  is_current: boolean;
  score: number | null;
  criteria: Partial<Record<CriterionKey, number | null>>;
  reason: string;
  error: string | null;
  replicated: boolean;
};

export type SweepRead = SweepSummary & {
  scenario: ScenarioSummary;
  snapshot_id: number;
  data_source: 'synthetic' | 'puti';
  is_stale: boolean;
  weights: Record<string, number>;
  truncated: boolean;
  omitted_candidates: number;
  no_lever: string | null;
  no_action_needed: boolean | null;
  no_suitable_candidate: boolean | null;
  current_rank: number | null;
  ranked_candidates: number;
  candidates: CandidateSummary[];
};

// Reuse the KPI type from the Evaluation module.
export type KpiItem = KpiEvaluationItem;

export type CandidateRead = CandidateSummary & {
  sweep_id: number;
  parameters: Record<string, unknown>;
  actions: Record<string, unknown>[];
  criteria_facts: Record<string, Record<string, unknown>>;
  vs_baseline: KpiItem[];
  vs_current: KpiItem[];
  replication: {
    runs: number;
    seed: number;
  } | null;
  duration_ms: number;
};
