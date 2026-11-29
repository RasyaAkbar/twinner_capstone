import type { SweepStatus, CriterionKey } from './types';

export const SWEEP_STATUS_LABEL: Record<SweepStatus, string> = {
  pending: 'Menunggu',
  running: 'Sedang diproses',
  done: 'Selesai',
  failed: 'Gagal',
  cancelled: 'Dibatalkan',
};

export const CRITERION_LABEL: Record<CriterionKey, string> = {
  role_match: 'Kesesuaian peran',
  available_capacity: 'Kapasitas tersedia',
  current_work: 'Dampak pekerjaan saat ini',
  kpi_effect: 'Dampak KPI',
};

export const CRITERION_KEYS: CriterionKey[] = [
  'role_match',
  'available_capacity',
  'current_work',
  'kpi_effect',
];

export function isActive(status?: SweepStatus): boolean {
  return status === 'pending' || status === 'running';
}

export function formatSituation(value: string): string {
  return value
    .replace(/_/g, ' ')
    .replace(/\b\w/g, c => c.toUpperCase());
}

export function formatSource(value: string): string {
  return value === 'puti'
    ? 'Data PuTI'
    : value === 'synthetic'
      ? 'Data sintetis'
      : value;
}

export function formatDateTime(value?: string | null): string {
  if (!value) return '—';

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) return '—';

  return new Intl.DateTimeFormat('id-ID', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}

export function formatScore(value?: number | null): string {
  if (value == null) return '—';

  return new Intl.NumberFormat('id-ID', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

export function formatPercent(value?: number | null): string {
  if (value == null) return '—';

  return new Intl.NumberFormat('id-ID', {
    style: 'percent',
    maximumFractionDigits: 1,
  }).format(value);
}

export function formatDate(value?: string | null): string {
  if (!value) return '—';

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) return value;

  return new Intl.DateTimeFormat('id-ID', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(date);
}

const PERCENTAGE_KPIS = new Set([
  'rework_rate',
  'blocked_ratio',
  'reallocated_ratio',
]);

export function isPercentageKpi(
  key: string,
  unit: string,
): boolean {
  return unit === 'probability' ||
    PERCENTAGE_KPIS.has(key);
}