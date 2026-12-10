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

def _build_rows() -> list[dict]:
    return [{
        "nip": r["nip"].strip(),
        "name": r["name"].strip(),
        "password_hash": hash_password(r["tms2"]),
    } for r in SEED]


def _upsert_postgres(db: Session, rows: list[dict]) -> dict:
    """Postgres: INSERT ... ON CONFLICT (nip) DO UPDATE."""
    stmt = pg_insert(User).values(rows)
    # PAKAI stmt.excluded.*, bukan insert.excluded.*
    stmt = stmt.on_conflict_do_update(
        index_elements=[User.nip],  # pastikan ada unique/PK di kolom nip
        set_={
            "name": stmt.excluded.name,
            "password_hash": stmt.excluded.password_hash,
        },
    )
    result = db.execute(stmt)
    db.commit()
    affected = getattr(result, "rowcount", None)
    return {"affected": affected, "seed_count": len(rows), "dialect": "postgresql"}


def _update_user(user: User, row: dict) -> bool:
    """Samakan name & password_hash; True jika ada perubahan."""
    if user.name == row["name"] and user.password_hash == row["password_hash"]:
        return False
    user.name = row["name"]
    user.password_hash = row["password_hash"]
    return True


def _upsert_generic(db: Session, rows: list[dict], dialect: str) -> dict:
    """Fallback non-Postgres: update-or-insert manual (idempoten)."""
    existing = set(db.execute(select(User.nip)).scalars().all())

    to_add, changed = [], 0
    for r in rows:
        user = db.query(User).filter(User.nip == r["nip"]).first() if r["nip"] in existing else None
        if user is None:
            # NIP belum ada (atau hilang karena race): insert
            to_add.append(User(**r))
        elif _update_user(user, r):
            changed += 1

    if to_add:
        db.add_all(to_add)
    if to_add or changed:
        db.commit()

    return {"inserted": len(to_add), "updated": changed, "seed_count": len(rows), "dialect": dialect}


def ensure_seed(db: Session) -> dict:
    """Upsert SEED:
       - Insert jika NIP belum ada
       - Update name & password_hash jika NIP sudah ada
       Catatan: butuh UNIQUE/PK di kolom User.nip untuk Postgres upsert.
    """
    rows = _build_rows()
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect == "postgresql":
        return _upsert_postgres(db, rows)
    return _upsert_generic(db, rows, dialect)
