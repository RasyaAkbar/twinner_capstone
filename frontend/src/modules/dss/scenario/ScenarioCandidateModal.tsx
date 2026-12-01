import { useEffect, useState } from 'react';
import { Alert, Badge, Button, Modal } from '../../../shared/ui';

import { ReasonList } from '../baseline/ProblemCard';
import { formatNumber } from '../baseline/format';

import { getBaselineById } from '../../simulasi/api';
import type { Baseline } from '../../simulasi/types';

import { getCandidate } from './api';
import { CandidateDecision } from './CandidateDecision';

import type {
  CandidateRead,
  CandidateSummary,
  CriterionKey,
  KpiItem,
  SweepSummary,
} from './types';

import {
  CRITERION_KEYS,
  CRITERION_LABEL,
  formatScore,
  formatDate,
  isPercentageKpi,
} from './format';

type Props = {
  scenarioId: number;
  snapshotId: number;
  candidateId: number | null;
  situation: SweepSummary['situation'];
  lever: string;
  currentCandidate: CandidateSummary | null;
  onClose: () => void;
};

type Load =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; detail: CandidateRead };

type Basis = 'current' | 'baseline';
type Tab = 'summary' | 'kpi';

const STATUS_LABEL = {
  better: 'Membaik',
  same: 'Tetap',
  worse: 'Memburuk',
} as const;

