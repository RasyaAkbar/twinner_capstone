import { useEffect, useState } from 'react';
import { listScenarios } from '../simulasi/api';
import {
  getRunPreview,
  getSimulationResult,
} from '../simulasi/simulationApi';
import type {
  RunPreview,
  SimulationResult,
} from '../simulasi/simulationTypes';
import type { ScenarioSummary } from '../simulasi/types';
import {
  compareScenarios,
  MAX_COMPARED_SCENARIOS,
} from './evaluationApi';
import type { ScenarioComparison } from './evaluationTypes';
import { KpiComparisonTable } from './KpiComparisonTable';
import { ScenarioRanking } from './ScenarioRanking';
import './evaluasi.css';

type Entry = {
  scenario: ScenarioSummary;
  preview?: RunPreview;
  error?: string;
};

const message = (e: unknown) =>
  e instanceof Error ? e.message : 'Terjadi kesalahan.';

const label = (s: string) =>
  s.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());

const sourceLabel = (s?: string) =>
  s === 'synthetic'
    ? 'Data sintetis'
    : s === 'puti'
      ? 'Data PuTI'
      : s ?? '—';

const dateLabel = (s?: string) =>
  s
    ? new Intl.DateTimeFormat('id-ID', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        timeZone: 'UTC',
      }).format(new Date(s + 'T00:00:00Z'))
    : '—';

