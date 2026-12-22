"""Uji jalur non-Postgres ensure_seed (SQLite) + jumlah baris Postgres. Jalan di image, cwd /app."""
import secrets
import sys
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session
from app.database import Base, engine as pg_engine
from app.models import User
from app.seed import ensure_seed, SEED

eng = create_engine("sqlite://")
@event.listens_for(eng, "connect")
def _attach(dbapi_conn, _):
    dbapi_conn.execute("ATTACH DATABASE ':memory:' AS dashboard")
marker = secrets.token_hex(8)  # nilai penanda acak, bukan kredensial
with eng.connect() as conn:  # satu koneksi in-memory dipakai terus
    Base.metadata.create_all(conn); conn.commit()
    with Session(bind=conn) as db:
        a = ensure_seed(db)
        u = db.query(User).filter(User.nip == "21050659").one(); u.password_hash = marker; db.commit()
        b = ensure_seed(db)
        kept = db.query(User).filter(User.nip == "21050659").one().password_hash == marker
        n = db.query(User).count()
ok = a["inserted"] == 15 and b["inserted"] == 0 and kept and n == len(SEED) == 15
print(("PASS" if ok else "FAIL") + f" seed fallback sqlite: sekali, tidak menimpa: run1={a} run2={b} kept={kept} rows={n}")
with pg_engine.connect() as conn:
    m = conn.execute(text("select count(*) from dashboard.users_qc")).scalar()
print(("PASS" if m == 15 else "FAIL") + f" postgres users_qc tetap 15 baris setelah startup+reseed 2x: {m}")
sys.exit(0 if ok and m == 15 else 1)
