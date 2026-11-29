import { apiGet, apiPost } from '../../../shared/api/client';

import type {
  CandidateRead,
  DssScenario,
  SweepRead,
  SweepSummary,
} from './types';

const BASE_PATH = '/dss/scenarios';

/**
 * List scenarios with saved simulation results
 * and their latest DSS sweep status.
 */
export function listDssScenarios(
  signal?: AbortSignal,
): Promise<DssScenario[]> {
  return apiGet<DssScenario[]>(BASE_PATH, signal);
}

/**
 * Get the latest DSS sweep for a scenario.
 */
export function getSweep(
  scenarioId: number,
  signal?: AbortSignal,
): Promise<SweepRead> {
  return apiGet<SweepRead>(
    `${BASE_PATH}/${scenarioId}/sweep`,
    signal,
  );
}

/**
 * Get detailed criteria, actions, and KPI comparisons
 * for a specific candidate.
 */
export function getCandidate(
  scenarioId: number,
  candidateId: number,
  signal?: AbortSignal,
): Promise<CandidateRead> {
  return apiGet<CandidateRead>(
    `${BASE_PATH}/${scenarioId}/sweep/candidates/${candidateId}`,
    signal,
  );
}

/**
 * Start or restart a DSS sweep using
 * the latest saved simulation.
 */
export function restartSweep(
  scenarioId: number,
): Promise<SweepSummary> {
  return apiPost<SweepSummary>(
    `${BASE_PATH}/${scenarioId}/sweep`,
    {},
  );
}

export type * from './types';