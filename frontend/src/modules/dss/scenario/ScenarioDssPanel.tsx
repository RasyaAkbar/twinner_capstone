import { useEffect, useState } from 'react';
import {
  ApiError,
  isApiUnreachable,
} from '../../../shared/api/client';
import { Icon } from '../../../shared/components/Icon';
import { Alert, Badge, Button } from '../../../shared/ui';
import { SweepResults } from './SweepResults';

import {
  listDssScenarios,
  getSweep,
  restartSweep,
} from './api';

import type {
  DssScenario,
  SweepRead,
} from './types';

import {
  SWEEP_STATUS_LABEL,
  formatSituation,
  formatSource,
  formatDateTime,
  isActive,
} from './format';

import './scenarioDss.css';

const POLL_MS = 1500;

type SweepLoad =
  | { state: 'idle' }
  | { state: 'loading' }
  | { state: 'no_sweep' }
  | { state: 'error'; message: string }
  | { state: 'ready'; sweep: SweepRead };

function errorMessage(error: unknown): string {
  if (isApiUnreachable(error)) {
    return 'API belum terhubung. Pastikan backend dan basis data berjalan.';
  }

  return error instanceof Error
    ? error.message
    : 'Terjadi kesalahan yang tidak dikenal.';
}

export function ScenarioDssPanel() {
  const [scenarios, setScenarios] = useState<DssScenario[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const [loadingScenarios, setLoadingScenarios] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [load, setLoad] = useState<SweepLoad>({
    state: 'idle',
  });

  const [restarting, setRestarting] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const [listRevision, setListRevision] = useState(0);
  const [sweepRevision, setSweepRevision] = useState(0);

  const selected = scenarios.find(
    item => item.scenario.scenario_id === selectedId,
  );

  const sweep = load.state === 'ready'
    ? load.sweep
    : null;

  const active = isActive(sweep?.status);

  // Load scenarios with saved simulation results.
  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;

    setLoadingScenarios(true);
    setListError(null);

    async function fetchScenarios() {
      try {
        const rows = await listDssScenarios(signal);

        if (signal.aborted) return;

        setScenarios(rows);

        setSelectedId(current => {
          if (
            current !== null &&
            rows.some(
              item => item.scenario.scenario_id === current,
            )
          ) {
            return current;
          }

          return null;
        });
      } catch (error) {
        if (!signal.aborted) {
          setListError(errorMessage(error));
        }
      } finally {
        if (!signal.aborted) {
          setLoadingScenarios(false);
        }
      }
    }

    void fetchScenarios();

    return () => controller.abort();
  }, [listRevision]);

  // Load the selected sweep and poll while it is active.
  useEffect(() => {
    if (selectedId === null) {
      setLoad({ state: 'idle' });
      return;
    }

    const scenarioId = selectedId;
    const controller = new AbortController();
    const signal = controller.signal;

    let timer: number | undefined;

    setLoad({ state: 'loading' });

    async function refresh() {
      try {
        const response = await getSweep(scenarioId, signal);

        if (signal.aborted) return;

        setLoad({
          state: 'ready',
          sweep: response,
        });

        if (isActive(response.status)) {
          timer = window.setTimeout(
            () => void refresh(),
            POLL_MS,
          );
        }
      } catch (error) {
        if (signal.aborted) return;

        if (error instanceof ApiError && error.status === 404) {
          setLoad({ state: 'no_sweep' });
        } else {
          setLoad({
            state: 'error',
            message: errorMessage(error),
          });
        }
      }
    }

    void refresh();

    return () => {
      controller.abort();

      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [selectedId, sweepRevision, listRevision]);

  async function restart() {
    if (selectedId === null || restarting || active) return;

    setRestarting(true);
    setNotice(null);

    try {
      await restartSweep(selectedId);
    } catch (error) {
      // A sweep may already have started in the background.
      if (!(error instanceof ApiError && error.status === 409)) {
        setNotice(errorMessage(error));
      }
    } finally {
      setRestarting(false);
      setSweepRevision(value => value + 1);
    }
  }

  function refreshAll() {
    setNotice(null);
    setListRevision(value => value + 1);
  }

  const canRestart =
    !!selected &&
    (
      load.state === 'no_sweep' ||
      load.state === 'ready'
    );

  const stale = !!sweep && (
    sweep.is_stale ||
    sweep.run_id !== selected?.run_id
  );

  const currentCandidate = sweep?.candidates.find(
  candidate =>
    candidate.is_current &&
    candidate.status === 'done' &&
    candidate.rank !== null,
);

const currentScore = currentCandidate?.score;

const betterCandidates = currentScore == null
  ? null
  : sweep?.candidates.filter(
      candidate =>
        !candidate.is_current &&
        candidate.status === 'done' &&
        candidate.rank !== null &&
        candidate.score !== null &&
        candidate.score > currentScore,
    ).length ?? 0;

  return (
    <section
      className="module-panel sd-panel"
      aria-label="Rekomendasi per skenario"
    >
      <div className="panel-heading panel-heading-wrap">
        <div>
          <h2>Rekomendasi per skenario</h2>

          <p className="sd-subtitle">
            Evaluasi alternatif keputusan berdasarkan
            hasil simulasi skenario yang telah disimpan.
          </p>
        </div>

        <Button
          variant="outline"
          size="sm"
          disabled={loadingScenarios || restarting}
          onClick={refreshAll}
        >
          Muat ulang
        </Button>
      </div>

      <div className="sd-body">
        {notice && (
          <Alert
            variant="danger"
            onDismiss={() => setNotice(null)}
          >
            {notice}
          </Alert>
        )}

        {loadingScenarios && (
          <p className="sd-muted" role="status">
            Memuat daftar skenario...
          </p>
        )}

        {listError && (
          <Alert
            variant="danger"
            title="Daftar skenario tidak dapat dimuat"
          >
            {listError}
          </Alert>
        )}

        {!loadingScenarios &&
          !listError &&
          scenarios.length === 0 && (
            <EmptyState
              title="Belum ada simulasi tersimpan"
              text="Jalankan simulasi dengan Run and Save terlebih dahulu untuk mendapatkan rekomendasi."
            />
          )}

        {!loadingScenarios &&
          !listError &&
          scenarios.length > 0 && (
            <>
              <div className="sd-selector">
                <label
                  className="sd-field"
                  htmlFor="dss-scenario"
                >
                  <span>Pilih skenario</span>

                  <select
                    id="dss-scenario"
                    value={selectedId ?? ''}
                    disabled={restarting}
                    onChange={event => {
                      setNotice(null);
                      setLoad({ state: 'loading' });

                      setSelectedId(
                        event.target.value
                          ? Number(event.target.value)
                          : null,
                      );
                    }}
                  >
                    <option value="">
                      Pilih skenario tersimpan...
                    </option>

                    {scenarios.map(item => (
                      <option
                        key={item.scenario.scenario_id}
                        value={item.scenario.scenario_id}
                      >
                        {item.scenario.name}
                        {' — '}
                        {formatSituation(item.scenario.situation)}
                      </option>
                    ))}
                  </select>
                </label>

                <p className="sd-muted">
                  Hanya skenario dengan hasil simulasi
                  tersimpan yang ditampilkan.
                </p>
              </div>

              {!selected && (
                <EmptyState
                  title="Pilih skenario"
                  text="Pilih salah satu skenario untuk melihat hasil analisis dan alternatif keputusan."
                />
              )}

              {selected && (
                <>
                  <div className="sd-scenario-info">
                    <dl className="sd-meta">
                      <div>
                        <dt>Situasi keputusan</dt>
                        <dd>
                          {formatSituation(
                            selected.scenario.situation,
                          )}
                        </dd>
                      </div>

                      <div>
                        <dt>Snapshot</dt>
                        <dd>
                          #{sweep?.snapshot_id ??
                            selected.scenario.snapshot_id}
                        </dd>
                      </div>

                      <div>
                        <dt>Sumber data</dt>
                        <dd>
                          {formatSource(
                            sweep?.data_source ??
                              selected.scenario.data_source,
                          )}
                        </dd>
                      </div>

                      <div>
                        <dt>Simulasi terakhir</dt>
                        <dd>
                          {formatDateTime(
                            selected.run_created_at,
                          )}
                        </dd>
                      </div>
                    </dl>
                  </div>

                  {load.state === 'loading' && (
                    <p className="sd-muted" role="status">
                      Memuat hasil rekomendasi...
                    </p>
                  )}

                  {load.state === 'error' && (
                    <Alert
                      variant="danger"
                      title="Rekomendasi tidak dapat dimuat"
                    >
                      {load.message}
                    </Alert>
                  )}

                  {load.state === 'no_sweep' && (
                    <EmptyState
                      title="Belum ada rekomendasi"
                      text="Hasil simulasi ini belum memiliki analisis DSS. Jalankan rekomendasi untuk mengevaluasi alternatif keputusan."
                    />
                  )}

                  {sweep && (
                    <div className="sd-sweep">
                      <div className="sd-sweep-heading">
                        <div>
                          <h3>Status analisis</h3>
                          <p className="sd-muted">
                            Keputusan yang dievaluasi:
                            {' '}
                            {sweep.lever_label || '—'}
                          </p>
                        </div>

                        <Badge
                          variant={
                            sweep.status === 'done'
                              ? 'success'
                              : sweep.status === 'failed'
                                ? 'danger'
                                : active
                                  ? 'info'
                                  : 'neutral'
                          }
                          size="sm"
                          dot
                        >
                          {SWEEP_STATUS_LABEL[sweep.status]}
                        </Badge>
                      </div>

                      {stale && (
                        <Alert
                          variant="warning"
                          title="Rekomendasi tidak mutakhir"
                        >
                          Hasil ini mungkin tidak sesuai
                          dengan parameter atau simulasi
                          terbaru. Periksa skenario dan
                          jalankan Run and Save kembali
                          jika diperlukan.
                        </Alert>
                      )}

                      {active && (
                        <SweepProgress sweep={sweep} />
                      )}

                      {sweep.status === 'failed' && (
                        <Alert
                          variant="danger"
                          title="Analisis DSS gagal"
                        >
                          {sweep.error ??
                            'Tidak ada keterangan tambahan.'}
                          {' '}
                          Jalankan ulang untuk mencoba lagi.
                        </Alert>
                      )}

                      {sweep.status === 'cancelled' && (
                        <Alert variant="info">
                          Analisis ini telah dibatalkan
                          atau digantikan oleh analisis
                          yang lebih baru. Muat ulang
                          untuk melihat status terbaru.
                        </Alert>
                      )}

                      {sweep.status === 'done' && (
                        <div className="sd-completed">
                          <div className="sd-metrics">
                            <Metric
                                label="Kandidat dinilai"
                                value={`${sweep.ranked_candidates} / ${sweep.candidates.length}`}
                            />

                            <Metric
                                label="Peringkat pilihan Anda"
                                value={
                                sweep.current_rank === null
                                    ? '—'
                                    : `${sweep.current_rank} / ${sweep.ranked_candidates}`
                                }
                            />

                            <Metric
                                label="Alternatif dengan skor lebih tinggi"
                                value={betterCandidates ?? '—'}
                            />
                            </div>

                          {sweep.no_lever && (
                            <Alert variant="info">
                              {sweep.no_lever}
                            </Alert>
                          )}

                          {sweep.truncated && (
                            <Alert variant="info">
                              {sweep.omitted_candidates}
                              {' '}
                              kandidat tidak disimulasikan
                              karena batas jumlah kandidat.
                            </Alert>
                          )}

                          {sweep.no_action_needed && (
                            <Alert
                              variant="success"
                              title="Tidak ada tindakan tambahan yang diperlukan"
                            >
                              Berdasarkan indikator utama
                              DSS, pilihan Anda tidak
                              memperburuk kondisi baseline.
                            </Alert>
                          )}

                          {sweep.no_suitable_candidate && (
                            <Alert variant="info">
                              Tidak ada kandidat dengan
                              skor lebih tinggi daripada
                              pilihan Anda.
                            </Alert>
                          )}

                          <SweepResults
                            key={sweep.sweep_id}
                            sweep={sweep}
                            stale={stale}
                          />

                          <p className="sd-muted">
                            Analisis selesai pada
                            {' '}
                            {formatDateTime(sweep.finished_at)}.
                          </p>
                        </div>
                      )}
                    </div>
                  )}

                  {canRestart && (
                    <div className="sd-actions">
                      <Button
                        variant="outline"
                        loading={restarting}
                        disabled={active || restarting}
                        onClick={() => void restart()}
                      >
                        {load.state === 'no_sweep'
                          ? 'Jalankan rekomendasi'
                          : 'Jalankan ulang'}
                      </Button>
                    </div>
                  )}
                </>
              )}
            </>
          )}
      </div>
    </section>
  );
}

