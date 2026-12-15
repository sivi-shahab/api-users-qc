from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, model_validator

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    JWT_SECRET: str = Field(..., description="HMAC secret for JWT")
    JWT_ALG: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # WAJIB: tidak ada default SQLite
    DATABASE_URL: str = Field(..., description="SQLAlchemy URL, e.g. postgresql+psycopg2://...")

    CORS_ORIGINS: str = "*"

    # Pengambilan rekaman (app/recording.py): SCP .gsm dari server rekaman -> .wav
    RECORDING_REMOTE_HOST: str = ""
    RECORDING_REMOTE_USER: str = ""
    RECORDING_SSH_KEY: str = ""            # path private key (k8s Secret mount)
    RECORDING_OUT_DIR: str = "/data/tmp"   # tujuan file .wav
    RECORDING_WAV_SR: int = 16000
    RECORDING_WAV_AC: int = 1
    RECORDING_SCP_RETRIES: int = 2         # total percobaan = retries + 1
    RECORDING_TIMEOUT_SEC: int = 120       # per proses scp / ffmpeg
    RECORDING_MIN_DURATION_SEC: float = 0.5  # butuh ffprobe
    RECORDING_RETENTION_HOURS: float = 12    # .wav lebih tua dari ini dihapus otomatis; 0 = nonaktif
    RECORDING_CLEANUP_INTERVAL_MIN: float = 30  # jeda antar pembersihan

    # NIP yang boleh memanggil endpoint /admin/* (dipisah koma). Kosong = tidak ada.
    ADMIN_NIPS: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def admin_nip_set(self) -> set[str]:
        return {n.strip() for n in self.ADMIN_NIPS.split(",") if n.strip()}

    @model_validator(mode="after")
    def _check_db_url(self):
        if not (self.DATABASE_URL.startswith("postgresql://") or
                self.DATABASE_URL.startswith("postgresql+psycopg2://")):
            raise ValueError("DATABASE_URL harus skema postgresql atau postgresql+psycopg2")
        return self

settings = Settings()
