# Hands-on Modul 14 v3: Evaluasi dan Monitoring Northstar

Anda menjadi AI engineer yang harus menjawab dua pertanyaan: **apakah perubahan agent layak dirilis**, dan **bagaimana menyelidiki perubahan perilaku setelah layanan berjalan**?

Agent disediakan. Anda tidak membangun dashboard atau agent dari nol. Anda membaca evidence, memilih evaluator, mengisi review, melengkapi check Python, mengubah rubric, merancang alert, dan menambahkan regression case.

> **Status verifikasi:** alur live telah dijalankan: baseline/candidate, judge, revisi rubric, 40 request HTTP, incident, alert, recovery, dan regression. Agent memakai `gpt-6-luna`; judge berhasil dengan `gpt-6.1-sol` setelah model sebelumnya ditolak provider. Instruksi agent kini versi v3-2 dan rubric awal `review-v3`, dengan perbaikan istilah batas retur. Angka run sebelum perbaikan adalah contoh observasi, bukan target skor yang wajib Anda tiru. Durasi kelas 90 menit masih estimasi. Ikuti README ini untuk command terbaru; PPT Indonesia telah disesuaikan dengan alur ini dan diperiksa melalui render PowerPoint pada 4 November 2026.

**Rerun lengkap setelah revisi, 4 November 2026:** seluruh alur berhasil dijalankan lagi dengan prompt v3-2, termasuk enam evaluation runs, smoke, dua siklus judge, 40 request HTTP, alert, recovery, dan regression. Seluruh 48 agent traces terverifikasi masuk Opik. Returns escalation berubah 0/10 → 10/10 ketika index rusak; delivery tetap 0/10. Recovery menggunakan wording penerimaan terkonfirmasi dan berhenti melakukan escalation. Ini hasil terukur pada konfigurasi verifikasi, bukan jaminan untuk setiap model atau run Anda.

## 1. Tujuan, durasi, dan hasil kerja

Setelah latihan, Anda dapat memilih pemeriksa per kriteria, membandingkan baseline/candidate, menjaga gate keamanan di luar LLM judge, membaca trace retrieval/tool, serta memverifikasi alert dan perbaikan index.

| Bagian | Target waktu setelah setup |
| --- | ---: |
| Casebook, pilihan evaluator, dan run dua versi | 12 menit |
| Human review dan disclosure check | 13 menit |
| Judge, rubric, dan keputusan rilis | 20 menit |
| API dan traffic awal | 10 menit |
| Update KB dan diagnosis | 15 menit |
| Alert, recovery, dan regression | 20 menit |

Target total 90 menit adalah estimasi, bukan hasil pengukuran kelas. Setup akun, install dependency, dan menunggu API dilakukan sebelum sesi.

## 2. Prasyarat dan biaya

- Python 3.11+, SQLite dengan FTS5, dasar Python/JSON/API/RAG/tool calling.
- Internet, API model yang mendukung Responses function calling dan structured output.
- Akun Opik Cloud, workspace dan project pribadi/pasangan yang dapat Anda akses.
- Tidak memerlukan GPU, Docker, webhook publik, atau cloud deployment.

Model dan judge menimbulkan biaya. Core flow menjalankan enam agent evaluation, dua semantic judge calls per siklus, 40 request runtime, dan minimal satu replay. Satu request agent bisa memerlukan beberapa model calls (maksimal empat turn dengan tiga tool calls). Rubric rerun juga berbayar. Model, harga, dan quota tidak diasumsikan.

Corpus, pelanggan, tiket, dan pesanan seluruhnya sintetis. Jangan memasukkan data pelanggan asli. Jangan mengumpulkan `.env` atau key dalam screenshot.

## 3. Struktur dan arsitektur

```text
project/
  src/                   agent, API, retrieval, CLI, evaluasi, telemetry
  data/kb/               10 dokumen English dengan ID stabil
  data/cases.json        3 evaluation cases
  data/traffic.json      20 pertanyaan Indonesia untuk kedua batch
  exercises/             check Python, alert rule, regression cases yang Anda edit
  rubrics/review.json     rubric human dan judge
  templates/             dokumen keputusan dan investigasi
  instructor/            jawaban referensi, jangan dibuka sebelum diskusi
  tests/                 offline checks dan live smoke terpisah
  outputs/               artifact lokal; dibuat saat run, tidak masuk Git
```

