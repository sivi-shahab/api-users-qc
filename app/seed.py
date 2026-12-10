from sqlalchemy.orm import Session
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert  # penting: pakai alias
from .models import User
from .security import hash_password

# TMS2 DI BAWAH INI adalah password awal
SEED = [
    {"nip": "H21120266", "name": "ADITYA PURNAYUDHA",     "tms2": "adityap801"},
    {"nip": "H24090004", "name": "BAYU WIRAWAN PUTRA",    "tms2": "raba729"},
    {"nip": "H24050018", "name": "ELISA TRININGTIAS",     "tms2": "tias729"},
    {"nip": "H24070042", "name": "GARRY HARMANOV",        "tms2": "novgar729"},
    {"nip": "H24050038", "name": "HERDIANSYAH RAMADHAN",  "tms2": "adhan801"},
    {"nip": "H22070524", "name": "NURIMAN",               "tms2": "nuriman801"},
    {"nip": "H24070001", "name": "SRI ENDAH WIDYAASTUTI", "tms2": "tiwid729"},
    {"nip": "H22090631", "name": "ESRA SINAGA",           "tms2": "esra801"},
    {"nip": "H24011002", "name": "MUHAMMAD YUSUP",        "tms2": "yus801"},
    {"nip": "H23090023", "name": "DIAN BHEKTI AMALINA",   "tms2": "dianb729"},
    {"nip": "16043189",  "name": "YAYAN AMARTA",          "tms2": "yayan801"},
    {"nip": "22050660",  "name": "USER ADMIN",            "tms2": "admin123"},
    {"nip": "18121250",  "name": "IFANA OKTARIA",         "tms2": "ifo250"},
    {"nip": "21060814",  "name": "DHEA KUMARING TYAS",    "tms2": "dhea814"},
    {"nip": "21050659",  "name": "SYAFI",                 "tms2": "syafi659"},

]

def _missing_rows(db: Session) -> list[dict]:
    """Baris SEED yang NIP-nya belum ada di DB (hanya ini yang di-hash)."""
    existing = set(db.execute(select(User.nip)).scalars().all())
    return [{
        "nip": r["nip"].strip(),
        "name": r["name"].strip(),
        "password_hash": hash_password(r["tms2"]),
    } for r in SEED if r["nip"].strip() not in existing]


def ensure_seed(db: Session) -> dict:
    """Seed sekali: insert user SEED yang NIP-nya belum ada.
       User yang sudah ada TIDAK diubah (nama/password tetap seperti di DB).
    """
    dialect = db.bind.dialect.name if db.bind is not None else ""
    rows = _missing_rows(db)
    if rows:
        if dialect == "postgresql":
            # DO NOTHING: aman bila beberapa replika start bersamaan
            stmt = pg_insert(User).values(rows).on_conflict_do_nothing(index_elements=[User.nip])
            inserted = db.execute(stmt).rowcount
        else:
            db.add_all(User(**r) for r in rows)
            inserted = len(rows)
        db.commit()
    else:
        inserted = 0
    return {"inserted": inserted, "seed_count": len(SEED), "dialect": dialect}
