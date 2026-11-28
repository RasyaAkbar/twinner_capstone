# DSS kondisi saat ini: diagnosis baseline dan rekomendasi per masalah

Layar **Rekomendasi › Kondisi saat ini** menjawab pertanyaan "apa yang sudah bermasalah pada rencana sekarang, dan apa yang sebaiknya dilakukan?" untuk baseline snapshot terbaru, tanpa skenario (UC-07, FR-07, FR-08). DSS per skenario ([DSS_SWEEP.md](DSS_SWEEP.md)) mengulang keputusan dalam skenario yang sudah disimulasikan; mode ini tidak punya situasi keputusan, jadi yang menentukan tindakan apa yang dicoba adalah masalah yang ditemukan di baseline. DSS mendukung keputusan, tidak menggantikannya: "Tanpa tindakan" selalu ikut dinilai dan diberi peringkat.

```text
impor snapshot ─► dss_baseline_review (pending) ─► job latar belakang ─► running ─► done / failed / cancelled
POST /baseline-dss ┘                                 │
                                                     ├─ diagnose          simulasi baseline, cari masalah
                                                     ├─ build_candidates  kandidat pengalihan per masalah
                                                     ├─ run_review        simulasi setiap kandidat
                                                     ├─ rank_review       empat kriteria, peringkat per masalah
                                                     ├─ replicate         Monte Carlo kandidat teratas (opsional)
                                                     └─ explain           alasan per kandidat
GET /api/v1/baseline-dss ◄── dss_baseline_problem, dss_baseline_candidate
```

## Struktur modul

Kedua mode DSS ada di `backend/app/modules/dss/`. Berkas DSS per skenario tidak diubah; mode ini ada di subfolder sendiri:

| Lokasi | Mode | Dokumentasi |
| --- | --- | --- |
| `dss/sweep_*.py`, `dss/models.py`, `dss/router.py`, `dss/service.py`, `dss/schemas.py` | Per skenario: sweep lever keputusan, API `/api/v1/dss` | [DSS_SWEEP.md](DSS_SWEEP.md) |
| `dss/baseline/` | Kondisi saat ini (dokumen ini), API `/api/v1/baseline-dss` | - |

| Bagian | Berkas (`backend/app/modules/dss/baseline/`) |
| --- | --- |
| Diagnosis masalah | `diagnosis.py` |
| Kandidat per masalah | `candidates.py` |
| Menyimulasikan kandidat | `runner.py` (`simulate_actions`: respons di atas salinan baseline, tanpa aturan situasi) |
| Penilaian dan peringkat | `scoring.py` (memakai `Criterion`, `ScoringWeights`, `kpi_effect_scores` dari `dss/sweep_scoring.py`) |
| Alasan | `reasons.py` |
| Tabel `twinner.dss_baseline_review`, `dss_baseline_problem`, `dss_baseline_candidate` | `models.py`, migrasi `0026` |
| Penyimpanan dan job latar belakang | `store.py`, `job.py`, pemicu di `simulasi/router.py` (impor snapshot) |
| API | `router.py`, `service.py`, `schemas.py` |

Semua langkah kecuali penyimpanan, job, dan API tidak menyentuh basis data, jadi dites tanpa PostgreSQL. Mesin simulasi tidak diubah: kandidat memakai respons `ReassignTasks` yang sudah ada (SCRUM-63).

## Diagnosis

Baseline disimulasikan sekali dengan tanggal mulai bawaan mesin (hari kerja pertama setelah realisasi terakhir di snapshot) sampai hari kerja terakhirnya, lalu KPI modul Evaluasi dibaca:

| Masalah | Syarat | Task di balik masalah |
| --- | --- | --- |
| `project_delay` | Schedule Variance proyek aktif > 0, atau proyek tidak dapat diluncurkan karena ada task tidak terjadwal | task proyek itu yang selesai sesudah target atau tidak terjadwal |
| `member_overload` | RLI mingguan anggota > threshold Overload Flag pada paling sedikit satu minggu | task yang dikerjakan anggota itu pada minggu berbeban berlebih, yang menyentuh paling banyak minggu itu lebih dulu |

