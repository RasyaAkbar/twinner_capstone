import type {
  CandidateRead,
  CandidateSummary,
  SweepSummary,
} from './types';

type Props = {
  situation: SweepSummary['situation'];
  lever: string;
  detail: CandidateRead;
  currentCandidate: CandidateSummary | null;
};

const DECISION_CONFIG = {
  new_member: {
    title: 'Penunjukan mentor',
    emptyLabel: 'Tanpa mentor',
  },
  priority_change: {
    title: 'Perubahan prioritas proyek',
    emptyLabel: 'Tidak tersedia',
  },
  critical_bug: {
    title: 'Penanggung jawab perbaikan bug',
    emptyLabel: 'Tidak ditentukan',
  },
} as const;

function getDecisionLabel(
  candidate: CandidateSummary,
  situation: SweepSummary['situation'],
  emptyLabel: string,
): string {
  if (candidate.value === null) {
    return candidate.label || emptyLabel;
  }

  if (
    situation === 'priority_change' &&
    typeof candidate.value === 'number'
  ) {
    return `Prioritas ${candidate.value}`;
  }

  return candidate.label || String(candidate.value);
}

export function CandidateDecision({
  situation,
  lever,
  detail,
  currentCandidate,
}: Props) {
  if (
    situation !== 'new_member' &&
    situation !== 'priority_change' &&
    situation !== 'critical_bug'
  ) {
    return null;
  }

  const config = DECISION_CONFIG[situation];

  const alternativeLabel = getDecisionLabel(
    detail,
    situation,
    config.emptyLabel,
  );

  const currentLabel = currentCandidate
    ? getDecisionLabel(
        currentCandidate,
        situation,
        config.emptyLabel,
      )
    : 'Tidak tersedia';

  const scoreComparison =
    detail.score === null ||
    currentCandidate?.score == null
      ? null
      : detail.score > currentCandidate.score
        ? 'higher'
        : detail.score < currentCandidate.score
          ? 'lower'
          : 'equal';

  return (
    <section className="sd-detail-section">
      <h4>
        {detail.is_current
          ? 'Keputusan saat ini'
          : 'Alternatif keputusan'}
      </h4>

      <article
        className="sd-decision-card"
        data-lever={lever}
      >
        <strong>{config.title}</strong>

        {detail.is_current ? (
          <div className="sd-decision-value">
            <span>Pilihan Anda</span>
            <strong>{alternativeLabel}</strong>
          </div>
        ) : (
          <div className="sd-decision-comparison">
            <div className="sd-decision-value">
              <span>Pilihan Anda</span>
              <strong>{currentLabel}</strong>
            </div>

            <span
              className="sd-decision-arrow"
              aria-hidden="true"
            >
              →
            </span>

            <div className="sd-decision-value sd-decision-value--alternative">
              <span>Alternatif</span>
              <strong>{alternativeLabel}</strong>
            </div>
          </div>
        )}

        {situation === 'priority_change' && (
          <p className="sd-muted">
            Peringkat 1 merupakan prioritas tertinggi.
          </p>
        )}

        {!detail.is_current &&
          scoreComparison !== null && (
            <p className="sd-decision-note">
              {scoreComparison === 'higher'
                ? 'Alternatif ini memiliki skor lebih tinggi daripada pilihan Anda.'
                : scoreComparison === 'lower'
                  ? 'Alternatif ini memiliki skor lebih rendah daripada pilihan Anda.'
                  : 'Alternatif ini memiliki skor yang setara dengan pilihan Anda.'}
            </p>
          )}
      </article>
    </section>
  );
}