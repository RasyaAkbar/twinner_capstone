import { getBaselineById } from '../simulasi/api';
import type { Baseline } from '../simulasi/types';
import { ApiError } from '../../shared/api/client';
import { getSimulationResult } from '../simulasi/simulationApi';
import type { SimulationResult } from '../simulasi/simulationTypes';
import { getSweep, getCandidate } from '../dss/scenario/api';
import type {
  DssScenario,
  SweepRead,
  CandidateRead,
} from '../dss/scenario/types';

export type ReportData = {
  result: SimulationResult;
  baseline: Baseline | null;
  sweep: SweepRead | null;
  candidate: CandidateRead | null;
  recommendationNote: string;
};

export async function loadReport(
  entry: DssScenario,
  signal: AbortSignal,
): Promise<ReportData> {
  const id = entry.scenario.scenario_id;

  // 1. Load saved simulation result
  const result = await getSimulationResult(id, signal);

  if (
    !result.saved ||
    result.is_stale ||
    result.run_id !== entry.run_id ||
    result.snapshot_id !== entry.scenario.snapshot_id ||
    result.scenario.scenario_id !== id
  ) {
    throw new Error(
      'Hasil simulasi berubah atau tidak lagi valid. Muat ulang daftar skenario.',
    );
  }

  // 2. Load historical baseline snapshot
  const baseline = await getBaselineById(
    result.snapshot_id,
    signal,
  ).catch((error: unknown) => {
    if (
      signal.aborted ||
      (error instanceof ApiError &&
        (error.status === 401 || error.status === 403))
    ) {
      throw error;
    }

    return null;
  });

  // 3. Validate baseline consistency
  const snapshotMatches =
    baseline?.snapshot_id === result.snapshot_id;

  const sourceMatches =
    baseline?.data_source === result.data_source;

  const validBaseline =
    baseline && snapshotMatches && sourceMatches
      ? baseline
      : null;

  const base: ReportData = {
    result,
    baseline: validBaseline,
    sweep: null,
    candidate: null,
    recommendationNote: '',
  };

  // 4. Load DSS recommendation
  try {
    const sweep = await getSweep(id, signal);

    // Ensure recommendation belongs to the same simulation
    if (
      sweep.run_id !== result.run_id ||
      sweep.snapshot_id !== result.snapshot_id ||
      sweep.is_stale ||
      sweep.data_source !== result.data_source ||
      sweep.scenario.scenario_id !== id
    ) {
      return {
        ...base,
        recommendationNote:
          'Rekomendasi tidak sesuai dengan hasil simulasi ini.',
      };
    }

    // Recommendation is not ready
    if (sweep.status !== 'done') {
      return {
        ...base,
        sweep,
        recommendationNote:
          `Rekomendasi belum tersedia (status: ${sweep.status}).`,
      };
    }

    // Find current decision
    const current = sweep.candidates.find(
      c => c.is_current && c.status === 'done',
    );

    const score = current?.score;

    // Find the highest-ranked suitable alternative
    const best =
      score == null ||
      sweep.no_suitable_candidate ||
      sweep.no_lever
        ? undefined
        : sweep.candidates
            .filter(
              c =>
                !c.is_current &&
                c.status === 'done' &&
                c.rank !== null &&
                c.score !== null &&
                c.score > score,
            )
            .sort((a, b) => a.rank! - b.rank!)[0];

    // No suitable alternative
    if (!best) {
      return {
        ...base,
        sweep,
        recommendationNote:
          sweep.no_lever ??
          (sweep.no_action_needed
            ? 'Perubahan tidak wajib dilakukan.'
            : sweep.no_suitable_candidate
              ? 'Tidak ditemukan alternatif yang lebih sesuai.'
              : 'Belum ada alternatif yang dapat direkomendasikan.'),
      };
    }

    // 5. Load recommendation candidate detail
    const candidate = await getCandidate(
      id,
      best.candidate_id,
      signal,
    );

    // Validate candidate consistency
    if (
      candidate.sweep_id !== sweep.sweep_id ||
      candidate.candidate_id !== best.candidate_id ||
      candidate.status !== 'done'
    ) {
      return {
        ...base,
        recommendationNote:
          'Detail rekomendasi berubah. Muat ulang laporan.',
      };
    }

    return {
      ...base,
      sweep,
      candidate,
      recommendationNote: sweep.no_action_needed
        ? 'Alternatif opsional; perubahan tidak wajib dilakukan.'
        : 'Alternatif dengan skor lebih tinggi dari pilihan saat ini.',
    };
  } catch (error) {
    if (signal.aborted) {
      throw error;
    }

    if (
      error instanceof ApiError &&
      (error.status === 401 || error.status === 403)
    ) {
      throw error;
    }

    return {
      ...base,
      recommendationNote:
        error instanceof ApiError && error.status === 404
          ? 'Rekomendasi belum tersedia.'
          : 'Rekomendasi gagal dimuat. Coba muat ulang laporan.',
    };
  }
}