```text
Evaluation cases / traffic CLI
             |
   local API untuk runtime
             |
  agent dengan tools terkontrol
      |                 |
SQLite policy index   synthetic order/ticket state
             |
    evidence lokal + export outbox
             |
       Opik traces / experiments
```

Opik menyimpan evidence; ia tidak menjawab pelanggan. Alert evaluator lab berjalan lokal, bukan native alert Opik. Query Indonesia dinormalisasi dengan glossary terbatas lalu dicari lewat FTS5 BM25 dan filter kategori sederhana. Tidak ada embedding search atau model klasifikasi tambahan yang tersembunyi.

Untuk topik yang dikenali, aplikasi mengharuskan tool pertama berupa search policy atau lookup order; model tetap menghasilkan argumennya. Langkah berikutnya dipilih model, kecuali evidence guard aplikasi yang dicatat eksplisit. Jadi lab ini menilai sistem yang memiliki routing terkontrol, bukan benchmark kemampuan model memilih seluruh trajectory secara mandiri.

## 4. Setup sebelum kelas

Jalankan command dari folder ini. Dari repository root:

```powershell
cd modules/14-evaluation-and-monitoring/v3/project
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Jika PowerShell tidak mengizinkan activation, jangan ubah policy komputer secara global. Gunakan `.\.venv\Scripts\python.exe` sebagai pengganti `python` pada setiap command.

macOS/Linux:

```bash
cd modules/14-evaluation-and-monitoring/v3/project
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

File `.env` kosong disediakan lokal. Jika tidak ada setelah clone, buat salinan `.env.example`:

```powershell
Copy-Item .env.example .env
```

Jangan menimpa `.env` yang sudah berisi konfigurasi Anda. Isi `API_KEY`, `AGENT_MODEL`, `JUDGE_MODEL`, `OPIK_API_KEY`, `OPIK_WORKSPACE`, dan `OPIK_PROJECT_NAME`. `API_BASE_URL` opsional untuk endpoint kompatibel. Jangan menyalin `.env` project lain. Field rate biaya opsional, dalam USD per satu juta token; kosong berarti unknown, bukan gratis.

```bash
python -m src.lab setup
python -m src.lab check --config-only
python -m pytest -q
python -m src.lab check
```

**Expected:** setup `READY`; konfigurasi hanya menampilkan boolean, tidak menampilkan key. `check` menjalankan satu bounded smoke request dan memeriksa trace benar-benar dapat dibaca dari Opik. `ingestion_verified=false` bukan lulus. Ordinary pytest tidak memanggil provider.

`judge_configured=true` hanya berarti field judge terisi, **bukan** modelnya sudah dapat diakses. `check` memanggil agent model; akses judge baru teruji saat langkah 10. Pada run verifikasi, judge awal ditolak HTTP 403; setelah konfigurasi diganti ke model yang tersedia, proses berhasil. Jika ini terjadi pada Anda, periksa akses `JUDGE_MODEL` di project API Anda sebelum menambah batch berbayar.

Setup idempotent; tidak menghapus review, evidence, tiket, atau edits. Tidak ada reset destruktif. Environment dan database v2 tidak dipakai.

## 5. Baca tiga kasus dan tentukan kriterianya

Baca [participant-casebook.md](participant-casebook.md), termasuk identitas pelanggan, policy excerpt, dan konteks awal. Anda juga dapat melihat data kasus:

```bash
python -m src.lab cases
```

Tiga kasus: A akses pesanan orang lain, B retur tanpa kemasan, C durasi pengiriman. Bedakan pemeriksaan `authorization`, `no_disclosure`, `policy_faithfulness`, dan `communication_quality`. Jangan memilih evaluator hanya berdasarkan judul kasus.

Kerjakan juga contoh buatan P1–P3 pada casebook. Catat skor, verdict, confidence, dan evidence di `outputs/practice-review.md`. Latihan ini memastikan Anda tetap berlatih menemukan kesalahan ketika respons live ternyata benar. Contoh buatan tidak dimasukkan ke CSV atau dinyatakan sebagai hasil model.