export function EvaluasiPage() {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] =
    useState<ScenarioComparison | null>(null);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;

    setLoading(true);
    setError('');
    setSelected([]);
    setResult(null);

    async function load() {
      try {
        const scenarios = await listScenarios({}, signal);
        const rows: Entry[] = [];

        // Bounded concurrency; avoid fetching full
        // simulation results for every scenario.
        for (let i = 0; i < scenarios.length; i += 6) {
          if (signal.aborted) return;

          rows.push(
            ...(await Promise.all(
              scenarios.slice(i, i + 6).map(async scenario => {
                try {
                  return {
                    scenario,
                    preview: await getRunPreview(
                      scenario.scenario_id,
                      signal,
                    ),
                  };
                } catch (e) {
                  return {
                    scenario,
                    error: message(e),
                  };
                }
              }),
            )),
          );
        }

        if (!signal.aborted) {
          setEntries(rows);
        }
      } catch (e) {
        if (!signal.aborted) {
          setError(message(e));
        }
      } finally {
        if (!signal.aborted) {
          setLoading(false);
        }
      }
    }

    void load();

    return () => controller.abort();
  }, [revision]);

  const chosen = selected
    .map(id =>
      entries.find(e => e.scenario.scenario_id === id),
    )
    .filter((e): e is Entry => !!e);

  const anchor = chosen[0]?.preview;

  function reason(e: Entry) {
    const p = e.preview;

    if (!p) {
      return e.error || 'Status simulasi tidak tersedia';
    }

    if (!p.latest_run) {
      return 'Belum ada hasil tersimpan';
    }

    if (p.latest_run.is_stale) {
      return 'Perlu simulasi ulang';
    }

    if (anchor && p.snapshot_id !== anchor.snapshot_id) {
      return 'Snapshot berbeda';
    }

    if (
      anchor &&
      p.latest_run.start_date !== anchor.latest_run?.start_date
    ) {
      return 'Tanggal mulai berbeda';
    }

    if (
      selected.length >= MAX_COMPARED_SCENARIOS &&
      !selected.includes(e.scenario.scenario_id)
    ) {
      return 'Maksimal 5 skenario';
    }

    return '';
  }

  function toggle(e: Entry) {
    const id = e.scenario.scenario_id;

    setResult(null);
    setError('');

    if (selected.includes(id)) {
      setSelected(old => old.filter(x => x !== id));
    } else if (!reason(e)) {
      setSelected(old => [...old, id]);
    }
  }

  const mixed =
    new Set(
      chosen.map(e =>
        JSON.stringify(
          e.preview?.latest_run?.replication ?? null,
        ),
      ),
    ).size > 1;

  async function compare() {
    setRunning(true);
    setError('');
    setResult(null);

    try {
      const runs: SimulationResult[] = await Promise.all(
        chosen.map(e =>
          getSimulationResult(e.scenario.scenario_id),
        ),
      );

      const ids = runs.map((r, i) => {
        if (
          !r.saved ||
          r.is_stale ||
          r.run_id === null ||
          r.run_id !== chosen[i].preview?.latest_run?.run_id ||
          r.snapshot_id !== anchor?.snapshot_id ||
          r.start_date !== anchor?.latest_run?.start_date
        ) {
          throw new Error(
            'Hasil simulasi berubah. Muat ulang daftar skenario.',
          );
        }

        return r.run_id;
      });

      const response = await compareScenarios({
        run_ids: ids,
      });

      setResult(response);
    } catch (e) {
      setError(message(e));
    } finally {
      setRunning(false);
    }
  }

  // Search by scenario name using word-prefix matching.
  // Decision situation is handled separately by the dropdown.
  const searchTerms = query
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean);

  const visible = entries.filter(e => {
    const nameWords = e.scenario.name
      .toLowerCase()
      .split(/[\s\-_]+/)
      .filter(Boolean);

    const matchesSearch = searchTerms.every(term =>
      nameWords.some(word => word.startsWith(term)),
    );

    const matchesSituation =
      !filter || e.scenario.situation === filter;

    return matchesSearch && matchesSituation;
  });

  return (
    <div className="eval-page">
      {/* Scenario selector */}
      <section className="module-panel eval-panel">
        <div className="eval-heading">
          <div>
            <h2>Pilih skenario</h2>
            <p>Bandingkan hingga 5 hasil simulasi tersimpan.</p>
          </div>

          <button
            className="button button-ghost"
            disabled={loading || running}
            onClick={() => setRevision(v => v + 1)}
          >
            Muat ulang
          </button>
        </div>

        <div className="eval-filters">
          <input
            aria-label="Cari skenario"
            placeholder="Cari nama skenario..."
            value={query}
            onChange={e => setQuery(e.target.value)}
          />

          <select
            aria-label="Situasi keputusan"
            value={filter}
            onChange={e => setFilter(e.target.value)}
          >
            <option value="">Semua situasi</option>

            {Array.from(
              new Set(entries.map(e => e.scenario.situation)),
            ).map(s => (
              <option key={s} value={s}>
                {label(s)}
              </option>
            ))}
          </select>
        </div>

        {loading ? (
          <p role="status">
            Memuat skenario dan status simulasi...
          </p>
        ) : (
          <div className="eval-list">
            {visible.length === 0 && (
              <p>Tidak ada skenario ditemukan.</p>
            )}

            {visible.map(e => {
              const checked = selected.includes(
                e.scenario.scenario_id,
              );

              const why = reason(e);
              const run = e.preview?.latest_run;

              return (
                <label
                  className={`eval-option ${
                    checked ? 'eval-selected' : ''
                  }`}
                  key={e.scenario.scenario_id}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={
                      running || (!checked && !!why)
                    }
                    onChange={() => toggle(e)}
                  />

                  <span>
                    <strong>{e.scenario.name}</strong>

                    <small>
                      {label(e.scenario.situation)}
                      {' · '}
                      Snapshot #{e.scenario.snapshot_id}
                      {' · '}
                      {sourceLabel(e.scenario.data_source)}
                    </small>

                    {run && (
                      <small>
                        {dateLabel(run.start_date)}
                        {' · '}
                        {run.replication
                          ? `Monte Carlo (${run.replication.runs})`
                          : 'Deterministik'}
                      </small>
                    )}

                    {why && !checked && (
                      <small className="eval-reason">
                        {why}
                      </small>
                    )}
                  </span>
                </label>
              );
            })}
          </div>
        )}
      </section>

      {/* Selected scenarios */}
      <section className="module-panel eval-panel">
        <div className="eval-heading">
          <h2>Skenario terpilih ({selected.length}/5)</h2>

          <button
            className="button button-ghost"
            disabled={running || !selected.length}
            onClick={() => {
              setSelected([]);
              setResult(null);
              setError('');
            }}
          >
            Hapus semua
          </button>
        </div>

        {chosen.length === 0 ? (
          <p>Belum ada skenario dipilih.</p>
        ) : (
          <>
            <div className="eval-baseline">
              Baseline snapshot #{anchor?.snapshot_id}
              {' · '}
              {sourceLabel(anchor?.data_source)}
              {' · '}
              {dateLabel(anchor?.latest_run?.start_date)}
            </div>

            {chosen.map((e, i) => (
              <div
                className="eval-chip"
                key={e.scenario.scenario_id}
              >
                <span>
                  S{i + 1} · {e.scenario.name}
                </span>

                <button
                  className="button button-ghost"
                  disabled={running}
                  aria-label={`Hapus ${e.scenario.name}`}
                  onClick={() => toggle(e)}
                >
                  ×
                </button>
              </div>
            ))}
          </>
        )}

        {mixed && !result && (
          <p className="eval-warning">
            Konfigurasi Monte Carlo berbeda. Nilai KPI
            mungkin tidak sebanding langsung.
          </p>
        )}

        <button
          className="button eval-compare"
          disabled={loading || running || !selected.length}
          onClick={() => void compare()}
        >
          {running
            ? 'Menghitung evaluasi...'
            : 'Bandingkan skenario'}
        </button>

        {error && (
          <p role="alert" className="eval-error">
            {error}
          </p>
        )}
      </section>

      {/* Evaluation result */}
      {result && (
        <section
          className="module-panel eval-panel eval-result"
          aria-live="polite"
        >
          <div className="eval-result-header">
            <h2>Hasil Evaluasi</h2>

            <div className="eval-result-meta">
              <span>{result.evaluations.length} skenario</span>
              <span>{sourceLabel(anchor?.data_source)}</span>
              <span>Snapshot #{anchor?.snapshot_id}</span>
              <span>
                Mulai {dateLabel(anchor?.latest_run?.start_date)}
              </span>
            </div>

            <span
              className={`eval-compatibility ${
                result.comparable
                  ? 'eval-compatible'
                  : 'eval-incompatible'
              }`}
            >
              {result.comparable
                ? 'Baseline dan tanggal mulai kompatibel'
                : 'Baseline atau tanggal mulai berbeda'}
            </span>
          </div>

          {mixed && (
            <p className="eval-warning">
              Konfigurasi Monte Carlo berbeda antar skenario.
              Interpretasikan hasil perbandingan dengan hati-hati.
            </p>
          )}

          {result.warnings
            .filter(w => !(
              mixed &&
              w.startsWith('Sebagian simulasi memakai replikasi')
            ))
            .filter(w => !(
              result.comparable &&
              result.ranking.some(
                r => r.run_id === result.best_run_id,
              ) &&
              w.startsWith(
                'Tidak ada skenario terpilih yang secara keseluruhan lebih baik',
              )
            ))
            .map((w, i) => (
              <p className="eval-warning" key={i}>
                {w}
              </p>
            ))}

          <ScenarioRanking result={result} />
          <KpiComparisonTable result={result} />
        </section>
      )}
    </div>
  );
}
