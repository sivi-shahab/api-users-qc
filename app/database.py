from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from .settings import settings

engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_size=20,        # default 5
    max_overflow=20,     # default 10
    pool_timeout=10,     # gagal cepat (default 30) daripada menggantung sampai read timeout klien
    pool_recycle=1800,   # hindari koneksi basi
    connect_args={
        "connect_timeout": 5,
        # batalkan query > 20 dtk di sisi server agar tidak menumpuk & menghabiskan pool
        "options": "-c statement_timeout=20000",
    },
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()