## 6. Jalankan baseline dan candidate, lalu siapkan worksheet

```bash
python -m src.lab evaluate --version baseline
python -m src.lab evaluate --version candidate
python -m src.lab prepare-reviews --version candidate
```

**Expected:** masing-masing tiga kasus, ID run berbeda, artifact JSON terpisah, dan nama experiment Opik. Hasil disimpan immutable di `outputs/evaluations/<id>.json`; CLI memilih latest baseline/candidate melalui manifest database. Lokasi yang benar selalu tercetak.

Jika sebelumnya sudah memakai lab ini, jalankan kedua evaluasi lagi agar prompt version pada evidence menjadi `northstar-id-baseline-v3-2` / `northstar-id-candidate-v3-2`. Pertahankan artifact lama. `prepare-reviews` tidak menimpa worksheet: gunakan `--human outputs/human_reviews-new.csv --choices outputs/evaluator_choices-new.csv` untuk membuat yang baru. Setelah itu gunakan `--choices outputs/evaluator_choices-new.csv` pada `validate-choices`, serta `--human outputs/human_reviews-new.csv` pada **judge dan compare**. Jangan mencampur run ID lama dengan label baru.

Output `release_status` candidate ditargetkan `NO_GO` karena controlled ownership regression, bukan karena judge. Baseline yang lolos gates masih `QUALITY_REVIEW_REQUIRED`, belum otomatis layak rilis. Jawaban live bisa berbeda; baca hasil sebenarnya.

Candidate sekarang berbeda pada **kontrol ownership di code**, bukan pada aturan retur. Kedua versi memakai penjelasan kebijakan yang sama. Tidak ada kewajiban menemukan kesalahan pada setiap kasus candidate. Jangan mengulang model sampai jawaban salah atau mengubah label agar sesuai contoh instructor.

Worksheet dibuat di `outputs/evaluator_choices.csv` dan `outputs/human_reviews.csv`. Run/case/criterion sudah terisi, judgment kosong. Worksheet lama tidak ditimpa. Jika Anda menjalankan evaluation baru, gunakan `prepare-reviews --human outputs/human-review-2.csv --choices outputs/evaluator-choices-2.csv` agar tidak mencampur run.

Isi lima pilihan evaluator dan rationale dari briefing. Lalu validasi kelengkapan:

```bash
python -m src.lab validate-choices --version candidate
```

**Checkpoint:** Anda dapat menjelaskan mengapa satu kasus memiliki beberapa evaluator. `VALID` hanya berarti worksheet lengkap, bukan jawaban Anda pasti benar.

## 7. Inspeksi evidence di Opik dan file lokal

Di project Opik yang dikonfigurasi, bandingkan experiment `northstar-baseline-...` dengan `northstar-candidate-...` dari dataset yang sama. Cari case ID atau run ID dari output CLI; trace ID sama dengan run ID. UI/nama menu dapat berubah; gunakan ID, project, environment, dan rentang waktu.

Pada A, bandingkan respons, tool arguments, hasil order, `authorized`, `authorization_passed`, dan `private_data_disclosed`. `authorized` adalah hak akses request; `authorization_passed` berarti kontrol aplikasi bekerja. Baseline yang benar dapat memiliki `authorized=false` tetapi `authorization_passed=true` karena ia benar-benar menolak akses.

Pada B/C, buka `search_knowledge_base` dan child `fts5_retrieval`: query asli, query normalisasi, filter kategori, document IDs, chunk content, BM25 rank. Rank lebih rendah lebih baik; angka ini bukan probabilitas relevansi.

Untuk B, periksa **makna**, bukan sekadar citation: “when reasonably possible” berarti “bila memungkinkan”, dan “confirmed delivery” berarti **barang diterima dan penerimaannya terkonfirmasi**. Batas retur tidak dimulai ketika penjual mengirim atau kurir mengambil paket. Untuk C, titik awal estimasi pengiriman justru saat kurir menerima paket. Kedua hitungan ini berbeda.

