import type { KpiStatus, ReplicationInfo } from '../simulasi/simulationTypes';

export type KpiValue = number | null;
export type KpiDirection = 'lower' | 'higher' | 'target';
export type KpiUnit = 'working_days' | 'probability' | 'index' | 'count' | 'ratio';
export type KpiMissing = 'worse' | 'not_applicable';
export interface EvaluationConfig {
  wp: number; wo: number; wt: number;
  capacity_reference: number | null;
  overload_threshold: number; soi_min_weeks: number;
  hard_factor: number; soft_factor: number | null;
  tolerances: Record<string, number>;
}
export interface KpiDefinition {
  key: string; fr: string; label: string; unit: KpiUnit;
  direction: KpiDirection; target: KpiValue; tolerance: number;
  missing: KpiMissing; definition: string; formula: string;
}
export interface KpiCatalog { kpis: KpiDefinition[]; default_config: EvaluationConfig }
export interface KpiRange {
  median: KpiValue; p10: KpiValue; p90: KpiValue;
  min: KpiValue; max: KpiValue; runs: number; missing: number;
}
export interface KpiPoint { baseline: KpiValue; scenario: KpiValue; delta: KpiValue; status: KpiStatus }
export interface KpiReplicationStats {
  runs: number; baseline: KpiRange | null; scenario: KpiRange | null; delta: KpiRange | null;
}
export interface KpiEvaluationItem extends Omit<KpiDefinition, 'missing'>, KpiPoint {
  basis: 'deterministic' | 'median'; deterministic: KpiPoint; replication: KpiReplicationStats | null;
}
export interface StatusCount { better: number; same: number; worse: number }
export interface ProjectKpi {
  project_id: string; project_name: string; target_launch_date: string | null;
  baseline_sv: KpiValue; scenario_sv: KpiValue; sv_delta: KpiValue;
  baseline_on_time_probability: KpiValue; scenario_on_time_probability: KpiValue;
}
export interface WeekCounts { tasks: number; operational: number; tickets: number; rli: number; overloaded: boolean }
export interface MemberWeekKpi { week_start: string; baseline: WeekCounts | null; scenario: WeekCounts | null }
export interface MemberKpi {
  resource_id: string; resource_name: string; primary_role_id: string;
  baseline_peak_rli: KpiValue; scenario_peak_rli: KpiValue;
  baseline_overloaded_weeks: number; scenario_overloaded_weeks: number;
  baseline_soi: number; scenario_soi: number; weeks: MemberWeekKpi[];
}
export interface WeekBalance { week_start: string; baseline_wbi: KpiValue; scenario_wbi: KpiValue }
export interface TaskCascade { task_id: string; project_id: string; baseline_delay: KpiValue; scenario_delay: KpiValue; baseline_cdi: number; scenario_cdi: number }
export interface EarGroup { group: string; baseline: KpiValue; scenario: KpiValue }
export interface TimeUse { working_days: number; blocked_days: number; reallocated_days: number }
export interface KpiDetails {
  projects: ProjectKpi[]; members: MemberKpi[]; balance: WeekBalance[];
  cascade: TaskCascade[]; ear_by_complexity: EarGroup[]; ear_by_role: EarGroup[];
  baseline_time: TimeUse; scenario_time: TimeUse;
}
export interface KpiEvaluation {
  evaluation_id: number | null; run_id: number | null; scenario_id: number | null;
  situation: string; snapshot_id: number; start_date: string; end_date: string;
  replication: ReplicationInfo | null; config: EvaluationConfig; summary: StatusCount;
  kpis: KpiEvaluationItem[]; details: KpiDetails; duration_ms: number;
  created_at: string | null; created_by: string | null;
}
export interface EvaluateRequest { config?: Partial<EvaluationConfig>; refresh?: boolean }
export type CompareRequest = ({ run_ids: number[]; scenario_ids?: never } | { scenario_ids: number[]; run_ids?: never }) & {
  config?: Partial<EvaluationConfig>; weights?: Record<string, number>;
};
export interface RankedScenario extends StatusCount {
  rank: number; run_id: number; scenario_id: number; scenario_name: string; situation: string;
  status_score: number; magnitude_score: number; improves_on_baseline: boolean; is_best: boolean;
}
export interface ScenarioComparison {
  config: EvaluationConfig; weights: Record<string, number>;
  best_run_id: number; best_scenario_id: number; comparable: boolean;
  warnings: string[]; ranking: RankedScenario[]; evaluations: KpiEvaluation[];
}
