"""E2E utama api-users-qc (auth, CORS, SAST, seed, reseed). Argumen fase: 1 = awal, 2 = setelah restart."""
import os, secrets, sys, time, uuid
from datetime import datetime, timedelta, timezone
import httpx
import jwt
from sqlalchemy import create_engine, text
from passlib.context import CryptContext

PHASE = sys.argv[1] if len(sys.argv) > 1 else "1"
db = create_engine(os.environ["DATABASE_URL"])
bc = CryptContext(schemes=["bcrypt"])

# Path yang dipakai berulang.
LOGIN = "/auth/login"
HEALTH = "/health"
HISTORY = "/tickets-history"
DAILY = "/tickets-daily"
QC_LOGS = "/qc-result-logs"
LOGOUT = "/auth/logout"
RESEED = "/admin/reseed"
REFRESH = "/api/refresh"
BASE = os.environ["BASE"]
SECRET = os.environ["JWT_SECRET"]
# Origin CORS uji dari env (run.sh): ALLOWED termasuk di CORS_ORIGINS app, BLOCKED tidak.
ALLOWED, BLOCKED = os.environ["E2E_ALLOWED_ORIGIN"], [os.environ["E2E_BLOCKED_ORIGIN"], "https://dashboard-vctx.bankmega.local"]
# Password seed dari env (harus sama dengan password awal di app/seed.py); tidak disimpan di repo.
NIP, PWD = "22050660", os.environ["E2E_ADMIN_PASSWORD"]   # NIP di ADMIN_NIPS
USER_NIP, USER_PWD = "21050659", os.environ["E2E_USER_PASSWORD"]
# NEW_PWD harus sama di fase 1 dan 2 (proses terpisah): dibuat acak sekali oleh run.sh. WRONG_PWD cukup acak per proses.
NEW_PWD, WRONG_PWD = os.environ["E2E_NEW_PASSWORD"], secrets.token_urlsafe(12)
c = httpx.Client(base_url=BASE, timeout=20, trust_env=False)
fails = []

def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {info}"))
    if not cond: fails.append(name)

def bearer(t): return {"Authorization": f"Bearer {t}"}
def login(nip, pwd): return c.post(LOGIN, json={"nip": nip, "password": pwd})

if PHASE == "2":  # setelah app di-restart
    check("restart: password yang diganti TETAP berlaku", login(USER_NIP, NEW_PWD).status_code == 200)
    check("restart: password seed lama TIDAK berlaku", login(USER_NIP, USER_PWD).status_code == 401)
    with db.connect() as cn:
        nm = cn.execute(text("select name from dashboard.users_qc where nip=:n"), {"n": USER_NIP}).scalar()
        cnt = cn.execute(text("select count(*) from dashboard.users_qc")).scalar()
    check("restart: nama yang diubah tetap", nm == "NAMA DIUBAH", nm)
    check("restart: user yang dihapus dikembalikan, total 15", cnt == 15, cnt)
    print(f"\n{'SEMUA LULUS' if not fails else str(len(fails)) + ' GAGAL: ' + str(fails)}"); sys.exit(1 if fails else 0)

# health / docs / openapi
check("GET /health 200", c.get(HEALTH).status_code == 200)
check("GET /docs 200", c.get("/docs").status_code == 200)
spec = c.get("/openapi.json").json()
descs = [p.get("description") for path in (DAILY, HISTORY, QC_LOGS)
         for p in spec["paths"][path]["get"]["parameters"] if p["name"] == "page"]
check("openapi: deskripsi 'page' tetap sama di 3 endpoint", descs == ["Nomor halaman (1-based)"] * 3, descs)
check("openapi: endpoint lama masih ada", all(p in spec["paths"] for p in
      [LOGIN, LOGOUT, "/me", RESEED, "/tickets", "/tickets/{tiket_id}",
       REFRESH, QC_LOGS]), list(spec["paths"]))
check("openapi: /qc-result-logs/download (n8n) sudah hilang", "/qc-result-logs/download" not in spec["paths"])
check("GET /qc-result-logs/download -> 404", c.get("/qc-result-logs/download?nama_file=x.xlsx").status_code == 404)