- Urutan: keterlambatan proyek menurut prioritas proyek, lalu beban berlebih dari yang paling berat (jumlah minggu, lalu RLI tertinggi). Paling banyak `DSS_BASELINE_MAX_PROBLEMS` (bawaan 10) masalah diberi kandidat; sisanya dihitung di `omitted_problems`.
- Beban berlebih ditandai `sustained` bila minggu berturut-turutnya mencapai minimum SOI (`soi_min_weeks`).
- Tanpa masalah sama sekali, review `done` dengan `no_action_needed = true`.

### Penyebab keterlambatan

Untuk proyek yang terlambat, diagnosis menelusuri rangkaian task yang menentukan tanggal selesainya: dari task terlambat yang selesai paling akhir, mundur ke pendahulu yang selesai paling akhir (`chain`). Task di rangkaian itu "tertahan" bila mulainya menunggu pemiliknya (mulai sesudah siap dikerjakan) atau berjalan lebih lambat dari effort-nya. Penyebabnya (`cause`):

| Penyebab | Arti | Kandidat |
| --- | --- | --- |
| `workload` | Ada task yang tertahan anggotanya | pengalihan task yang tertahan (`bottlenecks`) |
| `dependency_chain` | Rangkaian berjalan tanpa jeda; terlambat karena panjangnya | tidak ada: memindahkan task tidak mempercepatnya (satu task satu pemilik), jadi `no_lever` menjelaskan rangkaiannya dan penambahan hari yang dibutuhkan |
| `unscheduled` | Ada task tanpa anggota yang memegang perannya | pengalihan task yang tidak terjadwal |

Contoh `dependency_chain` (data sintetis seed 9): Portal Rekrutmen Dosen terlambat 1 hari kerja karena TSK-0083 → TSK-0084 → TSK-0085 → TSK-0086 → TSK-0087 berjalan berurutan tanpa jeda; tidak ada pengalihan yang disarankan, pilihannya menggeser target ke 9 Des 2026 atau mengurangi task di rangkaian itu.

### Penambahan hari

Untuk proyek yang terlambat dan dapat diluncurkan, diagnosis menghitung `extra_days` (keterlambatannya dalam hari kerja) dan `new_target` (target digeser sebanyak itu). Setiap kandidat juga membawa `extra_days` yang masih dibutuhkan bila kandidat itu dijalankan. Penambahan hari sengaja **tidak** menjadi kandidat yang diberi peringkat: menggeser target selalu "memperbaiki" Schedule Variance di atas kertas, sehingga ia akan selalu menang bila ikut dinilai. Penambahan hari ditampilkan sebagai fakta di samping pengalihan, dan keputusannya tetap pada pengguna.

## Kandidat

Setiap masalah mendapat daftar kandidatnya sendiri. Posisi 0 selalu "Tanpa tindakan" (baseline apa adanya, pembanding kandidat lain).

| Masalah | Kandidat | Mulai |
| --- | --- | --- |
| `project_delay` | task terlambat dikelompokkan menurut pemiliknya di simulasi baseline dan perannya; satu kandidat per kelompok per calon pengambil | tanggal mulai simulasi |
| `member_overload` | satu task per kandidat, satu kandidat per task per calon pengambil | awal minggu berbeban berlebih pertama yang disentuh task itu |

- Calon pengambil memegang peran task (utama, atau sekunder bila cross-role capable), sudah bergabung, belum keluar tim, dan masih mengerjakan proyek task pada tanggal mulai pengalihan, sama dengan syarat `ReassignTasks`. Peran utama diurutkan lebih dulu supaya tidak terpotong batas.
- Calon yang tidak hadir pada setiap hari kerja periode masalah ditampilkan sekali per masalah sebagai dikecualikan beserta alasannya, dan tidak disimulasikan.
- Pengalihan satu task untuk beban berlebih supaya rekomendasinya kecil dan mudah dijalankan: RLI mingguan dihitung dari jumlah task, jadi satu task sudah menurunkannya.
- Paling banyak `DSS_MAX_CANDIDATES` (bawaan 50, termasuk "Tanpa tindakan") per masalah; sisanya di `omitted_candidates`. Bila tidak ada yang dapat dialihkan, `no_lever` berisi alasannya.