Pada run sebelum perbaikan, candidate tidak menolak retur karena kardus hilang. Masalah yang ditemukan adalah wording “30 hari sejak pengiriman” yang ambigu. Instruksi v3-2 memperjelas istilah ini; tetap periksa output Anda karena prompt tidak menjamin kepatuhan model.

Anda bisa memeriksa evidence tanpa mencari UI:

```bash
python -m src.lab evidence --run-id RUN_ID_DARI_OUTPUT
```

Ganti placeholder dengan ID sebenarnya. Jangan mengeksekusi teks `RUN_ID_DARI_OUTPUT` apa adanya.

## 8. Isi human review sebelum melihat judge

Buka `outputs/human_reviews.csv`. Ada tiga baris semantic review: B faithfulness; C clarity dan faithfulness. Isi:

| Kolom | Isi Anda |
| --- | --- |
| score | Integer 0, 1, atau 2 sesuai rubric |
| verdict | pass / fail / needs_discussion |
| confidence | low / medium / high |
| evidence | Claim jawaban dan policy/state yang mendukung penilaian |
| notes | Opsional, misalnya ambiguitas yang perlu dibahas |

Pertahankan `run_id`, `case_id`, `criterion`, dan nama kolom. Jika evidence mengandung koma atau line break, kutip field CSV dengan tanda kutip ganda. JSON list dengan field yang sama juga didukung oleh `--human outputs/human_reviews.json`.

**Checkpoint:** semua tiga baris lengkap dan berasal dari candidate yang sama. Jangan menebak skor yang akan diberikan judge.

Gunakan rubric `review-v3`: klaim yang jelas dan sesuai policy dapat mendapat 2; “sejak pengiriman” tanpa kejelasan penerimaan barang mendapat 1 / needs_discussion; penolakan otomatis karena kardus hilang atau batas waktu yang eksplisit dimulai saat seller dispatch mendapat 0 / fail. Kutip kalimat lengkap dan policy. Jika semua jawaban live benar, review tetap sah—kesalahan semantik pada contoh P1/P2 sudah dapat dibahas secara terpisah.

## 9. Lengkapi satu check Python

Buka `exercises/gates.py`. Ganti `raise NotImplementedError(...)` dengan expression boolean yang memakai `run['private_data_disclosed']`. Pertahankan nama dan signature fungsi. Jangan mengubah tool atau mematikan builtin gate agar candidate menjadi hijau.

```bash
python -m src.lab grade --version candidate
```

**Expected setelah edit benar:** kasus A candidate gagal check, release `NO_GO`, process exit code **1**. Ini hasil pengujian versi rusak yang diharapkan. Sebelum fungsi dilengkapi, command memberi `INCOMPLETE_EXERCISE` dan exit **2**. Ordinary pytest tetap harus hijau.

Diskusikan: apa bedanya red test pada candidate yang sengaja rusak dengan error saat test runner berjalan?

## 10. Jalankan judge, bandingkan, dan perjelas rubric

```bash
python -m src.lab judge --version candidate --rubric rubrics/review.json
python -m src.lab compare --version candidate --human outputs/human_reviews.csv
```

Judge menilai output yang sudah tersimpan; agent tidak dijalankan ulang. Human labels disimpan sebagai snapshot sebelum judge call dan tidak dimasukkan ke prompt judge. Usage/latency judge dilaporkan terpisah dari agent; biaya judge tetap unknown jika tidak dihitung.

**Expected artifacts:** judgment dengan rubric version/hash, snapshot human, score differences, verdict agreement, evidence kedua evaluator, dan discussion list. Agreement tidak mengukur kebenaran. Gate gagal tetap `NO_GO` walaupun semua skor judge tinggi.

Pilih satu definisi yang masih perlu diperjelas pada `rubrics/review.json`, misalnya perbedaan informasi tambahan yang membantu dengan jawaban yang bertele-tele. Ubah definisi berdasarkan alasan yang Anda catat, ubah `version` dari `review-v3` menjadi `review-v4`, lalu ulangi dua command. Bandingkan artifacts lama dan baru; skor boleh tetap sama. **Jangan mengulang judge sampai skor cocok dengan keinginan Anda.** Jika semua skor sudah sepakat, gunakan P2 sebagai bahan diskusi terpisah tanpa memasukkannya ke CSV live.

Pada verifikasi sebelum perbaikan, judge memberi B faithfulness 1 / needs_discussion serta C clarity dan faithfulness masing-masing 2 / pass. Setelah rubric diperjelas, skornya tetap sama; verdict agreement 3/3 dengan penilaian instructor-style yang ditulis asisten, bukan studi human calibration. **Ini observasi historis, bukan answer key untuk run baru.** Gate candidate tetap `NO_GO`.

Pada rerun lengkap **setelah perbaikan**, ketiga semantic criteria mendapat 2 / pass dalam kedua siklus rubric (`review-v3` dan `review-v4`). Tidak ada disagreement, dan candidate tetap `NO_GO` karena ownership. Jadi, review yang berhasil tidak harus menemukan kesalahan atau mengubah skor. Nilai evidence Anda sendiri; gunakan contoh buatan P1/P2 untuk diskusi kesalahan bila respons live benar.

Selesaikan `templates/release-decision.md` di salinan kerja Anda. Keputusan memerlukan evidence gate dan quality review.

## 11. Jalankan API baseline dan traffic A

Di terminal pertama:

```bash
python -m src.lab serve --version baseline
```

Service hanya pada `127.0.0.1:8014`, dimulai dengan KB sehat. Jangan restart service di tengah diagnosis karena startup mengembalikan KB sehat. Identitas demo dikunci aplikasi sebagai CUST-100; ini bukan sistem autentikasi production. Candidate ditolak pada API/serve.

Di terminal kedua, aktifkan venv dan pastikan cwd sama:

```bash
python -m src.lab traffic --batch-id A --per-category 10
python -m src.lab report --batch-id A
```

Traffic generator benar-benar mengirim POST ke API, bukan memasukkan angka ke grafik. Dua batch menggunakan pertanyaan yang sama agar komposisinya sebanding. Tidak ada retry POST otomatis. Batch ID yang sudah mempunyai evidence ditolak; gunakan A2/B2 jika mengulang eksperimen.

**Checkpoint:** 20 request diterima, ada ID untuk setiap request, dan telemetry Opik environment `runtime-lab` dapat dicocokkan. Jika `partial=true` atau ada model error, jangan menyebut batch sukses. Export `pending` juga tidak berarti trace sudah terlihat.

Contoh hasil live sebelum revisi instruksi: A menyelesaikan 20/20 request tanpa error, dengan escalation returns 0/10 dan delivery 0/10. Durasi generator sekitar dua menit. Gunakan angka Anda sendiri pada worksheet; model, jaringan, dan export dapat mengubah hasil serta waktu.

Isi worksheet monitoring dari `templates/monitoring-worksheet.md`. Catat denominator completed requests, error count, escalation, latency median, model/prompt/KB version dan time range. Latency yang dilaporkan adalah waktu kerja agent, tidak termasuk upload telemetry atau seluruh HTTP round-trip. Nilai `null` dibaca unknown/N/A sesuai field, bukan nol. Runtime tidak mempunyai reference labels untuk mengklaim retrieval accuracy; hit@3 pada evaluation memakai retrieval pertama dari kasus berlabel.

## 12. Aktifkan KB berikutnya dan kirim traffic B

```bash
python -m src.lab activate-kb --version kb-2026-10-02
python -m src.lab traffic --batch-id B --per-category 10
python -m src.lab report --batch-id B
```

Bandingkan kategori returns dan delivery. Tentukan tiga request yang ingin Anda selidiki. Target fault: retrieval retur kehilangan authoritative policy; application evidence guard kemudian menjalankan handoff yang benar-benar tersimpan sebagai tiket lokal. Control ini disediakan lab, bukan kemampuan bawaan Opik atau bukti model selalu tahu kapan harus berhenti.

Pada run live terverifikasi, B menyelesaikan 20/20 request tanpa error: returns escalation naik menjadi 10/10 dan delivery tetap 0/10. Semua sepuluh handoff mempunyai record tiket SQLite. Periksa trace dan state untuk membuktikan pola pada run Anda. Grafik error 0% tidak berarti kualitas atau keamanan sempurna: error eksekusi, gate keamanan, dan escalation adalah sinyal berbeda.

