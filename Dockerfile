FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
RUN chmod -R a+rX /app

RUN useradd --system --uid 10001 appuser
USER 10001

EXPOSE 8008

# Konfigurasi (JWT_SECRET, DATABASE_URL, ...) lewat environment / Secret k8s.
# Jumlah worker via WEB_CONCURRENCY (default 1). JANGAN dinaikkan selama daftar
# revoke token (app/deps.py REVOKED) masih in-memory: logout di satu worker tidak
# berlaku di worker lain. Total koneksi DB = replika x worker x (pool_size + max_overflow).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8008 --workers ${WEB_CONCURRENCY:-1}"]
