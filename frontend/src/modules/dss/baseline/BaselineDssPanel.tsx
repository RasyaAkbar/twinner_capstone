import { useCallback, useEffect, useState } from 'react';
import { ApiError, isApiUnreachable } from '../../../shared/api/client';
import { Icon } from '../../../shared/components/Icon';
import { Alert, Badge, Button } from '../../../shared/ui';
import { getReview, restartReview, type Review } from './api';
import { CandidateDetailModal } from './CandidateDetailModal';
import { formatDate, formatDateTime, isActive, notFoundKind, REVIEW_STATUS_LABEL } from './format';
import { ProblemCard } from './ProblemCard';
import './baselineDss.css';

/** Jeda polling selama review masih pending/running. */
const POLL_MS = 1500;

type Load =
  | { state: 'loading' }
  | { state: 'no_snapshot' }
  | { state: 'no_review' }
  | { state: 'error'; message: string }
  | { state: 'ready'; review: Review };

/**
 * Rekomendasi › Kondisi saat ini: diagnosis baseline snapshot terbaru dan tindakan yang
 * disarankan per masalah (UC-07, backend `GET /baseline-dss`).
 */
export function BaselineDssPanel() {
  const [load, setLoad] = useState<Load>({ state: 'loading' });
  const [restarting, setRestarting] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [selected, setSelected] = useState<number | null>(null);

  const refresh = useCallback((signal?: AbortSignal) => {
    getReview(signal)
      .then((review) => setLoad({ state: 'ready', review }))
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') return;
        const missing = notFoundKind(error);
        if (missing) setLoad({ state: missing });
        else setLoad({ state: 'error', message: errorMessage(error) });
      });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    refresh(controller.signal);
    return () => controller.abort();
  }, [refresh]);

  // Review berjalan di latar belakang: muat ulang sampai selesai.
  const active = load.state === 'ready' && isActive(load.review.status);
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => refresh(controller.signal), POLL_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [active, load, refresh]);

  async function restart() {
    setRestarting(true);
    setNotice(null);
    try {
      await restartReview();
    } catch (error) {
      // 409: review masih berjalan; cukup tampilkan kemajuannya.
      if (!(error instanceof ApiError && error.status === 409)) setNotice(errorMessage(error));
    } finally {
      setRestarting(false);
      refresh();
    }
  }

  const canRestart = load.state === 'ready' || load.state === 'no_review';

  return (
    <section className="module-panel bd-panel" aria-label="Rekomendasi kondisi saat ini">
      <div className="panel-heading panel-heading-wrap">
        <div>
          <h2>Rekomendasi kondisi saat ini</h2>
          <p className="bd-subtitle">
            Masalah pada baseline snapshot terbaru, tanpa skenario, beserta tindakan yang disarankan untuk setiap masalah.
          </p>
        </div>
        {canRestart && (
          <Button variant="outline" size="sm" loading={restarting} disabled={active} onClick={() => void restart()}>
            {load.state === 'no_review' ? 'Jalankan rekomendasi' : 'Jalankan ulang'}
          </Button>
        )}
      </div>
      <div className="bd-body">
        {notice && <Alert variant="danger" onDismiss={() => setNotice(null)}>{notice}</Alert>}
        {load.state === 'loading' && <p className="bd-muted" role="status">Memuat rekomendasi...</p>}
        {load.state === 'error' && (
          <Alert variant="danger" title="Rekomendasi tidak dapat dimuat">
            {load.message}{' '}
            <button type="button" className="bd-link" onClick={() => { setLoad({ state: 'loading' }); refresh(); }}>Coba lagi</button>
          </Alert>
        )}
        {load.state === 'no_snapshot' && (
          <EmptyState title="Belum ada baseline snapshot" text="Impor baseline snapshot di modul Simulasi lebih dulu. Rekomendasi dimulai otomatis setelah impor." />
        )}
        {load.state === 'no_review' && (
          <EmptyState title="Belum ada rekomendasi" text="Snapshot ini belum didiagnosis. Pilih Jalankan rekomendasi untuk mencari masalah dan tindakan yang disarankan." />
        )}
        {load.state === 'ready' && <ReviewView review={load.review} onSelect={setSelected} />}
      </div>
      <CandidateDetailModal candidateId={selected} onClose={() => setSelected(null)} />
    </section>
  );
}