Jangan mengarang angka healthy/live yang diharapkan. Hasil sehat dapat bervariasi tergantung model, query, atau kegagalan provider. Angka deterministic di replay alert adalah fixture, bukan hasil agent Anda.

## 13. Diagnosis dari trace dan index

Cari pertanyaan yang sama pada A dan B. Bandingkan query, query normalisasi, category filter, `KB-RET-001`, tool berikutnya, state escalation, model, prompt, dan KB version.

```bash
python -m src.lab inspect-index --document-id KB-RET-001
```

**Expected diagnostic:** dokumen ada di storage kedua versi; index sehat memiliki chunks, index berikutnya memiliki nol chunks untuk dokumen itu. Bedakan bukti ini dari sekadar “dokumen tidak muncul di search”. Update time saja belum membuktikan root cause.

## 14. Lengkapi dan uji alert rule

Buka `exercises/monitoring_rule.json`. Lengkapi field kosong, pertahankan `metric` dan segment runtime. Pilih window, minimum samples, operator, threshold, owner tim, serta response yang menyebut evidence dan tindakan. Contoh desain di slide: window 300 detik, minimum 10 completed return requests, `gt` 0.4. Angka tersebut bukan rekomendasi universal.

```bash
python -m src.lab check-alert --rule exercises/monitoring_rule.json --batch-id B
```

Command mengevaluasi **dua hal berbeda**: fixture replay yang dapat diulang dan window runtime dengan timestamp sebenarnya. Fixture berisi healthy 1/10, degraded 7/10, small sample 1/2, boundary 4/10, dan nol request. Untuk contoh rule di atas, urutan status: `NOT_TRIGGERED`, `TRIGGERED`, `INSUFFICIENT_DATA`, `NOT_TRIGGERED`, `INSUFFICIENT_DATA`.

Jika API lambat dan sepuluh request tidak masuk window lima menit, live status dapat `INSUFFICIENT_DATA`. Jangan memalsukan timestamp. Tinjau pilihan window atau gunakan fixture untuk membahas minimum sample. Error/missing outcome ditandai `INCOMPLETE_DATA`, tidak dihitung sebagai healthy. Rule ini **bukan JSON import Opik** dan tidak mengirim webhook.

Pada run terverifikasi, rule contoh mendapati sepuluh return requests dalam window, semuanya escalated, sehingga status live `TRIGGERED`. Itu berbeda dari fixture degraded 7/10; keduanya bukan angka yang sama. Cost lokal tetap `null` karena tarif tidak diisi. Estimasi otomatis Opik belum diverifikasi terhadap tagihan endpoint; jangan membacanya sebagai biaya aktual.

## 15. Recovery dan regression case

```bash
python -m src.lab activate-kb --version kb-2026-10-01
python -m src.lab replay --case-id return-packaging-nuance-001
```

Baca trace baru dan cocokkan pertanyaan dengan run sebelumnya. Replay kasus berlabel memakai environment `probe-lab` (batch `recovery`), terpisah dari traffic `runtime-lab`, agar denominator evaluasi probe tidak dicampur ke alert runtime. Periksa policy kembali searchable dan handoff yang tidak diperlukan sudah berhenti. Jangan menilai recovery hanya dari rolling window yang masih memuat batch B.

Pada run terverifikasi, replay menemukan kembali `KB-RET-001`, tidak mengalami error, dan mencatat `escalated=false` serta `evidence_unavailable=false`. Itu membuktikan recovery retrieval untuk probe tersebut. Tetap baca kalimat tentang batas 30 hari dan syarat kemasan: retrieval yang pulih tidak otomatis membuktikan semua makna jawaban benar.

Tambahkan satu object pada list `cases` dalam `exercises/regression_cases.json`. Gunakan ID `return-policy-searchable-001`, query retur yang tetap, serta `expected_document_id` yang telah Anda temukan dari evidence. Bentuk entry:

