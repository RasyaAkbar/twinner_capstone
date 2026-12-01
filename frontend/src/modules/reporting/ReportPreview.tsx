import type { ReportData } from './reportData';
import type { KpiResult } from '../simulasi/simulationTypes';
import { FIELD_LABELS, SITUATION_LABELS, VALUE_LABELS } from '../simulasi/situations';
import { formatDate, formatDateTime, formatSource, formatScore } from '../dss/scenario/format';

const number = (v: number) => new Intl.NumberFormat('id-ID', { maximumFractionDigits: 3 }).format(v);
const status = { better: 'Membaik', same: 'Tetap', worse: 'Memburuk' };
function metric(v: number | null, k: KpiResult, delta = false) {
  if (v == null) return '—';
  const percent = k.unit === 'probability' || (k.unit === 'ratio' && k.key !== 'estimate_accuracy_ratio');
  const scaled = percent ? v * 100 : v;
  const suffix = percent ? (delta ? ' pp' : '%') : k.unit === 'working_days' ? ' hari' : '';
  const magnitude = Math.abs(scaled) > 0 && Math.abs(scaled) < .001 ? '< 0,001' : number(Math.abs(scaled));
  return `${v < 0 ? '−' : delta && v > 0 ? '+' : ''}${magnitude}${suffix}`;
}
function ParameterValue({ value, names }: { value: unknown; names: Map<string, string> }) {
  if (typeof value === 'string') {
    if (names.has(value)) return <>{names.get(value)} ({value})</>;
    if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return <>{formatDate(value)}</>;
    if (value in VALUE_LABELS) return <>{VALUE_LABELS[value]}</>;
  }
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    const range = value as Record<string, unknown>;
    if (Object.keys(range).length === 2 && typeof range.start === 'string' && typeof range.end === 'string') return <>{formatDate(range.start)} – {formatDate(range.end)}</>;
  }
  if (value == null) return <>—</>;
  if (Array.isArray(value)) return value.length ? <ul>{value.map((v,i) => <li key={i}><ParameterValue value={v} names={names}/></li>)}</ul> : <>—</>;
  if (typeof value === 'object') return <dl className="report-params">{Object.entries(value).map(([k,v]) => <div key={k}><dt>{FIELD_LABELS[k] ?? k.replace(/_/g,' ')}</dt><dd><ParameterValue value={v} names={names}/></dd></div>)}</dl>;
  return <>{typeof value === 'boolean' ? value ? 'Ya' : 'Tidak' : typeof value === 'number' ? number(value) : String(value)}</>;
}
function KpiTable({ items, current = false }: { items: KpiResult[]; current?: boolean }) {
  return <div className="report-table-wrap"><table className="report-table"><thead><tr><th>Indikator</th><th>{current ? 'Pilihan saat ini' : 'Kondisi awal'}</th><th>{current ? 'Alternatif' : 'Skenario'}</th><th>Selisih</th><th>Status</th></tr></thead><tbody>{items.map(k => <tr key={k.key}><th scope="row">{k.label}<small>{k.fr}{k.basis === 'median' ? k.key === 'on_time_probability' ? ' · Proporsi replikasi' : ' · Median' : ''}</small></th><td>{metric(k.baseline,k)}</td><td>{metric(k.scenario,k)}</td><td>{metric(k.delta,k,true)}</td><td className={`report-status-${k.status}`}>{status[k.status]}</td></tr>)}</tbody></table></div>;
}
export function ReportPreview({ data, exportMode }: { data: ReportData; exportMode: 'summary' | 'full' }) {
  const { result: r, candidate, sweep, baseline } = data;
  const names = new Map<string, string>();
  baseline?.resources.forEach(x => names.set(x.resource_id, x.resource_name));
  baseline?.tasks.forEach(x => names.set(x.task_id, x.task_name));
  baseline?.projects.forEach(x => names.set(x.project_id, x.project_name));
  baseline?.roles.forEach(x => names.set(x.role_id, x.role_name));
  const alternative = candidate?.vs_current ?? [];
  const changed = alternative.filter(k => k.status !== 'same');
  const projects = r.projects.filter(p => p.affected);
  const members = r.members.filter(m => m.affected);
  return <article className={`report-document report-print-${exportMode}`}>
    <header className="report-document-header"><div className="report-brand"><span>PuTI · Telkom University</span></div><h2>Laporan Hasil Simulasi</h2><h3>{r.scenario.name}</h3><p>{formatSource(r.data_source)} · Run #{r.run_id} · Snapshot #{r.snapshot_id}</p><p>Hasil tersimpan: {formatDateTime(r.created_at)}</p></header>
    <section><h3>1. Informasi skenario</h3><dl className="report-params"><div><dt>Situasi keputusan</dt><dd>{SITUATION_LABELS[r.scenario.situation]}</dd></div><div><dt>Periode simulasi</dt><dd>{formatDate(r.start_date)} – {formatDate(r.end_date)}</dd></div><div><dt>Metode</dt><dd>{r.replication ? `Monte Carlo · ${r.replication.runs} replikasi · Seed ${r.replication.seed}` : 'Deterministik'}</dd></div></dl><h4>Parameter keputusan</h4><ParameterValue value={r.parameters} names={names}/>{!baseline && <p className="report-note">Nama referensi snapshot tidak tersedia; ID asli tetap ditampilkan.</p>}</section>
    <section><h3>2. Dampak simulasi</h3><div className="report-stats">{[['Proyek terdampak',r.summary.affected_projects],['Task terdampak',r.summary.affected_tasks],['Anggota terdampak',r.summary.affected_members],['Task tidak terjadwal',r.summary.unscheduled_tasks],['Anggota overload (seluruh simulasi)',r.summary.overloaded_members]].map(([label,value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div><h4>Jadwal proyek terdampak (simulasi utama)</h4>{projects.length ? <div className="report-table-wrap"><table className="report-table"><thead><tr><th>Proyek</th><th>Selesai awal</th><th>Selesai skenario</th><th>Target skenario</th><th>Status target</th></tr></thead><tbody>{projects.map(p => <tr key={p.project_id}><th scope="row">{p.project_name}</th><td>{formatDate(p.baseline.completion)}</td><td>{formatDate(p.scenario.completion)}</td><td>{formatDate(p.scenario.target_launch_date)}</td><td>{p.scenario.on_target == null ? '—' : p.scenario.on_target ? 'Tercapai' : 'Tidak tercapai'}</td></tr>)}</tbody></table></div> : <p>Tidak ada proyek terdampak.</p>}<h4>Beban anggota terdampak (simulasi utama)</h4>{members.length ? <div className="report-table-wrap"><table className="report-table"><thead><tr><th>Anggota</th><th>Puncak RLI awal</th><th>Puncak RLI skenario</th><th>Minggu overload awal</th><th>Minggu overload skenario</th></tr></thead><tbody>{members.map(m => <tr key={m.resource_id}><th scope="row">{m.resource_name}</th><td>{m.baseline_peak_rli == null ? '—' : number(m.baseline_peak_rli)}</td><td>{m.scenario_peak_rli == null ? '—' : number(m.scenario_peak_rli)}</td><td>{m.baseline_overloaded_weeks}</td><td>{m.scenario_overloaded_weeks}</td></tr>)}</tbody></table></div> : <p>Tidak ada anggota terdampak.</p>}</section>
    <section><h3>3. Evaluasi KPI</h3><div className="report-kpi-counts">{(['better','same','worse'] as const).map(k => <span key={k} className={`report-status-${k}`}>{r.kpi_summary[k]} {status[k]}</span>)}</div><KpiTable items={r.kpis}/><p className="report-note">— Tidak tersedia · pp = poin persentase. Selisih dan status mengikuti hasil backend, termasuk toleransi KPI. Pada Monte Carlo, median selisih tidak selalu sama dengan selisih median. Tanpa Monte Carlo, probabilitas tepat waktu menunjukkan hasil 0% atau 100%.</p></section>
    <section><h3>4. Rekomendasi keputusan</h3><p>{data.recommendationNote}</p>{candidate && <div className="report-recommendation"><h4>{candidate.label}</h4><p>Skor alternatif: {formatScore(candidate.score)} · Peringkat: {candidate.rank ?? '—'}</p><p>{candidate.reason}</p>{candidate.replication && <p>Monte Carlo alternatif: {candidate.replication.runs} replikasi · Seed {candidate.replication.seed}</p>}{candidate.vs_current.length > 0 && <><h4>Dampak KPI dibandingkan pilihan saat ini</h4><div className="report-kpi-counts">{(['better','same','worse'] as const).map(k => <span key={k} className={`report-status-${k}`}>{alternative.filter(item => item.status === k).length} {status[k]}</span>)}</div><div className="report-alternative-summary">{changed.length > 0 ? <KpiTable items={changed} current/> : <p>Tidak ada KPI yang berubah status.</p>}</div><div className="report-alternative-print-full"><KpiTable items={alternative} current/></div><p className="report-note">KPI berstatus tetap dapat memiliki perubahan kecil dalam batas toleransi.</p>{alternative.some(k => k.status === 'same') && <details><summary>Lihat seluruh KPI alternatif</summary><KpiTable items={alternative} current/></details>}</>}</div>}{sweep?.truncated && <p className="report-note">Pencarian alternatif dibatasi; {sweep.omitted_candidates} kandidat tidak disertakan.</p>}</section>
    <section><h3>5. Catatan simulasi</h3>{r.warnings.length > 0 && <ul>{r.warnings.map((w,i) => <li key={i}>{w.run === 'baseline' ? 'Kondisi awal' : 'Skenario'}: {w.message}</li>)}</ul>}{r.notes.length > 0 && <ul>{r.notes.map((n,i) => <li key={i}>{n}</li>)}</ul>}{!r.warnings.length && !r.notes.length && <p>Tidak ada catatan tambahan dari simulasi.</p>}</section>
    <footer>Decision Support System — Ringkasan berdasarkan hasil simulasi tersimpan.</footer>
  </article>;
}