# auth
r = c.post(LOGIN, json={"nip": NIP, "password": WRONG_PWD})
check("login password salah -> 401", r.status_code == 401, r.status_code)
r = c.post(LOGIN, json={"nip": NIP, "password": PWD})
check("login benar -> 200", r.status_code == 200, r.text)
tok = r.json()["access_token"]
r = c.get("/me", headers=bearer(tok))
check("/me dengan token -> 200", r.status_code == 200 and r.json()["nip"] == NIP, r.text)
check("/me tanpa token -> 401", c.get("/me").status_code == 401)
now = datetime.now(timezone.utc)
expired = jwt.encode({"sub": NIP, "jti": str(uuid.uuid4()), "iat": now - timedelta(hours=2),
                      "exp": now - timedelta(hours=1)}, SECRET, algorithm="HS256")
check("/me token kedaluwarsa -> 401 (exp divalidasi PyJWT; exp_ts memang tak perlu)",
      c.get("/me", headers=bearer(expired)).status_code == 401)
forged = jwt.encode({"sub": NIP, "jti": "x", "exp": now + timedelta(hours=1)}, "bukan-secret", algorithm="HS256")
check("/me token secret salah -> 401", c.get("/me", headers=bearer(forged)).status_code == 401)
r = c.post(LOGOUT, headers=bearer(tok))
check("logout -> 200", r.status_code == 200, r.text)
check("/me setelah logout -> 401", c.get("/me", headers=bearer(tok)).status_code == 401)

# CORS (dari env CORS_ORIGINS)
def preflight(origin):
    return c.options("/me", headers={"Origin": origin, "Access-Control-Request-Method": "GET",
                                     "Access-Control-Request-Headers": "authorization"})
r = preflight(ALLOWED)
check(f"CORS preflight {ALLOWED} diizinkan", r.status_code == 200 and
      r.headers.get("access-control-allow-origin") == ALLOWED and
      r.headers.get("access-control-allow-credentials") == "true", (r.status_code, dict(r.headers)))
r = c.get(HEALTH, headers={"Origin": ALLOWED})
check("CORS simple request echo origin", r.headers.get("access-control-allow-origin") == ALLOWED)
for o in BLOCKED:
    r = preflight(o)
    check(f"CORS preflight {o} ditolak", r.status_code == 400 and
          "access-control-allow-origin" not in r.headers, (r.status_code, dict(r.headers)))

# tickets
for u in ["/tickets-daily?limit=2", "/tickets-daily?load_date=" + (datetime.now() - timedelta(days=1)).strftime("%F"),
          "/tickets-daily?campaign=camp1", HISTORY, "/tickets-history?q=ID1", "/tickets?id=ID1",
          "/tickets/T1"]:
    r = c.get(u)
    check(f"GET {u} -> 200", r.status_code == 200, (r.status_code, r.text[:200]))
check("tickets-daily default (kemarin WIB) total 120", c.get(DAILY).json()["total"] == 120)
check("api/refresh sukses", c.post(REFRESH).json().get("status") == "success")

# /admin/reseed: auth
check("reseed tanpa token -> 401", c.post(RESEED).status_code == 401)
utok = login(USER_NIP, USER_PWD).json()["access_token"]
check("reseed user biasa -> 403", c.post(RESEED, headers=bearer(utok)).status_code == 403)
check("reseed token palsu -> 401", c.post(RESEED, headers=bearer(forged)).status_code == 401)
atok = login(NIP, PWD).json()["access_token"]
r = c.post(RESEED, headers=bearer(atok))
check("reseed admin -> 200, inserted 0 (semua sudah ada)", r.status_code == 200 and r.json()["inserted"] == 0, r.text)

# seed sekali: perubahan di DB tidak ditimpa
with db.begin() as cn:
    cn.execute(text("update dashboard.users_qc set password_hash=:h, name='NAMA DIUBAH' where nip=:n"),
               {"h": bc.hash(NEW_PWD), "n": USER_NIP})
    cn.execute(text("delete from dashboard.users_qc where nip='16043189'"))
r = c.post(RESEED, headers=bearer(atok))
check("reseed: hanya user yang hilang diinsert (1)", r.status_code == 200 and r.json()["inserted"] == 1, r.text)
check("reseed: password yang diganti tidak ditimpa", login(USER_NIP, NEW_PWD).status_code == 200)
check("reseed: password seed lama tidak berlaku lagi", login(USER_NIP, USER_PWD).status_code == 401)
with db.begin() as cn:  # hapus lagi untuk diuji di fase restart
    cn.execute(text("delete from dashboard.users_qc where nip='16043189'"))

print(f"\n{'SEMUA LULUS' if not fails else str(len(fails)) + ' GAGAL: ' + str(fails)}"); sys.exit(1 if fails else 0)