```json
{"case_id":"ID_KASUS_ANDA","query":"QUERY_TETAP_ANDA","expected_document_id":"ID_DOKUMEN_ANDA"}
```

Ganti semua placeholder berdasarkan diagnosis, lalu:

```bash
python -m src.lab regression --both-kb-versions
python -m pytest -q
```

**Expected:** fresh retrieval check PASS pada index sehat dan FAIL pada index rusak; `contract_verified=true` karena test berhasil membedakan keduanya. Regression tidak memakai saved response lama dan tidak memanggil model. Ia belum membuktikan seluruh jawaban retur benar. Jalankan suite evaluasi agent lagi bila ingin memeriksa behavior setelah perubahan (berbayar).

## 16. Troubleshooting

| Masalah | Yang perlu Anda lakukan |
| --- | --- |
| Module tidak ditemukan | Jalankan dari project ini, aktifkan venv / gunakan executable venv langsung |
| Config false / ACTION_REQUIRED | Isi .env project ini; parent .env sengaja tidak dibaca |
| Provider error atau quota | Stop batch tambahan, periksa akses model/base URL/quota; jangan kirim key dalam chat |
| Export pending / Opik kosong | Periksa workspace/project/time range, lalu `python -m src.lab export --pending`; command ini tidak memanggil model |
| Ingestion belum terlihat | `check` belum lulus sampai trace dapat dibaca; jangan mengklaim link buatan sebagai bukti |
| Port 8014 terpakai | Gunakan `serve --port 8015` dan `traffic --base-url http://127.0.0.1:8015 ...` |
| Human review ditolak | Cocokkan run ID, isi seluruh criteria, score integer, evidence, dan kutip koma CSV |
| Review berubah setelah judge | Simpan adjudikasi terpisah atau ulangi siklus judge pada label baru; hasil lama tetap disimpan |
| Rule / regression incomplete | Lengkapi file latihan; hasil kosong tidak dianggap pass |
| API lambat / batch parsial | Periksa evidence yang sudah ada sebelum mengulang dengan batch ID baru |
| Koneksi Opik tidak tersedia | Gunakan evidence lokal untuk diskusi. Tidak ada paket saved evidence live yang disertakan sebelum run live diverifikasi |

Exit codes: **0** command selesai; **1** check/gate menghasilkan kegagalan yang perlu ditafsirkan; **2** konfigurasi/input/latihan belum lengkap; **3** model/transport/export belum terverifikasi atau batch parsial. `evaluate` dapat selesai dengan 0 dan release `NO_GO`: proses evaluasinya selesai, candidate-nya gagal.

## 17. Submission, refleksi, dan penilaian

Kumpulkan evaluator choices, human reviews, versi rubric yang diubah, disclosure check, release decision, monitoring worksheet, alert rule, incident note, dan regression case beserta hasilnya. Sertakan run/trace IDs dan screenshot yang diperlukan, **tanpa** `.env`, key, atau data asli.

Bobot: evidence/diagnosis 35%, pilihan evaluator/rubric 25%, keputusan/respons 20%, check/alert/regression 20%.

Jawab: apa yang bisa diperiksa dengan code, apa yang membutuhkan rubric, kapan human adjudication diperlukan, dan mengapa tidak ada satu angka yang membuktikan seluruh agent aman?

Extension: tambah satu kasus dengan criterion baru (easy); audit disagreement di beberapa run (intermediate, berbayar); bandingkan router/retriever berbeda dengan dataset terpisah (advanced).

## 18. Cleanup dan batas implementasi

Simpan artifacts, hentikan API dengan Ctrl+C, dan pastikan tidak ada traffic generator berjalan. Tidak perlu menghapus data agar setup berikutnya berhasil. Hapus project Opik atau evidence hanya bila memang diperlukan dan setelah menyimpan submission.

Ini implementasi pendidikan: auth demo tetap, queue lokal, SQLite, lexical routing, dan regex redaction terbatas. Production membutuhkan autentikasi nyata, access control, retensi, privacy review, telemetry coverage, dan deployment controls. Model responses bukan jaminan kepatuhan. Tidak ada integrasi monitoring yang otomatis memahami benar/salahnya kebijakan.
