import { jsPDF } from 'jspdf';
import autoTable from 'jspdf-autotable';
import type { ReportData } from './reportData';
import type { KpiResult } from '../simulasi/simulationTypes';
import { FIELD_LABELS, SITUATION_LABELS, VALUE_LABELS } from '../simulasi/situations';
import { formatDate, formatDateTime, formatSource, formatScore } from '../dss/scenario/format';

export type ExportMode = 'summary' | 'full';
const status = { better: 'Membaik', same: 'Tetap', worse: 'Memburuk' };
const num = (v: number | null) => v == null ? '-' : new Intl.NumberFormat('id-ID', { maximumFractionDigits: 3 }).format(v);
const text = (v: unknown) => String(v ?? '-').replace(/[−–—]/g, '-').replace(/…/g, '...').replace(/\u00a0/g, ' ');
function metric(v: number | null, k: KpiResult, delta = false) {
  if (v == null) return '-';
  const pct = k.unit === 'probability' || (k.unit === 'ratio' && k.key !== 'estimate_accuracy_ratio');
  const n = pct ? v * 100 : v;
  const magnitude = Math.abs(n) > 0 && Math.abs(n) < .001 ? '< 0,001' : num(Math.abs(n));
  return `${n < 0 ? '-' : delta && n > 0 ? '+' : ''}${magnitude}${pct ? delta ? ' pp' : '%' : k.unit === 'working_days' ? ' hari' : ''}`;
}

