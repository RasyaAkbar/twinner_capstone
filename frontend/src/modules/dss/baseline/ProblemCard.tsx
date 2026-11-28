import { useState } from 'react';
import { Badge } from '../../../shared/ui';
import type { CandidateSummary, Problem } from './api';
import {
  candidateOutcome,
  CRITERIA,
  describeScheduleVariance,
  formatDate,
  formatPercent,
  formatScore,
  PROBLEM_KIND_LABEL,
  recommendedCandidate,
  splitCandidates,
} from './format';

/** Kandidat berperingkat yang langsung terlihat; sisanya lewat "Tampilkan semua". */
const VISIBLE_CANDIDATES = 5;

type Props = { problem: Problem; onSelect: (candidateId: number) => void };

export function ProblemCard({ problem, onSelect }: Props) {
  const [showAll, setShowAll] = useState(false);
  const { ranked, others } = splitCandidates(problem);
  const visible = showAll ? ranked : ranked.slice(0, VISIBLE_CANDIDATES);
  const best = recommendedCandidate(problem);
  const delay = problem.kind === 'project_delay';

  return (
    <article className="bd-problem" aria-labelledby={`bd-problem-${problem.problem_id}`}>
      <header className="bd-problem-head">
        <div>
          <Badge variant={delay ? 'danger' : 'warning'} size="sm">{PROBLEM_KIND_LABEL[problem.kind]}</Badge>
          <h3 id={`bd-problem-${problem.problem_id}`}>{problem.label}</h3>
          <p>{problem.summary}.</p>
        </div>
      </header>

      <ProblemFacts problem={problem} />

      <Recommendation problem={problem} best={best} onSelect={onSelect} />

      {ranked.length > 1 && (
        <div className="bd-table-wrap">
          <table className="data-table bd-table">
            <caption className="bd-caption">Semua tindakan yang dicoba, menurut peringkat</caption>
            <thead>
              <tr>
                <th scope="col" className="num">#</th>
                <th scope="col">Tindakan</th>
                <th scope="col">Skor</th>
                {CRITERIA.map((c) => <th scope="col" key={c.key} className="num" title={c.hint}>{c.label}</th>)}
                <th scope="col">Hasil</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((candidate) => (
                <CandidateRow key={candidate.candidate_id} candidate={candidate} problem={problem}
                  recommended={candidate.candidate_id === problem.recommended_candidate_id} onSelect={onSelect} />
              ))}
            </tbody>
          </table>
          {ranked.length > VISIBLE_CANDIDATES && (
            <button type="button" className="bd-link bd-more" onClick={() => setShowAll((v) => !v)}>
              {showAll ? 'Tampilkan lebih sedikit' : `Tampilkan semua (${ranked.length})`}
            </button>
          )}
        </div>
      )}

      {problem.truncated && (
        <p className="bd-muted">{problem.omitted_candidates} kandidat lain tidak disimulasikan karena batas jumlah kandidat.</p>
      )}

      {others.length > 0 && (
        <details className="bd-others">
          <summary>{others.length} kandidat dikecualikan atau gagal</summary>
          <ul>
            {others.map((c) => (
              <li key={c.candidate_id}><strong>{c.label}</strong>: {c.error ?? c.reason}</li>
            ))}
          </ul>
        </details>
      )}
    </article>
  );
}

