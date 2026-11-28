/**
 * API DSS kondisi saat ini (backend `app/modules/dss/baseline`, docs/DSS_BASELINE.md).
 *
 * GET  /baseline-dss                          review terakhir: masalah dan kandidat per masalah
 * GET  /baseline-dss/candidates/{candidate_id} rincian kandidat
 * POST /baseline-dss                          jalankan ulang untuk snapshot terbaru (202)
 */

import { apiGet, apiPost } from '../../../shared/api/client';

const BASE_PATH = '/baseline-dss';

export type ReviewStatus = 'pending' | 'running' | 'done' | 'failed' | 'cancelled';
export type ProblemKind = 'project_delay' | 'member_overload';
export type CandidateStatus = 'done' | 'failed' | 'excluded';
export type CriterionKey = 'role_match' | 'available_capacity' | 'current_work' | 'kpi_effect';
export type KpiStatus = 'better' | 'same' | 'worse';
export type KpiUnit = 'working_days' | 'probability' | 'index' | 'count' | 'ratio';

export type ReviewSummary = {
  review_id: number;
  snapshot_id: number;
  status: ReviewStatus;
  start_date: string | null;
  end_date: string | null;
  total_problems: number;
  omitted_problems: number;
  total_candidates: number;
  completed_candidates: number;
  no_action_needed: boolean | null;
  replication: { runs: number; seed: number } | null;
  error: string | null;
  created_by: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
};

export type CandidateSummary = {
  candidate_id: number;
  position: number;
  rank: number | null;
  status: CandidateStatus;
  resource_id: string | null;
  from_resource_id: string | null;
  label: string;
  is_current: boolean;
  score: number | null;
  criteria: Partial<Record<CriterionKey, number | null>>;
  resolved: boolean | null;
  extra_days: number | null;
  /** Memperburuk masalahnya dibandingkan Tanpa tindakan (selalu di bawahnya). */
  worsens_problem: boolean;
  /** Masalahnya membaik dibandingkan Tanpa tindakan; hanya kandidat seperti ini yang disarankan. */
  improves_problem: boolean;
  reason: string;
  error: string | null;
  replicated: boolean;
};

export type ProblemFacts = {
  // project_delay
  project_id?: string;
  target?: string;
  completion?: string | null;
  schedule_variance?: number | null;
  unscheduled_tasks?: number;
  late_tasks?: number;
  extra_days?: number | null;
  new_target?: string | null;
  /** workload: ada task yang menunggu anggota sibuk; dependency_chain: rangkaian task terlalu panjang. */
  cause?: 'workload' | 'dependency_chain' | 'unscheduled';
  cause_label?: string;
  chain?: string[];
  bottlenecks?: string[];
  // member_overload
  resource_id?: string;
  overloaded_weeks?: string[];
  overloaded_week_count?: number;
  peak_rli?: number;
  threshold?: number;
  longest_run?: number;
  sustained?: boolean;
};

export type Problem = {
  problem_id: number;
  position: number;
  kind: ProblemKind;
  subject_id: string;
  label: string;
  severity: number;
  summary: string;
  facts: ProblemFacts;
  task_ids: string[];
  start_date: string;
  end_date: string;
  extra_days: number | null;
  no_lever: string | null;
  truncated: boolean;
  omitted_candidates: number;
  no_suitable_candidate: boolean | null;
  recommended_candidate_id: number | null;
  candidates: CandidateSummary[];
};

export type Review = ReviewSummary & {
  data_source: 'synthetic' | 'puti';
  current_snapshot_id: number;
  is_stale: boolean;
  weights: Record<CriterionKey, number>;
  problems: Problem[];
};

export type KpiItem = {
  key: string;
  label: string;
  unit: KpiUnit;
  direction: 'lower' | 'higher' | 'target';
  basis: 'deterministic' | 'median';
  baseline: number | null;
  scenario: number | null;
  delta: number | null;
  status: KpiStatus;
};

export type ReassignAction = {
  type: 'reassign_tasks';
  task_ids: string[];
  to_resource_id: string;
  from_date: string;
};

export type CandidateDetail = CandidateSummary & {
  problem_id: number;
  review_id: number;
  actions: ReassignAction[];
  criteria_facts: Partial<Record<CriterionKey, Record<string, unknown>>>;
  vs_baseline: KpiItem[];
  replication: { runs: number; seed: number } | null;
  duration_ms: number;
};

export function getReview(signal?: AbortSignal): Promise<Review> {
  return apiGet<Review>(BASE_PATH, signal);
}

export function getCandidate(candidateId: number, signal?: AbortSignal): Promise<CandidateDetail> {
  return apiGet<CandidateDetail>(`${BASE_PATH}/candidates/${candidateId}`, signal);
}

export function restartReview(): Promise<ReviewSummary> {
  return apiPost<ReviewSummary>(BASE_PATH, {});
}