export function ScenarioCandidateModal({
  scenarioId,
  snapshotId,
  candidateId,
  situation,
  lever,
  currentCandidate,
  onClose,
}: Props) {
  const [load, setLoad] = useState<Load>({
    state: 'loading',
  });

  const [baseline, setBaseline] =
    useState<Baseline | null>(null);

  const [baselineError, setBaselineError] =
    useState(false);

  const [revision, setRevision] = useState(0);

  useEffect(() => {
    if (candidateId === null) return;

    const controller = new AbortController();

    setLoad({ state: 'loading' });

    getCandidate(
      scenarioId,
      candidateId,
      controller.signal,
    )
      .then(detail => {
        if (!controller.signal.aborted) {
          setLoad({ state: 'ready', detail });
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;

        setLoad({
          state: 'error',
          message: error instanceof Error
            ? error.message
            : 'Gagal memuat detail rekomendasi.',
        });
      });

    return () => controller.abort();
  }, [scenarioId, candidateId, revision]);

  useEffect(() => {
    if (candidateId === null) return;

    const controller = new AbortController();

    setBaseline(null);
    setBaselineError(false);

    getBaselineById(snapshotId, controller.signal)
      .then(data => {
        if (!controller.signal.aborted) {
          setBaseline(data);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setBaselineError(true);
        }
      });

    return () => controller.abort();
  }, [snapshotId, candidateId, revision]);

  return (
    <Modal
      open={candidateId !== null}
      onClose={onClose}
      title="Detail rekomendasi"
      size="lg"
      footer={
        <Button variant="outline" onClick={onClose}>
          Tutup
        </Button>
      }
    >
      <div className="sd-candidate-modal">
        {load.state === 'loading' && (
          <p role="status" className="sd-muted">
            Memuat detail rekomendasi...
          </p>
        )}

        {load.state === 'error' && (
          <div className="sd-detail-error">
            <Alert variant="danger">
              {load.message}
            </Alert>

            <Button
              variant="outline"
              onClick={() => setRevision(v => v + 1)}
            >
              Coba lagi
            </Button>
          </div>
        )}

        {load.state === 'ready' && (
          <CandidateDetail
            key={load.detail.candidate_id}
            detail={load.detail}
            baseline={baseline}
            baselineError={baselineError}
            situation={situation}
            lever={lever}
            currentCandidate={currentCandidate}
          />
        )}
      </div>
    </Modal>
  );
}

function CandidateDetail({
  detail,
  baseline,
  baselineError,
  situation,
  lever,
  currentCandidate,
}: {
  detail: CandidateRead;
  baseline: Baseline | null;
  baselineError: boolean;
  situation: SweepSummary['situation'];
  lever: string;
  currentCandidate: CandidateSummary | null;
}) {
  const [tab, setTab] = useState<Tab>('summary');

  return (
    <div className="sd-detail">
      <section className="sd-detail-intro">
        <div className="sd-detail-heading">
          <div>
            <h3>{detail.label}</h3>

            <div className="sd-detail-badges">
              {detail.rank !== null && (
                <Badge variant="neutral" size="sm">
                  Peringkat {detail.rank}
                </Badge>
              )}

              {detail.is_current && (
                <Badge variant="neutral" size="sm">
                  Pilihan Anda
                </Badge>
              )}

              {detail.replicated && (
                <Badge variant="info" size="sm">
                  Monte Carlo
                </Badge>
              )}
            </div>
          </div>

          <div className="sd-detail-score">
            <span>Skor total</span>
            <strong>{formatScore(detail.score)}</strong>
          </div>
        </div>
      </section>

      <div
        className="segmented sd-candidate-tabs"
        role="group"
        aria-label="Bagian detail rekomendasi"
      >
        <button
          type="button"
          className={tab === 'summary' ? 'active' : undefined}
          aria-pressed={tab === 'summary'}
          onClick={() => setTab('summary')}
        >
          Ringkasan rekomendasi
        </button>

        <button
          type="button"
          className={tab === 'kpi' ? 'active' : undefined}
          aria-pressed={tab === 'kpi'}
          onClick={() => setTab('kpi')}
        >
          Dampak KPI
        </button>
      </div>

      {tab === 'summary' ? (
        <>
          <section className="sd-detail-section">
            <h4>Alasan rekomendasi</h4>

            <div className="bd-detail-reason">
              <ReasonList text={detail.reason} />
            </div>
          </section>

          <CandidateDecision
            situation={situation}
            lever={lever}
            detail={detail}
            currentCandidate={currentCandidate}
         />

          {detail.actions.length > 0 && (
            <section className="sd-detail-section">
              <h4>Usulan tindakan</h4>

              {baselineError && (
                <p className="sd-muted">
                  Nama task dan anggota tidak dapat dimuat.
                  ID dari hasil analisis tetap ditampilkan.
                </p>
              )}

              <div className="sd-detail-actions">
                {detail.actions.map((action, index) => (
                  <ActionCard
                    key={index}
                    action={action}
                    index={index}
                    baseline={baseline}
                  />
                ))}
              </div>
            </section>
          )}

          <section className="sd-detail-section">
            <h4>Rincian penilaian</h4>

            <div className="sd-detail-criteria">
              {CRITERION_KEYS.map(key => (
                <CriterionCard
                  key={key}
                  criterion={key}
                  score={detail.criteria[key]}
                  facts={detail.criteria_facts[key]}
                />
              ))}
            </div>

            <p className="sd-muted">
              Skor berada pada skala 0–1.
              Kriteria yang tidak berlaku tidak ditampilkan
              sebagai skor nol. Skor dan peringkat mengikuti
              hasil penilaian DSS.
            </p>
          </section>
        </>
      ) : (
        <KpiImpact detail={detail} />
      )}
    </div>
  );
}

function CriterionCard({
  criterion,
  score,
  facts,
}: {
  criterion: CriterionKey;
  score?: number | null;
  facts?: Record<string, unknown>;
}) {
  return (
    <div className="sd-detail-criterion">
      <div className="sd-detail-criterion-heading">
        <span>{CRITERION_LABEL[criterion]}</span>

        <strong>
          {score == null
            ? 'Tidak berlaku'
            : formatScore(score)}
        </strong>
      </div>

      {score != null && (
        <>
          <div className="sd-detail-track">
            <span
              style={{
                width: `${Math.min(
                  100,
                  Math.max(0, score * 100),
                )}%`,
              }}
            />
          </div>

          <CriterionFacts
            criterion={criterion}
            facts={facts}
          />
        </>
      )}
    </div>
  );
}

function CriterionFacts({
  criterion,
  facts,
}: {
  criterion: CriterionKey;
  facts?: Record<string, unknown>;
}) {
  if (!facts) return null;

  const lines: string[] = [];

  const number = (key: string): number | null => {
    const value = facts[key];

    return typeof value === 'number' &&
      Number.isFinite(value)
      ? value
      : null;
  };

  const text = (key: string): string | null => {
    const value = facts[key];

    return typeof value === 'string' && value
      ? value
      : null;
  };

  switch (criterion) {
    case 'role_match': {
      const match = text('match');
      const seniority = text('seniority');

      const matchLabels: Record<string, string> = {
        primary: 'Peran utama sesuai.',
        secondary: 'Peran sekunder sesuai.',
        none: 'Tidak ada kecocokan peran.',
      };

      if (match && matchLabels[match]) {
        lines.push(matchLabels[match]);
      }

      if (seniority) {
        lines.push(`Senioritas: ${seniority}.`);
      }

      break;
    }

    case 'available_capacity': {
      const available = number('available_days');
      const working = number('working_days');

      if (available !== null && working !== null) {
        lines.push(
          `${formatNumber(available, 2)} dari ` +
          `${formatNumber(working, 2)} hari kerja tersedia.`,
        );
      }

      const start = text('start');
      const end = text('end');

      if (start && end) {
        lines.push(
          `${formatDate(start)} – ${formatDate(end)}.`,
        );
      }

      break;
    }

    case 'current_work': {
      const overloaded = number('overloaded_weeks');
      const peakRli = number('peak_rli');
      const delay = number('own_delay_days');

      if (overloaded !== null) {
        lines.push(
          `Periode kelebihan beban: ${formatNumber(overloaded, 0)} minggu.`,
        );
      }

      if (peakRli !== null) {
        lines.push(
          `RLI tertinggi: ${formatNumber(peakRli, 3)}.`,
        );
      }

      if (delay !== null) {
        lines.push(
          `Keterlambatan pekerjaan sendiri: ` +
          `${formatNumber(delay, 2)} hari.`,
        );
      }

      break;
    }

    case 'kpi_effect': {
      const better = number('better');
      const same = number('same');
      const worse = number('worse');

      if (
        better !== null &&
        same !== null &&
        worse !== null
      ) {
        lines.push(
          `${better} membaik, ${same} tetap, ` +
          `${worse} memburuk.`,
        );
      }

      break;
    }
  }

  if (lines.length === 0) return null;

  return (
    <div className="sd-criterion-facts">
      {lines.map((line, index) => (
        <p key={index}>{line}</p>
      ))}
    </div>
  );
}

function ActionCard({
  action,
  index,
  baseline,
}: {
  action: Record<string, unknown>;
  index: number;
  baseline: Baseline | null;
}) {
  const taskIds = Array.isArray(action.task_ids)
    ? action.task_ids.filter(
        (id): id is string => typeof id === 'string',
      )
    : [];

  const target =
    typeof action.to_resource_id === 'string'
      ? action.to_resource_id
      : null;

  const fromDate =
    typeof action.from_date === 'string'
      ? action.from_date
      : null;

  const resource = baseline?.resources.find(
    item => item.resource_id === target,
  );

  const resourceLabel = resource
    ? `${resource.resource_name} (${resource.resource_id})`
    : target;

  const role = baseline?.roles.find(
    item => item.role_id === resource?.primary_role_id,
  );

  const isReassignment =
    taskIds.length > 0 && target !== null;

  // Penolong (assist_task) membantu tanpa mengambil alih; pengalihan dapat kembali (cuti).
  const isAssist = action.type === 'assist_task';

  const returnOn =
    typeof action.return_on === 'string'
      ? action.return_on
      : null;

  return (
    <article className="sd-action-card">
      <strong>
        {isReassignment
          ? isAssist ? 'Penolong task' : 'Pengalihan task'
          : `Tindakan ${index + 1}`}
      </strong>

      {isReassignment ? (
        <>
          <div className="sd-action-tasks">
            <span className="sd-muted">
              {isAssist ? 'Task yang dibantu' : 'Task yang dialihkan'} ({taskIds.length})
            </span>

            <ul className="sd-action-task-list">
              {taskIds.map(id => {
                const task = baseline?.tasks.find(
                  item => item.task_id === id,
                );

                return (
                  <li key={id}>
                    <span>
                      {task?.task_name ?? id}
                    </span>

                    {task && <small>{id}</small>}
                  </li>
                );
              })}
            </ul>
          </div>

          <dl>
            <div>
              <dt>{isAssist ? 'Dibantu oleh' : 'Dialihkan kepada'}</dt>
              <dd>{resourceLabel}</dd>

              {role && (
                <dd className="sd-muted">
                  {role.role_name}
                </dd>
              )}
            </div>

            {fromDate && (
              <div>
                <dt>{isAssist ? 'Mulai membantu' : 'Mulai pengalihan'}</dt>
                <dd>{formatDate(fromDate)}</dd>
              </div>
            )}

            {returnOn && (
              <div>
                <dt>Kembali ke pemilik mulai</dt>
                <dd>{formatDate(returnOn)}</dd>
              </div>
            )}
          </dl>
        </>
      ) : (
        <p className="sd-muted">
          Lihat alasan rekomendasi untuk penjelasan tindakan.
        </p>
      )}
    </article>
  );
}

function KpiImpact({
  detail,
}: {
  detail: CandidateRead;
}) {
  const [basis, setBasis] = useState<Basis>('current');
  const [showAll, setShowAll] = useState(false);

  const items = basis === 'current'
    ? detail.vs_current
    : detail.vs_baseline;

  const better = items.filter(
    item => item.status === 'better',
  ).length;

  const same = items.filter(
    item => item.status === 'same',
  ).length;

  const worse = items.filter(
    item => item.status === 'worse',
  ).length;

  const visible = showAll
    ? items
    : items.filter(item => item.status !== 'same');

  const hasMedian = items.some(
    item => item.basis === 'median',
  );

  return (
    <section className="sd-detail-section sd-kpi-section">
      <div
        className="segmented sd-detail-switch"
        role="group"
        aria-label="Acuan perbandingan KPI"
      >
        <button
          type="button"
          className={basis === 'current' ? 'active' : undefined}
          aria-pressed={basis === 'current'}
          onClick={() => setBasis('current')}
        >
          Terhadap pilihan Anda
        </button>

        <button
          type="button"
          className={basis === 'baseline' ? 'active' : undefined}
          aria-pressed={basis === 'baseline'}
          onClick={() => setBasis('baseline')}
        >
          Terhadap baseline
        </button>
      </div>

      <p className="sd-muted">
        {basis === 'current'
          ? 'Membandingkan alternatif dengan keputusan yang sebelumnya Anda simulasikan.'
          : 'Membandingkan alternatif dengan kondisi awal sebelum perubahan skenario.'}
      </p>

      {hasMedian && (
        <Alert variant="info">
          Indikator dengan basis median menggunakan
          nilai tengah (P50) dari simulasi Monte Carlo.
          Indikator lainnya menggunakan hasil
          simulasi deterministik.
        </Alert>
      )}

      <div className="sd-kpi-summary">
        <div className="sd-kpi-summary--better">
          <strong>{better}</strong>
          <span>Membaik</span>
        </div>

        <div className="sd-kpi-summary--same">
          <strong>{same}</strong>
          <span>Tetap</span>
        </div>

        <div className="sd-kpi-summary--worse">
          <strong>{worse}</strong>
          <span>Memburuk</span>
        </div>
      </div>

      <label className="sd-kpi-filter">
        <input
          type="checkbox"
          checked={showAll}
          onChange={event =>
            setShowAll(event.target.checked)
          }
        />
        Tampilkan semua indikator
      </label>

      {visible.length === 0 ? (
        <p className="sd-muted">
          {items.length === 0
            ? 'Data KPI tidak tersedia.'
            : 'Tidak ada indikator dengan status membaik atau memburuk.'}
        </p>
      ) : (
        <div className="sd-table-wrap">
          <table className="data-table sd-detail-kpi">
            <thead>
              <tr>
                <th>Indikator</th>
                <th className="num">
                  {basis === 'current'
                    ? 'Pilihan Anda'
                    : 'Baseline'}
                </th>
                <th className="num">Alternatif</th>
                <th className="num">Selisih</th>
                <th>Status</th>
              </tr>
            </thead>

            <tbody>
              {visible.map(item => (
                <tr key={item.key}>
                  <td>
                    <div className="sd-kpi-name">
                      {item.label}

                      {item.basis === 'median' && (
                        <small>P50</small>
                      )}
                    </div>
                  </td>

                  <td className="num">
                    {formatValue(item, item.baseline)}
                  </td>

                  <td className="num">
                    {formatValue(item, item.scenario)}
                  </td>

                  <td className="num">
                    {formatDelta(item)}
                  </td>

                  <td>
                    <span
                      className={`sd-kpi-status sd-kpi-status--${item.status}`}
                    >
                      {STATUS_LABEL[item.status]}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {!showAll && same > 0 && (
        <p className="sd-muted">
          {same} indikator berstatus tetap disembunyikan.
        </p>
      )}

      {detail.replication && (
        <p className="sd-muted">
          Monte Carlo: {detail.replication.runs} percobaan
          simulasi · Seed {detail.replication.seed}
        </p>
      )}
    </section>
  );
}

function formatValue(
  item: KpiItem,
  value: number | null,
): string {
  if (value === null) return '—';

  if (isPercentageKpi(item.key, item.unit)) {
    return `${formatNumber(value * 100, 2)}%`;
  }

  switch (item.unit) {
    case 'working_days':
      return `${formatNumber(value, 2)} hari`;

    case 'count':
      return formatNumber(value, 0);

    case 'index':
    case 'ratio':
      return formatNumber(value, 3);

    default:
      return formatNumber(value, 2);
  }
}

function formatDelta(item: KpiItem): string {
  if (item.delta === null) return '—';
  if (item.delta === 0) return '0';

  const sign = item.delta > 0 ? '+' : '−';
  const absolute = Math.abs(item.delta);

  if (isPercentageKpi(item.key, item.unit)) {
    const points = absolute * 100;

    if (points < 0.01) {
      return `${sign}<0,01 pp`;
    }

    return `${sign}${formatNumber(points, 2)} pp`;
  }

  if (
    (item.unit === 'index' || item.unit === 'ratio') &&
    absolute < 0.001
  ) {
    return `${sign}<0,001`;
  }

  if (
    item.unit === 'working_days' &&
    absolute < 0.01
  ) {
    return `${sign}<0,01 hari`;
  }

  return `${sign}${formatValue(item, absolute)}`;
}