function ProblemFacts({ problem }: { problem: Problem }) {
  const f = problem.facts;
  const items: [string, string][] = problem.kind === 'project_delay'
    ? [
        ['Target', formatDate(f.target)],
        ['Perkiraan selesai', f.completion ? formatDate(f.completion) : 'Tidak dapat dihitung'],
        ['Keterlambatan', describeScheduleVariance(f.schedule_variance)],
        ['Penambahan hari', problem.extra_days ? `+${problem.extra_days} hari kerja → ${formatDate(f.new_target)}` : '—'],
        ['Penyebab', f.cause_label ?? '—'],
      ]
    : [
        ['Minggu kelebihan beban', `${f.overloaded_week_count ?? 0} minggu`],
        ['Beban minggu tersibuk', `${formatPercent(f.peak_rli)} dari kapasitas (batas ${formatPercent(f.threshold)})`],
        ['Berturut-turut', f.sustained ? `${f.longest_run} minggu (terus-menerus)` : `${f.longest_run ?? 0} minggu`],
        ['Minggu mulai', (f.overloaded_weeks ?? []).map((w) => formatDate(w)).join(', ') || '—'],
      ];
  if (problem.kind === 'project_delay' && f.unscheduled_tasks) {
    items.push(['Task tidak terjadwal', String(f.unscheduled_tasks)]);
  }
  return (
    <dl className="bd-facts">
      {items.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl>
  );
}

function Recommendation({ problem, best, onSelect }: { problem: Problem; best: CandidateSummary | null; onSelect: (id: number) => void }) {
  if (best) {
    const outcome = candidateOutcome(best, problem.kind);
    return (
      <div className="bd-reco">
        <div className="bd-reco-head">
          <span className="bd-reco-tag">Disarankan</span>
          <strong>{best.label}</strong>
          <Badge variant={outcome.tone} size="sm">{outcome.label}</Badge>
          <span className="bd-reco-score">Skor {formatScore(best.score)}</span>
        </div>
        <ReasonList text={best.reason} />
        <button type="button" className="bd-link" onClick={() => onSelect(best.candidate_id)}>Lihat rincian dan dampak KPI</button>
      </div>
    );
  }
  const current = problem.candidates.find((c) => c.is_current);
  const chain = problem.facts.cause === 'dependency_chain';
  const title = chain
    ? 'Memindahkan task tidak membantu'
    : problem.no_lever
      ? 'Tidak ada tindakan yang dapat dicoba'
      : 'Tidak ada pengalihan yang memperbaiki masalah ini';
  const body = problem.no_lever
    ? `${problem.no_lever}.`
    : 'Pengalihan yang dicoba tidak mengurangi masalah ini. Keputusan diserahkan kepada Anda.';
  // Pesan rangkaian task sudah menyebut penambahan hari.
  const extra = !chain && problem.kind === 'project_delay' && problem.extra_days
    ? ` Alternatifnya, geser target ${problem.extra_days} hari kerja ke ${formatDate(problem.facts.new_target)}.`
    : '';
  return (
    <div className="bd-reco bd-reco--none">
      <div className="bd-reco-head">
        <span className="bd-reco-tag">Tidak ada saran</span>
        <strong>{title}</strong>
      </div>
      <p>{body}{extra}</p>
      {current && !problem.no_lever && (
        <button type="button" className="bd-link" onClick={() => onSelect(current.candidate_id)}>Lihat kondisi sekarang</button>
      )}
    </div>
  );
}

function CandidateRow({ candidate, problem, recommended, onSelect }: {
  candidate: CandidateSummary; problem: Problem; recommended: boolean; onSelect: (id: number) => void;
}) {
  const outcome = candidateOutcome(candidate, problem.kind);
  return (
    <tr className={[recommended && 'bd-row--best', candidate.is_current && 'bd-row--current'].filter(Boolean).join(' ') || undefined}>
      <td className="num">{candidate.rank}</td>
      <td className="bd-cell-action">
        <button type="button" className="bd-row-link" onClick={() => onSelect(candidate.candidate_id)}>
          {candidate.label}
        </button>
      </td>
      <td><ScoreBar value={candidate.score} /></td>
      {CRITERIA.map((c) => <td key={c.key} className="num">{formatScore(candidate.criteria[c.key])}</td>)}
      <td><span className={`bd-outcome bd-outcome--${outcome.tone}`}>{outcome.label}</span></td>
    </tr>
  );
}

/**
 * Alasan dari backend: satu gagasan per baris (dipisah baris baru), ditampilkan sebagai daftar.
 * Baris "Tidak disarankan" diberi warna peringatan.
 */
export function ReasonList({ text }: { text: string }) {
  const lines = text.split('\n').map((line) => line.trim()).filter(Boolean);
  if (lines.length <= 1) return <p className="bd-reason-text">{text}</p>;
  return (
    <ul className="bd-reason">
      {lines.map((line, i) => (
        <li key={i} className={line.startsWith('Tidak disarankan') ? 'bd-reason--warn' : undefined}>{line}</li>
      ))}
    </ul>
  );
}

export function ScoreBar({ value }: { value: number | null }) {
  const width = Math.round((value ?? 0) * 100);
  return (
    <span className="bd-score">
      <span className="bd-score-track" aria-hidden="true"><span style={{ width: `${width}%` }} /></span>
      <span className="bd-score-value">{formatScore(value)}</span>
    </span>
  );
}