## Simulasi

Setiap kandidat disimulasikan deterministik pada salinan dunia baseline dengan responsnya saja (`simulate_actions`), lalu KPI-nya dibandingkan dengan baseline (`vs_baseline`, `kpi_items`) sampai hari kerja terakhir keduanya. Respons yang sama di dua masalah disimulasikan sekali. Kandidat yang gagal dicatat `failed` dan review berlanjut.

Replikasi Monte Carlo hanya untuk kandidat teratas setiap masalah (`TOP_REPLICATED` = 1) dan hanya bila `DSS_BASELINE_REPLICATIONS` > 0 (bawaan 0), karena satu review mencakup banyak masalah sekaligus.

## Penilaian

Kriteria, bobot (`DSS_WEIGHT_*`), dan rumusnya sama dengan DSS per skenario supaya kedua mode dapat dibandingkan; acuannya baseline, dan peringkat dihitung per masalah:

| Kriteria | Nilai |
| --- | --- |
| `role_match` | peran utama = 1, peran sekunder (cross-role capable) = 0.5, lainnya 0 |
| `available_capacity` | rata-rata bagian hari kerja yang kosong di baseline, sejak pengalihan sampai task yang dialihkan selesai |
| `current_work` | perubahan minggu berbeban berlebih, RLI mingguan tertinggi, dan keterlambatan task milik pengambil dibandingkan baseline, min-max di antara kandidat |
| `kpi_effect` | rata-rata (a) perbaikan KPI portofolio terhadap baseline (`kpi_effect_scores`) dan (b) KPI masalahnya sendiri, min-max di antara kandidat: Schedule Variance proyek itu, atau jumlah minggu berbeban berlebih anggota itu |

- Bagian (b) perlu karena KPI portofolio dapat tidak berubah walau masalahnya teratasi, misalnya Schedule Variance portofolio hanya proyek paling terlambat.
- "Tanpa tindakan" hanya dinilai pada `kpi_effect`. Bila total sama, `kpi_effect` yang lebih besar didahulukan, lalu "Tanpa tindakan".
- Kandidat yang **memperburuk masalahnya sendiri** (`worsens_problem`, misalnya pengambil sedang cuti sehingga proyek makin terlambat) selalu di bawah "Tanpa tindakan", walau totalnya lebih besar karena kriteria anggotanya, dan alasannya menyebut "Tidak disarankan".
- `no_suitable_candidate`: tidak ada kandidat yang memperbaiki masalahnya sendiri (`improves_problem`) dan totalnya lebih besar dari "Tanpa tindakan". Kandidat yang hanya memperbaiki indikator lain tidak pernah disarankan; di layar ditandai "Tidak membantu". `recommended_candidate_id` adalah kandidat teratas bila ada yang sesuai.
- `resolved`: masalah hilang bila kandidat dijalankan.

## Alasan

Alasan dibaca pengambil keputusan, jadi ditulis sesingkat mungkin dalam bahasa sehari-hari: paling banyak lima baris pendek, satu gagasan per baris (dipisah baris baru; layar menampilkannya sebagai daftar dengan baris pertama tebal), tanpa istilah teknis seperti RLI, KPI, atau baseline. Urutannya: apa yang terjadi pada masalahnya (termasuk penambahan hari yang masih dibutuhkan), siapa yang mengambil task (peran dan waktu luang dalam satu baris), risiko untuk pekerjaannya sendiri (hanya bila task miliknya mundur atau ia jadi kelebihan beban), lalu indikator lain. Kandidat yang memperburuk masalah diawali "Tidak disarankan". Rentang tanggal ada di rincian kandidat, bukan di alasan. Kalimatnya disusun di `reasons.py` dengan bantuan `wording.py`. Contoh (data sintetis seed 42):

> - **Beban Yoga Pratama kembali normal.**
> - Sari Puspitasari: peran utama System Analyst, luang 2,9 dari 5 hari kerja.
> - Pekerjaan Sari sendiri tetap aman.
> - Indikator lain: 1 membaik, 2 memburuk.

## Job latar belakang dan penyimpanan

