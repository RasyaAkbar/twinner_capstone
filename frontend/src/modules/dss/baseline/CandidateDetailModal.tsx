import { useEffect, useState } from 'react';
import { Badge, Button, Modal } from '../../../shared/ui';
import { getCandidate, type CandidateDetail, type CriterionKey } from './api';
import {
  CRITERIA,
  formatDate,
  formatKpiDelta,
  formatKpiValue,
  formatNumber,
  formatPercent,
  KPI_STATUS_LABEL,
} from './format';
import { ReasonList, ScoreBar } from './ProblemCard';

type Props = { candidateId: number | null; onClose: () => void };

type Load = { state: 'idle' } | { state: 'loading' } | { state: 'error'; message: string } | { state: 'ready'; detail: CandidateDetail };

export function CandidateDetailModal({ candidateId, onClose }: Props) {
  const [load, setLoad] = useState<Load>({ state: 'idle' });

  useEffect(() => {
    if (candidateId === null) return;
    const controller = new AbortController();
    setLoad({ state: 'loading' });
    getCandidate(candidateId, controller.signal)
      .then((detail) => setLoad({ state: 'ready', detail }))
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') return;
        setLoad({ state: 'error', message: error instanceof Error ? error.message : 'Gagal memuat rincian.' });
      });
    return () => controller.abort();
  }, [candidateId]);

  const title = load.state === 'ready' ? load.detail.label : 'Rincian tindakan';
  return (
    <Modal open={candidateId !== null} onClose={onClose} title={title} size="lg"
      footer={<Button variant="outline" onClick={onClose}>Tutup</Button>}>
      {load.state === 'loading' && <p role="status">Memuat rincian...</p>}
      {load.state === 'error' && <p role="alert">{load.message}</p>}
      {load.state === 'ready' && <Detail detail={load.detail} />}
    </Modal>
  );
}

function Detail({ detail }: { detail: CandidateDetail }) {
  const changed = detail.vs_baseline.filter((item) => item.status !== 'same');
  const unchanged = detail.vs_baseline.length - changed.length;
  return (
    <div className="bd-detail">
      <section>
        <div className="bd-detail-score">
          <span>Skor total</span>
          <ScoreBar value={detail.score} />
          {detail.rank !== null && <Badge size="sm" variant="neutral">Peringkat {detail.rank}</Badge>}
          {detail.worsens_problem && <Badge size="sm" variant="danger">Memperburuk masalah</Badge>}
          {detail.resolved && <Badge size="sm" variant="success">Masalah teratasi</Badge>}
        </div>
        <div className="bd-detail-reason"><ReasonList text={detail.reason} /></div>
      </section>

      {detail.actions.length > 0 && (
        <section>
          <h4>Tindakan</h4>
          <ul className="bd-actions">
            {detail.actions.map((action, i) => (
              <li key={i}>
                Alihkan {action.task_ids.join(', ')} {detail.from_resource_id ? `dari ${detail.from_resource_id} ` : ''}
                ke {action.to_resource_id} mulai {formatDate(action.from_date)}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h4>Rincian skor</h4>
        <dl className="bd-criteria">
          {CRITERIA.map((c) => (
            <div key={c.key}>
              <dt>{c.label}<small>{c.hint}</small></dt>
              <dd>
                <ScoreBar value={detail.criteria[c.key] ?? null} />
                <span className="bd-muted">{describeFacts(c.key, detail.criteria_facts[c.key], detail.criteria[c.key])}</span>
              </dd>
            </div>
          ))}
        </dl>
      </section>

      <section>
        <h4>Perubahan indikator dibandingkan rencana sekarang</h4>
        {detail.replication && (
          <p className="bd-muted">Angka "dengan tindakan" adalah nilai tengah dari {detail.replication.runs} kali simulasi acak (Monte Carlo).</p>
        )}
        {changed.length === 0 ? (
          <p className="bd-muted">Tidak ada indikator yang berubah.</p>
        ) : (
          <div className="bd-table-wrap">
            <table className="data-table bd-kpi-table">
              <thead>
                <tr>
                  <th scope="col">Indikator</th>
                  <th scope="col" className="num">Sekarang</th>
                  <th scope="col" className="num">Dengan tindakan</th>
                  <th scope="col" className="num">Selisih</th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                {changed.map((item) => (
                  <tr key={item.key}>
                    <td>{item.label}</td>
                    <td className="num">{formatKpiValue(item, item.baseline)}</td>
                    <td className="num">{formatKpiValue(item, item.scenario)}</td>
                    <td className="num">{formatKpiDelta(item, item.delta)}</td>
                    <td><span className={`bd-outcome bd-outcome--${item.status === 'better' ? 'success' : 'danger'}`}>{KPI_STATUS_LABEL[item.status]}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {unchanged > 0 && changed.length > 0 && <p className="bd-muted">{unchanged} indikator lain tidak berubah.</p>}
      </section>
    </div>
  );
}

/** Fakta mentah satu kriteria menjadi satu kalimat pendek. */
function describeFacts(key: CriterionKey, facts: Record<string, unknown> | undefined, score: number | null | undefined): string {
  if (score === null || score === undefined || !facts) return 'Tidak dinilai: tidak ada anggota yang mengambil task.';
  const n = (k: string) => (typeof facts[k] === 'number' ? (facts[k] as number) : null);
  switch (key) {
    case 'role_match': {
      const roles = (facts.roles as string[] | undefined)?.join(' atau ') ?? '—';
      if (facts.match === 'primary') return `${roles} adalah peran utamanya.`;
      if (facts.match === 'secondary') return `${roles} adalah peran cadangannya.`;
      return `Tidak memegang peran ${roles}.`;
    }
    case 'available_capacity':
      return `Luang ${formatNumber(n('available_days'), 1)} dari ${n('working_days') ?? '—'} hari kerja (${formatDate(facts.start as string)} – ${formatDate(facts.end as string)}).`;
    case 'current_work': {
      const parts: string[] = [];
      const delay = n('own_delay_days') ?? 0;
      const weeks = n('overloaded_weeks') ?? 0;
      const peak = n('peak_rli') ?? 0;
      if (delay > 0) parts.push(`task miliknya mundur ${delay} hari kerja`);
      if (weeks > 0) parts.push(`jadi kelebihan beban ${weeks} minggu`);
      if (peak > 1e-6) parts.push(`beban minggu tersibuknya +${formatPercent(peak)} kapasitas`);
      return parts.length ? `${parts.join(', ')}.` : 'Pekerjaannya sendiri tidak terganggu.';
    }
    case 'kpi_effect': {
      const better = n('better') ?? 0;
      const worse = n('worse') ?? 0;
      const fixed = facts.resolved === true ? 'Masalah teratasi. ' : '';
      return `${fixed}Indikator lain: ${better} membaik, ${worse} memburuk.`;
    }
  }
}
