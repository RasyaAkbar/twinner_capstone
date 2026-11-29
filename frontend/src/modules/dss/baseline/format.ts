import { ApiError } from '../../../shared/api/client';
import type { CandidateSummary, CriterionKey, KpiItem, KpiStatus, Problem, ProblemKind, ReviewStatus } from './api';

export const PROBLEM_KIND_LABEL: Record<ProblemKind, string> = {
  project_delay: 'Proyek terlambat',
  member_overload: 'Beban berlebih',
};

export const CRITERIA: { key: CriterionKey; label: string; hint: string }[] = [
  { key: 'role_match', label: 'Cocok peran', hint: 'Apakah anggota ini memegang peran yang dibutuhkan task (peran utama paling baik)' },
  { key: 'available_capacity', label: 'Waktu luang', hint: 'Seberapa banyak waktu luang anggota ini selama task dikerjakan' },
  { key: 'current_work', label: 'Beban pengambil', hint: 'Semakin tinggi, semakin sedikit pekerjaan anggota ini sendiri yang terganggu' },
  { key: 'kpi_effect', label: 'Perbaikan', hint: 'Seberapa besar masalah ini dan indikator lain membaik' },
];

export const REVIEW_STATUS_LABEL: Record<ReviewStatus, string> = {
  pending: 'Menunggu',
  running: 'Berjalan',
  done: 'Selesai',
  failed: 'Gagal',
  cancelled: 'Digantikan',
};

export const KPI_STATUS_LABEL: Record<KpiStatus, string> = {
  better: 'Membaik',
  same: 'Sama',
  worse: 'Memburuk',
};

const dateFormat = new Intl.DateTimeFormat('id-ID', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const dateTimeFormat = new Intl.DateTimeFormat('id-ID', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

/** Tanggal ISO `YYYY-MM-DD` ke "9 Nov 2026"; kosong menjadi "—". */
export function formatDate(value: string | null | undefined): string {
  return value ? dateFormat.format(new Date(`${value}T00:00:00Z`)) : '—';
}

export function formatDateTime(value: string | null | undefined): string {
  return value ? dateTimeFormat.format(new Date(value)) : '—';
}

/** Angka untuk dibaca: paling banyak dua desimal, koma desimal Indonesia. */
export function formatNumber(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  return new Intl.NumberFormat('id-ID', { maximumFractionDigits: digits }).format(value);
}

/** Rasio beban terhadap kapasitas ke persen bulat (1.2 → "120%"). */
export function formatPercent(ratio: number | null | undefined): string {
  if (ratio === null || ratio === undefined || !Number.isFinite(ratio)) return '—';
  return `${Math.round(ratio * 100)}%`;
}

/** Skor 0..1 ke persen bulat ("87%"). */
export function formatScore(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  return `${Math.round(value * 100)}%`;
}

/** Nilai KPI sesuai satuannya; peluang ditampilkan sebagai persen. */
export function formatKpiValue(item: Pick<KpiItem, 'unit'>, value: number | null): string {
  if (value === null) return '—';
  if (item.unit === 'probability') return `${formatNumber(value * 100, 0)}%`;
  if (item.unit === 'working_days') return `${formatNumber(value, 1)} hari`;
  return formatNumber(value);
}

export function formatKpiDelta(item: Pick<KpiItem, 'unit'>, delta: number | null): string {
  if (delta === null || delta === 0) return delta === 0 ? '0' : '—';
  const sign = delta > 0 ? '+' : '−';
  return `${sign}${formatKpiValue(item, Math.abs(delta))}`;
}

/** Schedule Variance (hari kerja, + = terlambat) ke kalimat pendek. */
export function describeScheduleVariance(sv: number | null | undefined): string {
  if (sv === null || sv === undefined) return 'Tidak dapat diluncurkan';
  if (sv > 0) return `Terlambat ${formatNumber(sv, 1)} hari kerja`;
  if (sv < 0) return `${formatNumber(-sv, 1)} hari kerja lebih awal`;
  return 'Tepat target';
}

export type Outcome = { tone: 'success' | 'warning' | 'danger' | 'neutral'; label: string };

/** Hasil satu kandidat terhadap masalahnya, untuk kolom status. */
export function candidateOutcome(candidate: CandidateSummary, kind: ProblemKind): Outcome {
  if (candidate.status === 'excluded') return { tone: 'neutral', label: 'Dikecualikan' };
  if (candidate.status === 'failed') return { tone: 'danger', label: 'Gagal' };
  if (candidate.is_current) return { tone: 'neutral', label: 'Kondisi sekarang' };
  if (candidate.worsens_problem) return { tone: 'danger', label: 'Memperburuk' };
  if (!candidate.improves_problem) return { tone: 'neutral', label: 'Tidak membantu' };
  if (candidate.resolved) return { tone: 'success', label: 'Teratasi' };
  if (kind === 'project_delay' && candidate.extra_days) {
    return { tone: 'warning', label: `Masih +${candidate.extra_days} hari` };
  }
  return { tone: 'warning', label: 'Berkurang sebagian' };
}

/** Kandidat menurut peringkat, lalu yang dikecualikan atau gagal (urutan dari API). */
export function splitCandidates(problem: Problem): { ranked: CandidateSummary[]; others: CandidateSummary[] } {
  return {
    ranked: problem.candidates.filter((c) => c.rank !== null),
    others: problem.candidates.filter((c) => c.rank === null),
  };
}

export function recommendedCandidate(problem: Problem): CandidateSummary | null {
  if (problem.recommended_candidate_id === null) return null;
  return problem.candidates.find((c) => c.candidate_id === problem.recommended_candidate_id) ?? null;
}

export type NotFound = 'no_snapshot' | 'no_review';

/**
 * Jenis 404 dari GET /baseline-dss. Klien API hanya menyimpan pesan `detail`, jadi dibedakan
 * dari pesannya (service.NoSnapshotError dan service.NoReviewError di backend).
 */
export function notFoundKind(error: unknown): NotFound | null {
  if (!(error instanceof ApiError) || error.status !== 404) return null;
  return error.message.startsWith('Belum ada baseline snapshot') ? 'no_snapshot' : 'no_review';
}

export function isActive(status: ReviewStatus): boolean {
  return status === 'pending' || status === 'running';
}
