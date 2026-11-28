// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { ApiError } from '../../../shared/api/client';
import type { CandidateSummary, Problem } from './api';
import {
  candidateOutcome,
  describeScheduleVariance,
  formatKpiDelta,
  formatKpiValue,
  formatScore,
  notFoundKind,
  recommendedCandidate,
  splitCandidates,
} from './format';

function candidate(overrides: Partial<CandidateSummary> = {}): CandidateSummary {
  return {
    candidate_id: 1,
    position: 1,
    rank: 1,
    status: 'done',
    resource_id: 'RES-002',
    from_resource_id: 'RES-001',
    label: 'Alihkan TSK-0002 dari A ke B',
    is_current: false,
    score: 0.9,
    criteria: {},
    resolved: false,
    extra_days: null,
    worsens_problem: false,
    improves_problem: true,
    reason: '',
    error: null,
    replicated: false,
    ...overrides,
  };
}

function problem(candidates: CandidateSummary[], recommended: number | null = null): Problem {
  return {
    problem_id: 1, position: 0, kind: 'project_delay', subject_id: 'PRJ-001', label: 'Proyek', severity: 1,
    summary: '', facts: {}, task_ids: [], start_date: '2026-01-05', end_date: '2026-01-12', extra_days: 1,
    no_lever: null, truncated: false, omitted_candidates: 0, no_suitable_candidate: recommended === null,
    recommended_candidate_id: recommended, candidates,
  };
}

describe('candidateOutcome', () => {
  it('labels each outcome', () => {
    expect(candidateOutcome(candidate({ resolved: true }), 'project_delay').label).toBe('Teratasi');
    expect(candidateOutcome(candidate({ extra_days: 3 }), 'project_delay').label).toBe('Masih +3 hari');
    expect(candidateOutcome(candidate(), 'member_overload').label).toBe('Berkurang sebagian');
    expect(candidateOutcome(candidate({ is_current: true }), 'project_delay').label).toBe('Kondisi sekarang');
    expect(candidateOutcome(candidate({ status: 'excluded', rank: null }), 'project_delay').label).toBe('Dikecualikan');
  });

  it('marks a candidate that leaves the problem unchanged as not helping', () => {
    const outcome = candidateOutcome(candidate({ improves_problem: false, extra_days: 1 }), 'project_delay');
    expect(outcome).toEqual({ tone: 'neutral', label: 'Tidak membantu' });
  });

  it('flags a worsening candidate even when it resolved nothing else', () => {
    const outcome = candidateOutcome(candidate({ worsens_problem: true, extra_days: 3 }), 'project_delay');
    expect(outcome).toEqual({ tone: 'danger', label: 'Memperburuk' });
  });
});

describe('candidates of a problem', () => {
  it('splits ranked from excluded and finds the recommendation', () => {
    const best = candidate({ candidate_id: 7, rank: 1 });
    const current = candidate({ candidate_id: 8, rank: 2, is_current: true });
    const excluded = candidate({ candidate_id: 9, rank: null, status: 'excluded' });
    const p = problem([best, current, excluded], 7);

    expect(splitCandidates(p)).toEqual({ ranked: [best, current], others: [excluded] });
    expect(recommendedCandidate(p)).toBe(best);
    expect(recommendedCandidate(problem([current]))).toBeNull();
  });
});

describe('formatting', () => {
  it('formats scores, schedule variance and KPI values', () => {
    expect(formatScore(0.875)).toBe('88%');
    expect(formatScore(null)).toBe('—');
    expect(describeScheduleVariance(4)).toBe('Terlambat 4 hari kerja');
    expect(describeScheduleVariance(-2)).toBe('2 hari kerja lebih awal');
    expect(describeScheduleVariance(0)).toBe('Tepat target');
    expect(describeScheduleVariance(null)).toBe('Tidak dapat diluncurkan');
    expect(formatKpiValue({ unit: 'probability' }, 0.5)).toBe('50%');
    expect(formatKpiValue({ unit: 'working_days' }, 3)).toBe('3 hari');
    expect(formatKpiDelta({ unit: 'working_days' }, -3)).toBe('−3 hari');
    expect(formatKpiDelta({ unit: 'count' }, 2)).toBe('+2');
  });
});

describe('notFoundKind', () => {
  it('tells a missing snapshot from a missing review', () => {
    const snapshot = new ApiError(404, [{ field: null, message: 'Belum ada baseline snapshot; impor snapshot lebih dulu' }]);
    const review = new ApiError(404, [{ field: null, message: 'Belum ada rekomendasi kondisi saat ini' }]);
    expect(notFoundKind(snapshot)).toBe('no_snapshot');
    expect(notFoundKind(review)).toBe('no_review');
    expect(notFoundKind(new ApiError(500, []))).toBeNull();
    expect(notFoundKind(new Error('x'))).toBeNull();
  });
});
