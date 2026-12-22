# E2E tests

```bash
tests/e2e/run.sh
# opsional: uji kontrak dengan modul asli App B (folder bersama read-only, uid lain)
APPB_MODULE=/path/ke/telemarketing-qc-api/api/audio_playback.py tests/e2e/run.sh
```

Butuh Docker (image `postgres:16.4` dan akses pip/apt lewat `http_proxy`/`https_proxy` bila ada).
`run.sh` membangun image dari `Dockerfile`, menyalakan Postgres sementara dan dua instance app,
menjalankan semua suite, lalu membersihkan semuanya. Exit code ≠ 0 bila ada suite gagal.

| File | Isi |
|---|---|
| `test_main.py` | Auth, CORS, perbaikan SAST, seed sekali, `/admin/reseed`; fase 2 setelah restart |
| `test_seed_fallback.py` | Seed jalur non-Postgres (SQLite) dan jumlah baris Postgres |
| `test_recording.py` | `GET`/`POST /ticket-recording`, `GET /ticket-recording/download/{filename}` (termasuk penolakan path berbahaya) |
| `test_appb_contract.py` | (opsional) kontrak App B ↔ App C lewat folder bersama |
| `fake_scp.sh` | `scp` palsu (salin dari `/remote`); ffmpeg tetap asli |
| `sql/` | Skema + data uji |

Belum teruji di sini: server rekaman asli (SSH/format `.gsm` produksi) dan database produksi.
