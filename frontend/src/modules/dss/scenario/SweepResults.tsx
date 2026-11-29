
import { useState } from 'react';
import { Alert, Badge } from '../../../shared/ui';
import { ScenarioCandidateModal } from './ScenarioCandidateModal';

import type {
  CandidateSummary,
  SweepRead,
} from './types';

import {
  formatScore,
  formatPercent,
  CRITERION_KEYS,
  CRITERION_LABEL,
} from './format';

type Props = {
  sweep: SweepRead;
  stale?: boolean;
};

export function SweepResults({
  sweep,
  stale = false,
}: Props) {
  const [candidateId, setCandidateId] =
    useState<number | null>(null);

  const ranked = sweep.candidates.filter(
    candidate =>
      candidate.status === 'done' &&
      candidate.rank !== null,
  );

  const unranked = sweep.candidates.filter(
    candidate =>
      candidate.status !== 'done' ||
      candidate.rank === null,
  );

  const current = ranked.find(
    candidate => candidate.is_current,
  );

  const currentScore = current?.score;

  const better = currentScore == null
    ? []
    : ranked.filter(
        candidate =>
          !candidate.is_current &&
          candidate.score !== null &&
          candidate.score > currentScore,
      );

  // Preserve the ranking returned by the backend.
  const recommended =
    sweep.no_suitable_candidate === true
      ? undefined
      : better[0];

  return (
    <div className="sd-results">
      {recommended && !stale && (
        <section className="sd-recommendation">
          <div className="sd-recommendation-heading">
            <span className="sd-eyebrow">
              {sweep.no_action_needed
                ? 'Alternatif dengan skor tertinggi'
                : 'Rekomendasi utama'}
            </span>

            <Badge variant="success" size="sm">
              Peringkat {recommended.rank}
            </Badge>
          </div>

          <div className="sd-recommendation-title">
            <h3>{recommended.label}</h3>

            <div className="sd-recommendation-score">
              <span>Skor total</span>
              <strong>
                {formatScore(recommended.score)}
              </strong>
            </div>
          </div>

          <p className="sd-reason">
            {recommended.reason}
          </p>

          {sweep.no_action_needed && (
            <p className="sd-muted">
              Pilihan Anda tidak memperburuk indikator utama
              DSS dibandingkan baseline. Alternatif ini dapat
              dipertimbangkan, tetapi perubahan tidak wajib
              dilakukan.
            </p>
          )}

          <button
            type="button"
            className="sd-link"
            onClick={() =>
              setCandidateId(recommended.candidate_id)
            }
          >
            Lihat detail rekomendasi
          </button>
        </section>
      )}

      {!recommended &&
        sweep.no_suitable_candidate &&
        !stale &&
        current && (
          <section className="sd-recommendation sd-recommendation--neutral">
            <span className="sd-eyebrow">
              Pilihan saat ini
            </span>

            <div className="sd-recommendation-title">
              <h3>{current.label}</h3>

              <div className="sd-recommendation-score">
                <span>Skor total</span>
                <strong>
                  {formatScore(current.score)}
                </strong>
              </div>
            </div>

            <p className="sd-reason">
              {current.reason}
            </p>

            <p className="sd-muted">
              Tidak ditemukan alternatif dengan skor
              lebih tinggi daripada pilihan Anda.
            </p>

            <button
              type="button"
              className="sd-link"
              onClick={() =>
                setCandidateId(current.candidate_id)
              }
            >
              Lihat detail penilaian
            </button>
          </section>
        )}

      <section className="sd-ranking">
        <div className="sd-section-heading">
          <h3>Peringkat kandidat</h3>

          <p className="sd-muted">
            Kandidat diurutkan berdasarkan hasil
            penilaian DSS.
          </p>
        </div>

        {ranked.length === 0 ? (
          <Alert variant="info">
            Tidak ada kandidat yang berhasil dinilai.
          </Alert>
        ) : (
          <div className="sd-table-wrap">
            <table className="data-table sd-ranking-table">
              <thead>
                <tr>
                  <th>Peringkat</th>
                  <th>Kandidat</th>
                  <th>Skor total</th>
                  <th>Perbandingan skor</th>
                  <th>Detail</th>
                </tr>
              </thead>

              <tbody>
                {ranked.map(candidate => (
                  <CandidateRow
                    key={candidate.candidate_id}
                    candidate={candidate}
                    currentScore={currentScore}
                    recommended={
                      !stale &&
                      candidate.candidate_id ===
                        recommended?.candidate_id
                    }
                    onView={() =>
                      setCandidateId(candidate.candidate_id)
                    }
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {unranked.length > 0 && (
        <details className="sd-unranked">
          <summary>
            Kandidat tidak dinilai ({unranked.length})
          </summary>

          <div className="sd-unranked-list">
            {unranked.map(candidate => (
              <article
                key={candidate.candidate_id}
                className="sd-unranked-item"
              >
                <div className="sd-unranked-heading">
                  <strong>{candidate.label}</strong>

                  <Badge
                    size="sm"
                    variant={
                      candidate.status === 'failed'
                        ? 'danger'
                        : 'neutral'
                    }
                  >
                    {candidate.status === 'failed'
                      ? 'Gagal'
                      : candidate.status === 'excluded'
                        ? 'Dikecualikan'
                        : 'Tidak diberi peringkat'}
                  </Badge>
                </div>

                <p className="sd-muted">
                  {candidate.error ||
                    candidate.reason ||
                    'Tidak ada keterangan tambahan.'}
                </p>
              </article>
            ))}
          </div>
        </details>
      )}

      <div className="sd-ranking-note">
        <p className="sd-muted">
          Skor dihitung berdasarkan kriteria yang berlaku
          pada masing-masing kandidat.
          Rekomendasi mendukung keputusan,
          bukan menggantikannya.
        </p>

        <div className="sd-weight-list">
          {CRITERION_KEYS.map(key => (
            <span key={key}>
              {CRITERION_LABEL[key]}:{' '}
              <strong>
                {formatPercent(sweep.weights[key])}
              </strong>
            </span>
          ))}
        </div>
      </div>

      {candidateId !== null && (
        <ScenarioCandidateModal
            key={`${sweep.sweep_id}-${candidateId}`}
            scenarioId={sweep.scenario.scenario_id}
            snapshotId={sweep.snapshot_id}
            candidateId={candidateId}
            situation={sweep.situation}
            lever={sweep.lever}
            currentCandidate={
            sweep.candidates.find(candidate => candidate.is_current) ?? null
            }
            onClose={() => setCandidateId(null)}
        />
      )}
    </div>
  );
}

function CandidateRow({
  candidate,
  currentScore,
  recommended,
  onView,
}: {
  candidate: CandidateSummary;
  currentScore?: number | null;
  recommended: boolean;
  onView: () => void;
}) {
  const score = candidate.score;

  const assessment =
    score == null || currentScore == null
      ? null
      : score > currentScore
        ? 'higher'
        : score < currentScore
          ? 'lower'
          : 'equal';

  return (
    <tr
      className={
        recommended
          ? 'sd-row--recommended'
          : candidate.is_current
            ? 'sd-row--current'
            : undefined
      }
    >
      <td className="sd-rank-number">
        {candidate.rank ?? '—'}
      </td>

      <td>
        <div className="sd-candidate-name">
          <strong>{candidate.label}</strong>

          {candidate.is_current && (
            <Badge size="sm" variant="neutral">
              Pilihan Anda
            </Badge>
          )}

          {recommended && (
            <Badge size="sm" variant="success">
              Skor tertinggi
            </Badge>
          )}

          {candidate.replicated && (
            <span className="sd-muted">
              Monte Carlo
            </span>
          )}
        </div>
      </td>

      <td>
        <ScoreBar value={score} />
      </td>

      <td>
        {candidate.is_current ? (
          <span className="sd-muted">
            Acuan
          </span>
        ) : assessment === 'higher' ? (
          <span className="sd-assessment sd-assessment--higher">
            Lebih tinggi
          </span>
        ) : assessment === 'lower' ? (
          <span className="sd-assessment sd-assessment--lower">
            Lebih rendah
          </span>
        ) : assessment === 'equal' ? (
          <span className="sd-muted">
            Setara
          </span>
        ) : (
          '—'
        )}
      </td>

      <td>
        <button
          type="button"
          className="sd-link"
          onClick={onView}
          aria-label={`Lihat detail ${candidate.label}`}
        >
          Lihat
        </button>
      </td>
    </tr>
  );
}

function ScoreBar({
  value,
}: {
  value?: number | null;
}) {
  if (value == null) return <span>—</span>;

  return (
    <div className="sd-score">
      <div
        className="sd-score-track"
        aria-hidden="true"
      >
        <span
          style={{
            width: `${Math.max(
              0,
              Math.min(100, value * 100),
            )}%`,
          }}
        />
      </div>

      <span className="sd-score-value">
        {formatScore(value)}
      </span>
    </div>
  );
}