function ReviewView({ review, onSelect }: { review: Review; onSelect: (candidateId: number) => void }) {
  const delays = review.problems.filter((p) => p.kind === 'project_delay').length;
  const overloads = review.problems.filter((p) => p.kind === 'member_overload').length;
  const recommended = review.problems.filter((p) => p.recommended_candidate_id !== null).length;

  return (
    <div className="bd-review">
      <dl className="bd-meta">
        <div><dt>Snapshot</dt><dd>#{review.snapshot_id} · {review.data_source === 'puti' ? 'Data PuTI' : 'Data sintetis'}</dd></div>
        <div><dt>Periode simulasi</dt><dd>{formatDate(review.start_date)} – {formatDate(review.end_date)}</dd></div>
        <div><dt>Diperbarui</dt><dd>{formatDateTime(review.finished_at ?? review.created_at)}</dd></div>
        <div><dt>Status</dt><dd><StatusBadge review={review} /></dd></div>
      </dl>

      {review.is_stale && (
        <Alert variant="warning" title="Snapshot sudah berganti">
          Rekomendasi ini untuk snapshot #{review.snapshot_id}, sedangkan snapshot terbaru #{review.current_snapshot_id}. Jalankan ulang untuk memperbaruinya.
        </Alert>
      )}

      {isActive(review.status) && <Progress review={review} />}

      {review.status === 'failed' && (
        <Alert variant="danger" title="Rekomendasi gagal dibuat">{review.error ?? 'Tanpa keterangan.'} Jalankan ulang untuk mencoba lagi.</Alert>
      )}
      {review.status === 'cancelled' && (
        <Alert variant="info">Review ini digantikan review yang lebih baru. Muat ulang halaman.</Alert>
      )}

      {review.status === 'done' && (
        review.no_action_needed ? (
          <EmptyState
            tone="success"
            title="Tidak ada tindakan yang diperlukan"
            text="Tidak ada proyek yang terlambat dari target dan tidak ada anggota yang berbeban berlebih pada baseline ini."
          />
        ) : (
          <>
            <div className="bd-metrics">
              <Metric label="Masalah ditemukan" value={review.total_problems + review.omitted_problems} />
              <Metric label="Proyek terlambat" value={delays} tone="danger" />
              <Metric label="Anggota berbeban berlebih" value={overloads} tone="warning" />
              <Metric label="Punya rekomendasi" value={`${recommended} / ${review.problems.length}`} tone="success" />
            </div>
            {review.omitted_problems > 0 && (
              <Alert variant="info">
                {review.omitted_problems} masalah lain yang lebih ringan tidak diberi kandidat karena batas jumlah masalah per review.
              </Alert>
            )}
            <div className="bd-problems">
              {review.problems.map((problem) => <ProblemCard key={problem.problem_id} problem={problem} onSelect={onSelect} />)}
            </div>
            <p className="bd-muted bd-footnote">
              Skor gabungan empat kriteria berbobot sama ({Object.values(review.weights).map((w) => `${Math.round(w * 100)}%`).join(' / ')}).
              Rekomendasi mendukung keputusan, bukan menggantikannya: Tanpa tindakan selalu ikut dinilai.
            </p>
          </>
        )
      )}
    </div>
  );
}

function StatusBadge({ review }: { review: Review }) {
  const variant = review.status === 'done' ? 'success' : review.status === 'failed' ? 'danger' : isActive(review.status) ? 'info' : 'neutral';
  return <Badge variant={variant} size="sm" dot>{REVIEW_STATUS_LABEL[review.status]}</Badge>;
}

function Progress({ review }: { review: Review }) {
  const total = review.total_candidates;
  const done = review.completed_candidates;
  const ratio = total > 0 ? done / total : 0;
  return (
    <div className="bd-progress" role="status" aria-live="polite">
      <div className="bd-progress-text">
        <strong>{review.status === 'pending' ? 'Menunggu giliran...' : 'Mensimulasikan kandidat tindakan...'}</strong>
        <span className="bd-muted">{total > 0 ? `${done} dari ${total} kandidat` : 'Mendiagnosis baseline'}</span>
      </div>
      <div className="bd-progress-track" aria-hidden="true"><span style={{ width: `${Math.round(ratio * 100)}%` }} /></div>
    </div>
  );
}

function Metric({ label, value, tone }: { label: string; value: number | string; tone?: 'danger' | 'warning' | 'success' }) {
  return (
    <article className={`bd-metric${tone ? ` bd-metric--${tone}` : ''}`}>
      <span>{label}</span>
      <strong>{value}</strong>
    </article>
  );
}

function EmptyState({ title, text, tone }: { title: string; text: string; tone?: 'success' }) {
  return (
    <div className={`empty-state compact${tone ? ` bd-empty--${tone}` : ''}`}>
      <span className="empty-icon"><Icon name="list-checks" size="lg" /></span>
      <h3>{title}</h3>
      <p>{text}</p>
    </div>
  );
}

function errorMessage(error: unknown): string {
  if (isApiUnreachable(error)) return 'API belum terhubung. Pastikan backend dan basis data berjalan, lalu coba lagi.';
  if (error instanceof Error) return error.message;
  return 'Terjadi kesalahan yang tidak dikenal.';
}
