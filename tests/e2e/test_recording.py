"""E2E rekaman: GET/POST /ticket-recording dan GET /ticket-recording/download/{filename}."""
import os, sys
import httpx

B = os.environ.get("BASE", "http://api-users-qc-rec:8008")
c = httpx.Client(base_url=B, timeout=30, trust_env=False)
fails = []
def check(n, cond, i=""):
    print(("PASS " if cond else "FAIL ") + n + ("" if cond else f" -> {i}"))
    if not cond: fails.append(n)

check("POST tanpa token -> 401", c.post("/ticket-recording/A1").status_code == 401)
tok = c.post("/auth/login", json={"nip": "22050660", "password": os.environ["E2E_ADMIN_PASSWORD"]}).json()["access_token"]
H = {"Authorization": "Bearer " + tok}

r = c.post("/ticket-recording/A1", headers=H); b = r.json()
check("A1 -> 200, total 4, 3 ok 1 gagal", r.status_code == 200 and b["total"] == 4 and b["succeeded"] == 3 and b["failed"] == 1, b)
names = sorted(x["wav_path"] for x in b["recordings"] if x["ok"])
check("nama: T1.wav, T2_1.wav, T2_2.wav di /data/tmp", names == ["/data/tmp/T1.wav", "/data/tmp/T2_1.wav", "/data/tmp/T2_2.wav"], names)
bad = [x for x in b["recordings"] if not x["ok"]]
check("T3 scp_failed, T4 (file_path NULL) tidak ikut", len(bad) == 1 and bad[0]["tiket_id"] == "T3" and bad[0]["error"] == "scp_failed", bad)
r = c.post("/ticket-recording/A1", headers=H)
check("idempotent: panggilan kedua tetap 3 ok", r.status_code == 200 and r.json()["succeeded"] == 3, r.text)
r = c.post("/ticket-recording/Z", headers=H);    check("semua gagal -> 502", r.status_code == 502, r.status_code)
r = c.post("/ticket-recording/NONE", headers=H); check("id tak ada -> 404", r.status_code == 404, r.status_code)
r = c.post("/ticket-recording/BIG", headers=H);  check("21 rekaman -> 413", r.status_code == 413, r.status_code)
r = c.get("/ticket-recording", params={"id": "A1"}); check("GET ?id=A1 -> 200 total 4", r.status_code == 200 and r.json()["total"] == 4, r.text)
check("GET tanpa id -> 422", c.get("/ticket-recording").status_code == 422)

D = "/ticket-recording/download/"
check("download tanpa token -> 401", c.get(D + "T1.wav").status_code == 401)
r = c.get(D + "T2_1.wav", headers=H)
check("download 200 audio/wav RIFF", r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF", (r.status_code, r.headers))
check("Content-Disposition attachment", r.headers.get("content-disposition") == 'attachment; filename="T2_1.wav"', r.headers.get("content-disposition"))
check("Cache-Control no-store", "no-store" in r.headers.get("cache-control", ""), r.headers)
r = c.get(D + "T1.wav", headers={**H, "Range": "bytes=0-3"})
check("Range -> 206 RIFF", r.status_code == 206 and r.content == b"RIFF", (r.status_code, r.content[:8]))
check("tidak ada -> 404", c.get(D + "TIDAKADA.wav", headers=H).status_code == 404)
for bad_name in ["..%2F..%2Fetc%2Fpasswd", "%2E%2E%2Fx.wav", ".hidden.wav", "secret.txt", "link.wav", "dir.wav", "a%22b.wav"]:
    r = c.get(D + bad_name, headers=H)
    check(f"ditolak: {bad_name} -> 404", r.status_code == 404 and b"root:" not in r.content, (r.status_code, r.content[:80]))

print("\nSEMUA LULUS" if not fails else f"\n{len(fails)} GAGAL: {fails}")
sys.exit(1 if fails else 0)