function SweepProgress({ sweep }: { sweep: SweepRead }) {
  const total = sweep.total_candidates;
  const completed = sweep.completed_candidates;

  const progress = total > 0
    ? Math.min(100, Math.max(0, completed / total * 100))
    : 0;

  return (
    <div
      className="sd-progress"
      role="status"
      aria-live="polite"
    >
      <div className="sd-progress-text">
        <strong>
          {sweep.status === 'pending'
            ? 'Menunggu giliran...'
            : total > 0 && completed >= total
              ? 'Menyelesaikan analisis...'
              : 'Mengevaluasi alternatif keputusan...'}
        </strong>

        <span className="sd-muted">
          {total > 0
            ? `${completed} dari ${total} kandidat`
            : 'Menyiapkan kandidat'}
        </span>
      </div>

      <div
        className="sd-progress-track"
        role="progressbar"
        aria-label="Progress analisis kandidat"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={
          total > 0 ? Math.round(progress) : undefined
        }
      >
        <span
          style={{ width: `${progress}%` }}
        />
      </div>

      <p className="sd-muted">
        Analisis berjalan di latar belakang.
        Anda dapat membuka halaman lain selama proses berlangsung.
      </p>
    </div>
  );
}

function Metric({
  label,
  value,
}: {
  label: string;
  value: number | string;
}) {
  return (
    <article className="sd-metric">
      <span>{label}</span>
      <strong>{value}</strong>
    </article>
  );
}

function EmptyState({
  title,
  text,
}: {
  title: string;
  text: string;
}) {
  return (
    <div className="empty-state compact">
      <span className="empty-icon">
        <Icon name="list-checks" size="lg" />
      </span>

      <h3>{title}</h3>
      <p>{text}</p>
    </div>
  );
}
