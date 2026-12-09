# Lembar Kerja — API, Traffic, Monitoring, dan Judge Opik

Isi dengan project dan evidence sendiri. Salin ke outputs/ui-evaluation.md tanpa menimpa worksheet lama. Jangan sertakan key.

## API dan instrumentation

- Nama peserta / workspace / project:
- Model agent / versi prompt:
- Swagger pertama: run/trace ID dan NOT_INSTRUMENTED:
- Swagger setelah instrumentation: run/trace ID dan receipt VERIFIED:
- Fungsi yang menghasilkan root / tool span / model span:
- Kebijakan yang masuk ke model:
- Screenshot Swagger sebelum/sesudah, root tree, dan input/output model:

## Traffic dan monitoring

| Evidence | Monitoring | Judge |
| --- | --- | --- |
| Manifest path / burst ID | | |
| Attempted / completed / failed / unknown | | |
| Telemetry verified / trace readable | | |
| HTTP latency dan agent latency, beserta sumber | | |
| Pengamatan volume, error, token | | |
| Screenshot list dengan filter burst / dashboard | | |

- Rentang waktu dashboard dan traffic lain yang tercakup:
- Satu request lambat dan span yang menjelaskan waktunya:

## Judge otomatis

- Nama metric: northstar_clarity_ui
- Model judge / file prompt yang disimpan:
- Scope, filter module14-v4 AND judge-ready, sampling, cap:
- Bukti Enabled sebelum traffic kedua:
- Smoke: manifest / trace ID / native score dan reason:
- Laporan verifikasi burst judge:
- Attempted / scored / missing / invalid / unverified / agent_failed / unknown:
- Usage/latency/cost judge, sumbernya atau unknown:

## Tiga penilaian independen

Baca respons lokal sebelum membuka skor AI. Judge otomatis mungkin sudah berjalan. Jangan mengganti label awal setelah membaca feedback.

| Run / trace ID | File review human | Skor human dan alasan awal | Kutipan respons | Skor AI dan reason setelah review | Agreement/disagreement dan penjelasan |
| --- | --- | --- | --- | --- | --- |
| | | | | | |
| | | | | | |
| | | | | | |

- Saya belum melihat feedback AI ketika menyimpan tiga label: ya/tidak (jelaskan).
- Hasil perlu tinjauan manusia? Mengapa?
- Mengapa clarity tidak membuktikan kebenaran atau izin akses?
- Jika layanan gagal, evidence yang masih tersedia dan checkpoint yang belum terbukti:

## Akhir sesi

- [ ] Rule Disabled, screenshot disimpan.
- [ ] Server dihentikan dengan Ctrl+C.
- [ ] Instrumentation, run/receipt, dua manifest, laporan verifikasi, tiga review, prompt, dan screenshot dikumpulkan tanpa secret.
- Memakai reference instrumentation: tidak/ya (jelaskan).
- Screenshot instruktur/outage yang dipakai sebagai contoh, bukan evidence live sendiri:
