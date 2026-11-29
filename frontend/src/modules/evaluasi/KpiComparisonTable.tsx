import type { KpiEvaluationItem, KpiPoint, ScenarioComparison } from './evaluationTypes';

const groups = [
  { label: 'Jadwal', keys: ['schedule_variance', 'on_time_probability', 'cascade_delay_impact'] },
  { label: 'Beban kerja', keys: ['resource_load_index', 'overload_flags', 'workload_balance_index', 'sustained_overload_indicator'] },
  { label: 'Efisiensi', keys: ['estimate_accuracy_ratio', 'rework_rate', 'blocked_ratio', 'reallocated_ratio'] },
];
function format(value: number | null, kpi: KpiEvaluationItem, delta = false) {
  if (value === null) return '—';
  const percent = kpi.unit === 'probability' || (kpi.unit === 'ratio' && kpi.key !== 'estimate_accuracy_ratio');
  const digits = percent || kpi.unit === 'working_days' ? 2 : kpi.unit === 'count' ? 0 : 3;
  const scaled = percent ? value * 100 : value;
  const number = new Intl.NumberFormat('id-ID', { maximumFractionDigits: digits, minimumFractionDigits: kpi.key === 'estimate_accuracy_ratio' ? 3 : 0 });
  const suffix = percent ? (delta ? ' pp' : '%') : kpi.unit === 'working_days' ? ' hari' : '';
  const magnitude = number.format(Math.abs(scaled));
  if (delta && value !== 0 && Math.abs(scaled) < 0.5 * 10 ** -digits) return `${value > 0 ? '↑' : '↓'} < ${number.format(10 ** -digits)}${suffix}`;
  return `${delta ? value > 0 ? '↑ ' : value < 0 ? '↓ ' : '' : value < 0 ? '−' : ''}${magnitude}${suffix}`;
}

const statusLabels: Record<KpiPoint['status'], string> = { better: 'Membaik', same: 'Tetap', worse: 'Memburuk' };
export function KpiComparisonTable({ result }: { result: ScenarioComparison }) {
  const evaluations = result.evaluations;
  const definitions = new Map<string, KpiEvaluationItem>();
  evaluations.forEach(e => e.kpis.forEach(k => definitions.set(k.key, k)));
  const known = new Set(groups.flatMap(g => g.keys));
  const sections = [...groups, { label: 'Indikator lainnya', keys: [...definitions.keys()].filter(k => !known.has(k)) }];
  const mixedBasis = new Set(evaluations.map(e => e.replication !== null)).size > 1;
  return <div className="eval-kpi">
    <h2>Perbandingan KPI</h2>
    <p>Nilai dan status setiap skenario dibandingkan dengan kondisi awalnya.</p>
    {mixedBasis && <p className="eval-warning">Nilai utama mencampur hasil deterministik dan Monte Carlo. Interpretasikan perbandingan dengan hati-hati.</p>}
    <div className="eval-run-key" aria-label="Daftar skenario">
      {evaluations.map((e,i) => <div className="eval-run-key-item" key={e.run_id}><span className="eval-run-code">S{i+1}</span><div><strong>{result.ranking.find(r => r.run_id === e.run_id)?.scenario_name ?? `Run #${e.run_id}`}</strong><small>Run #{e.run_id} · {e.replication ? `Monte Carlo (${e.replication.runs}) · Seed ${e.replication.seed}` : 'Deterministik'}</small></div></div>)}
    </div>
    <div className="eval-kpi-legend"><span className="eval-kpi-better">● Membaik</span><span className="eval-kpi-worse">● Memburuk</span><span>Netral: tetap / dalam toleransi</span><span>— Tidak tersedia · pp = poin persentase</span></div>
    <div className="eval-kpi-scroll" tabIndex={0} role="region" aria-label="Tabel perbandingan KPI">
      <table className="eval-kpi-table" style={{ minWidth: 360 + evaluations.length * 145 }}>
        <colgroup><col style={{width: 230}}/><col style={{width: 130}}/>{evaluations.map(e => <col key={e.run_id}/>)}</colgroup>
        <thead><tr><th scope="col">Indikator</th><th scope="col">Kondisi awal</th>{evaluations.map((e,i) => <th scope="col" key={e.run_id}>S{i+1}</th>)}</tr></thead>
        <tbody>{sections.map(group => {
          const keys = group.keys.filter(k => definitions.has(k));
          if (!keys.length) return null;
          return keys.map((key, index) => {
            const definition = definitions.get(key)!;
            const items = evaluations.map(e => e.kpis.find(k => k.key === key));
            const common = result.comparable && items.every(k => k && k.baseline === items[0]?.baseline && k.basis === items[0]?.basis);
            return <KpiRow key={key} group={index === 0 ? group.label : undefined} definition={definition} items={items} common={common} />;
          });
        })}</tbody>
      </table>
    </div>
    <p className="eval-kpi-note">Tanpa Monte Carlo, On-Time Launch Probability menunjukkan hasil tepat waktu (100%) atau tidak (0%), bukan estimasi probabilitas dari replikasi. Status tetap mengikuti toleransi dan arah KPI dari backend.</p>
  </div>;
}
function KpiRow({ group, definition, items, common }: { group?: string; definition: KpiEvaluationItem; items: (KpiEvaluationItem | undefined)[]; common: boolean }) {
  return <>
    {group && <tr className="eval-kpi-group"><th colSpan={items.length + 2} scope="colgroup">{group}</th></tr>}
    <tr><th scope="row"><details className="eval-kpi-info"><summary>{definition.label}<span aria-hidden="true">ⓘ</span></summary><small>{definition.fr} · {definition.direction === 'lower' ? 'Lebih rendah lebih baik' : definition.direction === 'higher' ? 'Lebih tinggi lebih baik' : `Mendekati ${definition.target === null ? 'target' : format(definition.target, definition)}`}</small><p>{definition.definition}</p><p>{definition.formula}</p><small>Toleransi: {format(definition.tolerance, definition)}</small></details></th>
      <td className="eval-kpi-base">{common ? format(items[0]?.baseline ?? null, definition) : <small>Per simulasi</small>}</td>
      {items.map((k,i) => <td key={i} className={k ? `eval-kpi-cell eval-cell-${k.status}` : 'eval-kpi-cell'}>{k ? <><strong>{format(k.scenario, k)}</strong>{!common && <small>Kondisi awal: {format(k.baseline, k)}</small>}{(k.delta !== 0 && k.delta !== null || k.status !== 'same') && <small className={`eval-kpi-${k.status}`}>{k.delta !== null && k.delta !== 0 ? `${format(k.delta, k, true)}${k.status === 'same' ? '' : ' · '}` : ''}{k.status !== 'same' ? statusLabels[k.status] : ''}</small>}{k.basis === 'median' && k.key === 'on_time_probability' && <small>Proporsi replikasi</small>}</> : '—'}</td>)}
    </tr>
  </>;
}