export function downloadReportPdf(data: ReportData, mode: ExportMode) {
  const { result: r, baseline, candidate, sweep } = data;
  const doc = new jsPDF({ orientation: 'portrait', unit: 'mm', format: 'a4' });
  const margin = 14, width = 182, bottom = 280;
  let y = 16;
  const ensure = (height: number) => { if (y + height > bottom) { doc.addPage(); y = 16; } };
  function paragraph(value: unknown, size = 10, bold = false) {
    doc.setFont('helvetica', bold ? 'bold' : 'normal');
    doc.setFontSize(size);
    doc.setTextColor(36, 40, 47);
    const lines: string[] = doc.splitTextToSize(text(value), width);
    const lineHeight = size * .42;
    for (const line of lines) { ensure(lineHeight); doc.text(line, margin, y); y += lineHeight; }
    y += 1.2;
  }
  function heading(value: string) { ensure(19); y += 2; paragraph(value, 12, true); }
  function table(head: string[], rows: (string | number)[][], kpi = false) {
    ensure(18);
    autoTable(doc, {
      startY: y, head: [head], body: rows.map(row => row.map(text)),
      margin: { top: 16, bottom: 17, left: margin, right: margin },
      theme: 'grid', showHead: 'everyPage', rowPageBreak: 'avoid',
      styles: { font: 'helvetica', fontSize: 9, cellPadding: 1.35, overflow: 'linebreak', textColor: [36,40,47], lineColor: [229,231,235], lineWidth: .15 },
      headStyles: { fillColor: [237,239,242], textColor: [36,40,47], fontStyle: 'bold' },
      alternateRowStyles: { fillColor: [247,248,250] },
      didParseCell: hook => {
        if (kpi && hook.section === 'body' && hook.column.index === 4) {
          if (hook.cell.raw === 'Membaik') hook.cell.styles.textColor = [21,128,61];
          if (hook.cell.raw === 'Memburuk') hook.cell.styles.textColor = [185,28,28];
        }
      },
    });
    y = (doc as jsPDF & { lastAutoTable: { finalY: number } }).lastAutoTable.finalY + 3;
  }
  function kpis(items: KpiResult[], current = false) {
    table(['Indikator', current ? 'Pilihan saat ini' : 'Kondisi awal', current ? 'Alternatif' : 'Skenario', 'Selisih', 'Status'], items.map(k => [`${k.label}\n${k.fr}${k.basis === 'median' ? k.key === 'on_time_probability' ? ' - Proporsi replikasi' : ' - Median' : ''}`, metric(k.baseline,k), metric(k.scenario,k), metric(k.delta,k,true), status[k.status]]), true);
  }
  const names = new Map<string,string>();
  baseline?.resources.forEach(x => names.set(x.resource_id,x.resource_name));
  baseline?.tasks.forEach(x => names.set(x.task_id,x.task_name));
  baseline?.projects.forEach(x => names.set(x.project_id,x.project_name));
  baseline?.roles.forEach(x => names.set(x.role_id,x.role_name));
  function parameter(v: unknown): string {
    if (v == null) return '-';
    if (Array.isArray(v)) return v.length ? v.map(parameter).join('\n') : '-';
    if (typeof v === 'object') {
      const obj = v as Record<string,unknown>;
      if (Object.keys(obj).length === 2 && typeof obj.start === 'string' && typeof obj.end === 'string') return `${formatDate(obj.start)} - ${formatDate(obj.end)}`;
      return Object.entries(obj).map(([k,val]) => `${FIELD_LABELS[k] ?? k.replace(/_/g,' ')}: ${parameter(val)}`).join('\n');
    }
    if (typeof v === 'string') {
      if (names.has(v)) return `${names.get(v)} (${v})`;
      if (/^\d{4}-\d{2}-\d{2}$/.test(v)) return formatDate(v);
      if (v in VALUE_LABELS) return VALUE_LABELS[v];
    }
    return typeof v === 'boolean' ? v ? 'Ya' : 'Tidak' : typeof v === 'number' ? num(v) : String(v);
  }
  doc.setFont('helvetica','normal'); doc.setFontSize(9); doc.setTextColor(83,97,112); doc.text('PuTI - Telkom University',margin,y);
  y += 4; doc.setDrawColor(200,16,46); doc.setLineWidth(.8); doc.line(margin,y,196,y); y += 7;
  paragraph('Laporan Hasil Simulasi',18,true); paragraph(r.scenario.name,13,true);
  paragraph(`${formatSource(r.data_source)} | Run #${r.run_id} | Snapshot #${r.snapshot_id}`,10);
  paragraph(`Hasil tersimpan: ${formatDateTime(r.created_at)} | Laporan ${mode === 'full' ? 'lengkap' : 'ringkas'}`,9);
  heading('1. Informasi skenario');
  table(['Informasi','Nilai'], [['Situasi keputusan',SITUATION_LABELS[r.scenario.situation]],['Periode simulasi',`${formatDate(r.start_date)} - ${formatDate(r.end_date)}`],['Metode',r.replication ? `Monte Carlo - ${r.replication.runs} replikasi - Seed ${r.replication.seed}` : 'Deterministik']]);
  heading('Parameter keputusan'); table(['Parameter','Nilai'],Object.entries(r.parameters).map(([k,v]) => [FIELD_LABELS[k] ?? k.replace(/_/g,' '),parameter(v)]));
  if (!baseline) paragraph('Nama referensi snapshot tidak tersedia; ID asli tetap ditampilkan.',9);
  heading('2. Dampak simulasi');
  // Compact impact summary: equal-width columns with explicit scope.
  ensure(27);
  autoTable(doc, {
    startY: y,
    head: [['Proyek terdampak', 'Task terdampak', 'Anggota terdampak', 'Task tidak terjadwal', 'Anggota overload (seluruh simulasi)']],
    body: [[r.summary.affected_projects, r.summary.affected_tasks, r.summary.affected_members, r.summary.unscheduled_tasks, r.summary.overloaded_members].map(text)],
    margin: { top: 16, bottom: 17, left: margin, right: margin },
    theme: 'grid', pageBreak: 'avoid', rowPageBreak: 'avoid',
    styles: { font: 'helvetica', fontSize: 9, cellPadding: 1.5, halign: 'center', valign: 'middle', cellWidth: width / 5, lineColor: [229,231,235], lineWidth: .15, textColor: [36,40,47] },
    headStyles: { fillColor: [237,239,242], textColor: [36,40,47], fontStyle: 'normal' },
    bodyStyles: { fontSize: 14, fontStyle: 'bold', fillColor: [247,248,250] },
  });
  y = (doc as jsPDF & { lastAutoTable: { finalY: number } }).lastAutoTable.finalY + 3;
  heading('Jadwal proyek terdampak (simulasi utama)');
  const projects = r.projects.filter(p => p.affected);
  if (projects.length) table(['Proyek','Selesai awal','Selesai skenario','Target skenario','Status target'],projects.map(p => [p.project_name,formatDate(p.baseline.completion),formatDate(p.scenario.completion),formatDate(p.scenario.target_launch_date),p.scenario.on_target == null ? '-' : p.scenario.on_target ? 'Tercapai' : 'Tidak tercapai'])); else paragraph('Tidak ada proyek terdampak.');
  heading('Beban anggota terdampak (simulasi utama)');
  const members = r.members.filter(m => m.affected);
  if (members.length) table(['Anggota','Puncak RLI awal','Puncak RLI skenario','Minggu overload awal','Minggu overload skenario'],members.map(m => [m.resource_name,num(m.baseline_peak_rli),num(m.scenario_peak_rli),m.baseline_overloaded_weeks,m.scenario_overloaded_weeks])); else paragraph('Tidak ada anggota terdampak.');
  heading('3. Evaluasi KPI'); paragraph(`${r.kpi_summary.better} Membaik | ${r.kpi_summary.same} Tetap | ${r.kpi_summary.worse} Memburuk`); kpis(r.kpis);
  paragraph('- Tidak tersedia. pp = poin persentase. Selisih dan status mengikuti backend, termasuk toleransi KPI. Pada Monte Carlo, median selisih tidak selalu sama dengan selisih median. Tanpa Monte Carlo, probabilitas tepat waktu menunjukkan 0% atau 100%.',9);
  heading('4. Rekomendasi keputusan'); paragraph(data.recommendationNote);
  if (candidate) {
    paragraph(candidate.label,11,true); paragraph(`Skor alternatif: ${formatScore(candidate.score)} | Peringkat: ${candidate.rank ?? '-'}`); paragraph(candidate.reason);
    if (candidate.replication) paragraph(`Monte Carlo alternatif: ${candidate.replication.runs} replikasi - Seed ${candidate.replication.seed}`);
    const all = candidate.vs_current;
    if (all.length) {
      heading('Dampak KPI dibandingkan pilihan saat ini');
      paragraph((['better','same','worse'] as const).map(k => `${all.filter(i => i.status === k).length} ${status[k]}`).join(' | '));
      const items = mode === 'full' ? all : all.filter(k => k.status !== 'same');
      if (items.length) kpis(items,true); else paragraph('Tidak ada KPI yang berubah status.');
      paragraph('KPI berstatus tetap dapat memiliki perubahan kecil dalam batas toleransi.',9);
    }
  }
  if (sweep?.truncated) paragraph(`Pencarian alternatif dibatasi; ${sweep.omitted_candidates} kandidat tidak disertakan.`,9);
  heading('5. Catatan simulasi');
  r.warnings.forEach(w => paragraph(`${w.run === 'baseline' ? 'Kondisi awal' : 'Skenario'}: ${w.message}`));
  r.notes.forEach(n => paragraph(n));
  if (!r.warnings.length && !r.notes.length) paragraph('Tidak ada catatan tambahan dari simulasi.');
  const pages = doc.getNumberOfPages();
  for (let i=1;i<=pages;i++) { doc.setPage(i); doc.setFont('helvetica','normal'); doc.setFontSize(8); doc.setTextColor(83,97,112); doc.text('Decision Support System',margin,289); doc.text(`${i} / ${pages}`,196,289,{align:'right'}); }
  const name = r.scenario.name.replace(/[^a-zA-Z0-9_-]+/g,'-').replace(/-+/g,'-').replace(/^-+|-+$/g,'').slice(0,80).replace(/-+$/g,'') || 'Skenario';
  doc.save(`Laporan_${name}_Run-${r.run_id}_${mode === 'full' ? 'Lengkap' : 'Ringkas'}.pdf`);
}