# health / docs / openapi
check("GET /health 200", c.get(HEALTH).status_code == 200)
check("GET /docs 200", c.get("/docs").status_code == 200)
spec = c.get("/openapi.json").json()
descs = [p.get("description") for path in (DAILY, HISTORY, QC_LOGS)
         for p in spec["paths"][path]["get"]["parameters"] if p["name"] == "page"]
check("openapi: deskripsi 'page' tetap sama di 3 endpoint", descs == ["Nomor halaman (1-based)"] * 3, descs)
check("openapi: endpoint lama masih ada", all(p in spec["paths"] for p in
      [LOGIN, LOGOUT, "/me", RESEED, "/tickets", "/tickets/{tiket_id}",
       REFRESH, QC_LOGS]), list(spec["paths"]))
check("openapi: /qc-result-logs/download (n8n) sudah hilang", "/qc-result-logs/download" not in spec["paths"])
check("GET /qc-result-logs/download -> 404", c.get("/qc-result-logs/download?nama_file=x.xlsx").status_code == 404)

# auth
r = c.post(LOGIN, json={"nip": NIP, "password": WRONG_PWD})
check("login password salah -> 401", r.status_code == 401, r.status_code)
r = c.post(LOGIN, json={"nip": NIP, "password": PWD})
check("login benar -> 200", r.status_code == 200, r.text)
tok = r.json()["access_token"]
r = c.get("/me", headers=bearer(tok))
check("/me dengan token -> 200", r.status_code == 200 and r.json()["nip"] == NIP, r.text)
check("/me tanpa token -> 401", c.get("/me").status_code == 401)
now = datetime.now(timezone.utc)
expired = jwt.encode({"sub": NIP, "jti": str(uuid.uuid4()), "iat": now - timedelta(hours=2),
                      "exp": now - timedelta(hours=1)}, SECRET, algorithm="HS256")
check("/me token kedaluwarsa -> 401 (exp divalidasi PyJWT; exp_ts memang tak perlu)",
      c.get("/me", headers=bearer(expired)).status_code == 401)
forged = jwt.encode({"sub": NIP, "jti": "x", "exp": now + timedelta(hours=1)}, "bukan-secret", algorithm="HS256")
check("/me token secret salah -> 401", c.get("/me", headers=bearer(forged)).status_code == 401)
r = c.post(LOGOUT, headers=bearer(tok))
check("logout -> 200", r.status_code == 200, r.text)
check("/me setelah logout -> 401", c.get("/me", headers=bearer(tok)).status_code == 401)

# CORS (dari env CORS_ORIGINS)
def preflight(origin):
    return c.options("/me", headers={"Origin": origin, "Access-Control-Request-Method": "GET",
                                     "Access-Control-Request-Headers": "authorization"})
r = preflight(ALLOWED)
check(f"CORS preflight {ALLOWED} diizinkan", r.status_code == 200 and
      r.headers.get("access-control-allow-origin") == ALLOWED and
      r.headers.get("access-control-allow-credentials") == "true", (r.status_code, dict(r.headers)))
r = c.get(HEALTH, headers={"Origin": ALLOWED})
check("CORS simple request echo origin", r.headers.get("access-control-allow-origin") == ALLOWED)
for o in BLOCKED:
    r = preflight(o)
    check(f"CORS preflight {o} ditolak", r.status_code == 400 and
          "access-control-allow-origin" not in r.headers, (r.status_code, dict(r.headers)))

# tickets
for u in ["/tickets-daily?limit=2", "/tickets-daily?load_date=" + (datetime.now() - timedelta(days=1)).strftime("%F"),
          "/tickets-daily?campaign=camp1", HISTORY, "/tickets-history?q=ID1", "/tickets?id=ID1",
          "/tickets/T1"]:
    r = c.get(u)
    check(f"GET {u} -> 200", r.status_code == 200, (r.status_code, r.text[:200]))
check("tickets-daily default (kemarin WIB) total 120", c.get(DAILY).json()["total"] == 120)
check("api/refresh sukses", c.post(REFRESH).json().get("status") == "success")

# seed idempoten via endpoint (Postgres path)
r1, r2 = c.post(RESEED).json(), c.post(RESEED).json()
check("reseed 2x: seed_count 15 & dialect postgresql",
      r1["seed_count"] == r2["seed_count"] == 15 and r1["dialect"] == "postgresql", (r1, r2))
check("login masih jalan setelah reseed", c.post(LOGIN, json={"nip": NIP, "password": PWD}).status_code == 200)

print(f"\n{'SEMUA LULUS' if not fails else str(len(fails)) + ' GAGAL: ' + str(fails)}")
sys.exit(1 if fails else 0)
