#!/usr/bin/env bash
# E2E api-users-qc: membangun image, menyalakan Postgres sementara + aplikasi di Docker,
# lalu menjalankan semua suite. scp ke server rekaman diganti fake_scp.sh (ffmpeg asli).
#   tests/e2e/run.sh                      # semua suite
#   APPB_MODULE=/path/ke/audio_playback.py tests/e2e/run.sh   # + kontrak App B (opsional)
# Butuh: docker (jalankan dari checkout dengan izin berkas normal: tests/e2e dibaca uid lain). Proxy: http_proxy/https_proxy otomatis diteruskan ke build.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"
ID="aqce$$"; NET="$ID-net"; PG="$ID-pg"; IMG="api-users-qc:e2e-$$"; TIMG="$IMG-test"
W="$(mktemp -d "${TMPDIR:-/tmp}/aqc-e2e.XXXXXX")"; chmod 755 "$W"
FAILED=0
cleanup() {
  docker rm -f "$ID-main" "$ID-rec" "$PG" >/dev/null 2>&1
  docker network rm "$NET" >/dev/null 2>&1
  # berkas hasil app dimiliki uid 101: hapus lewat container sebelum image dihapus
  docker run --rm -u 0 -v "$W:/w" "$IMG" rm -rf /w/out /w/remote /w/b >/dev/null 2>&1
  rm -rf "$W" 2>/dev/null
  docker rmi "$IMG" "$TIMG" >/dev/null 2>&1
}
trap cleanup EXIT
# Password seed (lihat app/seed.py) wajib dari env, tidak disimpan di repo:
#   E2E_ADMIN_PASSWORD=... E2E_USER_PASSWORD=... tests/e2e/run.sh
: "${E2E_ADMIN_PASSWORD:?isi E2E_ADMIN_PASSWORD (password awal admin 22050660)}"
: "${E2E_USER_PASSWORD:?isi E2E_USER_PASSWORD (password awal user 21050659)}"
export E2E_ADMIN_PASSWORD E2E_USER_PASSWORD
E2E_NEW_PASSWORD="$(head -c 18 /dev/urandom | base64 | tr -d '=+/')"   # password uji acak, sama di fase 1 dan 2
export E2E_NEW_PASSWORD
CREDENV=(-e E2E_ADMIN_PASSWORD -e E2E_USER_PASSWORD -e E2E_NEW_PASSWORD)
TESTENV=(-e E2E_ALLOWED_ORIGIN=http://10.158.32.26:3000 -e E2E_BLOCKED_ORIGIN=http://evil.example)   # tanpa nilai: diteruskan dari env, tidak muncul di daftar proses
step() { echo; echo "=== $* ==="; }
run_suite() { "$@" || FAILED=1; }

HP="${http_proxy:-${https_proxy:-}}"; SP="${https_proxy:-$HP}"
BARGS=(); [ -n "$HP" ] && BARGS+=(--build-arg "http_proxy=$HP" --build-arg "https_proxy=$SP")
step "build image"
docker build -q "${BARGS[@]}" -t "$IMG" "$ROOT" >/dev/null || { echo "build gagal"; exit 1; }
printf 'FROM %s\nUSER root\nRUN pip install -q httpx==0.28.1 requests\nUSER appuser\n' "$IMG" | docker build -q "${BARGS[@]}" -t "$TIMG" - >/dev/null || { echo "build image tes gagal"; exit 1; }

step "siapkan Postgres + data"
docker network create "$NET" >/dev/null
docker run -d --rm --name "$PG" --network "$NET" -e POSTGRES_PASSWORD=test postgres:16.4 >/dev/null
for _ in $(seq 40); do docker exec "$PG" pg_isready -U postgres -h localhost >/dev/null 2>&1 && break; sleep 1; done; sleep 2
for db in qc_main qc_rec; do docker exec "$PG" createdb -U postgres "$db"; done
docker exec -i "$PG" psql -U postgres -d qc_main -q -v ON_ERROR_STOP=1 < "$HERE/sql/main.sql"
docker exec -i "$PG" psql -U postgres -d qc_rec  -q -v ON_ERROR_STOP=1 < "$HERE/sql/recording.sql"

mkdir -p "$W/remote/rec" "$W/out"; chmod 777 "$W/remote" "$W/remote/rec" "$W/out"
echo key > "$W/key"; chmod 644 "$W/key"
docker run --rm -v "$W/remote:/remote" "$IMG" sh -c 'for n in a1 b1 b2; do ffmpeg -y -loglevel error -f lavfi -i sine=frequency=440:duration=2 -ar 8000 -ac 1 -c:a libgsm -f gsm /remote/rec/$n.gsm; done'

DBURL() { echo "postgresql+psycopg2://postgres:test@$PG:5432/$1"; }
CORS="http://10.158.32.9:3000,http://localhost:3000,http://10.158.32.26:3000"
MAINENV=(-e JWT_SECRET=e2e-secret -e "DATABASE_URL=$(DBURL qc_main)" -e "CORS_ORIGINS=$CORS" -e ADMIN_NIPS=22050660)
RECENV=(-e JWT_SECRET=e2e-secret -e "DATABASE_URL=$(DBURL qc_rec)" -e ADMIN_NIPS=22050660
        -e RECORDING_REMOTE_HOST=rec.test -e RECORDING_REMOTE_USER=svc -e RECORDING_SSH_KEY=/k/id)

docker run -d --name "$ID-main" --network "$NET" --network-alias api-users-qc "${MAINENV[@]}" "$IMG" >/dev/null
docker run -d --name "$ID-rec" --network "$NET" --network-alias api-users-qc-rec "${RECENV[@]}" \
  -v "$HERE/fake_scp.sh:/usr/local/bin/scp:ro" -v "$W/remote:/remote:ro" -v "$W/key:/k/id:ro" -v "$W/out:/data/tmp" "$IMG" >/dev/null
sleep 9
# umpan untuk uji penolakan download (symlink, folder, dotfile, bukan .wav)
docker exec -u 0 "$ID-rec" sh -c 'cd /data/tmp && ln -sf /etc/passwd link.wav && mkdir -p dir.wav && echo x > .hidden.wav && echo x > secret.txt'

T() { docker run --rm --network "$NET" -v "$HERE:/t:ro" "$@"; }

step "suite utama, fase 1"
run_suite T "${MAINENV[@]}" "${CREDENV[@]}" "${TESTENV[@]}" -e BASE=http://api-users-qc:8008 "$TIMG" python /t/test_main.py 1
step "restart app, fase 2"
docker restart "$ID-main" >/dev/null; sleep 9
run_suite T "${MAINENV[@]}" "${CREDENV[@]}" "${TESTENV[@]}" -e BASE=http://api-users-qc:8008 "$TIMG" python /t/test_main.py 2
step "seed fallback (sqlite) + jumlah baris Postgres"
run_suite docker run --rm --network "$NET" "${MAINENV[@]}" -e PYTHONPATH=/app -w /app -v "$HERE:/t:ro" "$IMG" python /t/test_seed_fallback.py
step "rekaman: GET/POST /ticket-recording + download"
run_suite T "${CREDENV[@]}" -e BASE=http://api-users-qc-rec:8008 "$TIMG" python /t/test_recording.py

if [ -n "${APPB_MODULE:-}" ] && [ -f "$APPB_MODULE" ]; then
  step "kontrak App B (modul asli), folder bersama read-only, uid lain"
  mkdir -p "$W/b"; cp "$APPB_MODULE" "$W/b/audio_playback.py"; cp "$HERE/test_appb_contract.py" "$W/b/"; chmod -R a+rX "$W/b"
  run_suite docker run --rm --network "$NET" -u 12345 -v "$W/out:/data/tmp:ro" -v "$W/b:/b:ro" -w /b \
    -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/b -e NO_PROXY="*" -e no_proxy="*" \
    -e AUDIO_RECORDING_API_BASE_URL=http://api-users-qc-rec:8008 -e AUDIO_RECORDING_API_NIP=22050660 \
    -e AUDIO_RECORDING_API_PASSWORD="$E2E_ADMIN_PASSWORD" -e AUDIO_PLAYBACK_DIR=/data/tmp "$TIMG" python /b/test_appb_contract.py
else
  echo; echo "(lewati kontrak App B: set APPB_MODULE=/path/ke/audio_playback.py untuk menjalankannya)"
fi

echo; [ "$FAILED" = 0 ] && echo "E2E: SEMUA SUITE LULUS" || echo "E2E: ADA SUITE GAGAL"
exit "$FAILED"
