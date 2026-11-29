import { apiGet, apiPost } from '../../shared/api/client';
import type { CompareRequest, EvaluateRequest, KpiCatalog, KpiEvaluation, ScenarioComparison } from './evaluationTypes';
export type * from './evaluationTypes';

const BASE_PATH = '/evaluasi';
export const MAX_COMPARED_SCENARIOS = 5;

export function getKpiDefinitions(signal?: AbortSignal) {
  return apiGet<KpiCatalog>(`${BASE_PATH}/kpi-definitions`, signal);
}
export function evaluateRun(runId: number, input: EvaluateRequest = {}) {
  return apiPost<KpiEvaluation>(`${BASE_PATH}/runs/${runId}/kpis`, input);
}
export function getKpiEvaluation(runId: number, signal?: AbortSignal) {
  return apiGet<KpiEvaluation>(`${BASE_PATH}/runs/${runId}/kpis`, signal);
}
export async function compareScenarios(input: CompareRequest): Promise<ScenarioComparison> {
  const ids = input.run_ids ?? input.scenario_ids;
  if (!ids || ids.length < 1 || ids.length > MAX_COMPARED_SCENARIOS) {
    throw new Error(`Pilih 1–${MAX_COMPARED_SCENARIOS} skenario.`);
  }
  if (new Set(ids).size !== ids.length || ids.some(id => !Number.isSafeInteger(id) || id < 1)) {
    throw new Error('ID simulasi atau skenario tidak valid atau berulang.');
  }
  return apiPost<ScenarioComparison>(`${BASE_PATH}/compare`, input);
}