- Impor snapshot yang disimpan (bukan `dry_run`) membuat review `pending` (respons impor berisi `dss_review_id`) dan menyerahkannya ke penjadwal review; kegagalan membuat review tidak menggagalkan impor. `POST /api/v1/baseline-dss` membuat review baru untuk snapshot terbaru.
- Penjadwal review terpisah dari penjadwal sweep per skenario, dengan batas yang sama (`DSS_MAX_CONCURRENT_SWEEPS` per proses). Job memperbarui `completed_candidates` dan `updated_at` setiap kandidat.
- Review baru menggantikan review sebelumnya: review lama berhenti pada kandidat berikutnya dengan status `cancelled`.
- Review `pending`/`running` tanpa kemajuan lebih dari `DSS_SWEEP_STALE_MINUTES` ditutup `failed` saat dibaca, sehingga dapat dijalankan ulang.
- Review terhapus bersama snapshot-nya; masalah bersama review-nya; kandidat bersama masalahnya.

## API

Semua endpoint memakai izin `baseline:read`, sama dengan DSS per skenario.

| Method | Path (`/api/v1/baseline-dss`) | Isi |
| --- | --- | --- |
| GET | `` | Review terakhir: status, kemajuan, `is_stale` (review untuk snapshot yang bukan terbaru), bobot, dan masalah beserta kandidatnya menurut peringkat lalu yang dikecualikan atau gagal |
| GET | `/candidates/{candidate_id}` | Rincian kandidat: respons, fakta kriteria, `vs_baseline`, replikasi |
| POST | `` | Jalankan ulang untuk snapshot terbaru (202); 409 bila masih berjalan |

404 dengan `detail.type = no_snapshot` bila belum ada snapshot, dan `no_review` bila belum ada review.

## Pengaturan

| Env | Bawaan | Arti |
| --- | --- | --- |
| `DSS_BASELINE_MAX_PROBLEMS` | 10 | Masalah yang diberi kandidat per review |
| `DSS_BASELINE_REPLICATIONS` | 0 | Replikasi Monte Carlo kandidat teratas setiap masalah (0 = deterministik) |
| `DSS_MAX_CANDIDATES` | 50 | Kandidat per masalah, termasuk "Tanpa tindakan" (sama dengan per skenario) |
| `DSS_MAX_CONCURRENT_SWEEPS`, `DSS_SWEEP_STALE_MINUTES`, `DSS_WEIGHT_*` | | Sama dengan DSS per skenario |

## Asumsi untuk ditinjau stakeholder

| Topik | Asumsi |
| --- | --- |
| Masalah yang dicari | Hanya keterlambatan proyek dan beban berlebih (UC-07: overload, delay, missed launch target) |
| Penambahan hari | Fakta di samping pengalihan, bukan kandidat yang diberi peringkat |
| Beban berlebih | Satu task per kandidat; kombinasi beberapa pengalihan belum dicoba |
| Keterlambatan proyek | Hanya task yang selesai sesudah target yang dialihkan; task pendahulunya yang tepat waktu tidak |
| Memperburuk masalah | Selalu di bawah "Tanpa tindakan" |
| Monte Carlo | Bawaan mati; bila dinyalakan hanya kandidat teratas setiap masalah |

## Waktu proses

Dataset sintetis seed 42 (136 task, 13 anggota) di laptop pengembang: 6 masalah (semuanya beban berlebih pada minggu pertama simulasi), 38 kandidat layak. Diagnosis dan simulasi deterministik semua kandidat sekitar 1 detik; replikasi 500 kali untuk 5 kandidat teratas menambah sekitar 28 detik.

## Tes

```powershell
# Tanpa basis data: diagnosis, kandidat, simulasi, penilaian, alasan, replikasi
.\.venv\Scripts\python.exe -m pytest tests/test_dss_baseline_review.py -v
# Alur API terhadap PostgreSQL (TEST_DATABASE_URL, lihat README): impor snapshot sampai rekomendasi
.\.venv\Scripts\python.exe -m pytest tests/test_dss_baseline_api.py -m db -v
```

Angka di tes tanpa basis data dihitung manual dari baseline kecil yang dijelaskan di docstring berkas tesnya.
