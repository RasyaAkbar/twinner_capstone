import type { ScenarioComparison } from './evaluationTypes';

export function ScenarioRanking({
  result,
}: {
  result: ScenarioComparison;
}) {
  const ranking = [...result.ranking].sort(
    (a, b) => a.rank - b.rank,
  );

  const best = ranking.find(
    item => item.run_id === result.best_run_id,
  );

  const scenarioCode = (runId: number) => {
    const index = result.evaluations.findIndex(
      item => item.run_id === runId,
    );

    return index >= 0 ? `S${index + 1}` : `Run #${runId}`;
  };

  if (!ranking.length) return null;

  return (
    <section className="eval-ranking">
      <h2>Ringkasan perbandingan</h2>

      {result.comparable && best && (
        <div className="eval-best-card">
          <small>Skenario dengan peringkat tertinggi</small>

          <h3>
            {scenarioCode(best.run_id)} · {best.scenario_name}
          </h3>

          <p>
            {best.improves_on_baseline
                ? 'Lebih baik dari kondisi awal secara keseluruhan.'
                : 'Belum lebih baik dari kondisi awal secara keseluruhan.'}
          </p>
        </div>
      )}

      {!result.comparable && (
        <p className="eval-warning">
          Baseline atau tanggal mulai berbeda.
          Peringkat tidak dapat dibandingkan secara langsung.
        </p>
      )}

      <div className="eval-ranking-scroll">
        <table className="eval-ranking-table">
          <thead>
            <tr>
              <th scope="col">Peringkat</th>
              <th scope="col">Skenario</th>
              <th scope="col">Membaik</th>
              <th scope="col">Tetap</th>
              <th scope="col">Memburuk</th>
            </tr>
          </thead>

          <tbody>
            {ranking.map(item => (
              <tr
                key={item.run_id}
                className={
                  result.comparable && item.is_best
                    ? 'eval-ranking-best'
                    : undefined
                }
              >
                <td>
                  {result.comparable ? item.rank : '—'}
                </td>

                <td>
                  <div className="eval-ranking-name">
                    <span className="eval-run-code">
                      {scenarioCode(item.run_id)}
                    </span>

                    <div>
                      <strong>{item.scenario_name}</strong>

                      {result.comparable && item.is_best && (
                        <small>Peringkat tertinggi</small>
                      )}
                    </div>
                  </div>
                </td>

                <td className={
                  item.better > 0
                    ? 'eval-kpi-better'
                    : undefined
                }>
                  {item.better}
                </td>

                <td>{item.same}</td>

                <td className={
                  item.worse > 0
                    ? 'eval-kpi-worse'
                    : undefined
                }>
                  {item.worse}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="eval-kpi-note">
        Peringkat ditentukan berdasarkan status, bobot, dan
        besarnya perubahan KPI pada skenario terpilih.
      </p>
    </section>
  );
}