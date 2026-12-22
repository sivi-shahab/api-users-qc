FROM imageregistry.bankmegadev.com:5000/python/python:3.11.15-slim

# Proxy (hanya untuk build; dibersihkan di akhir)
ENV http_proxy=http://10.190.21.24:3128
ENV https_proxy=http://10.190.21.24:3128
ENV no_proxy=localhost,127.0.0.1,.bankmega.com
ENV HTTP_PROXY=http://10.190.21.24:3128
ENV HTTPS_PROXY=http://10.190.21.24:3128
ENV NO_PROXY=localhost,127.0.0.1,.bankmega.com

# Environment default
ENV PYTHONPATH=/pythonlibs
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV PATH="/pythonlibs/.venv/bin:$PATH"

# ffmpeg(+ffprobe) & scp untuk app/recording.py
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg openssh-client \
 && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN useradd -m -u 101 appuser

# Create virtual environment
RUN mkdir -p /pythonlibs
RUN python -m venv /pythonlibs/.venv
RUN chown -R appuser:appuser /pythonlibs

# Tujuan .wav (RECORDING_OUT_DIR). Di k8s mount volume bersama ke path ini
# dan pastikan writable oleh uid 101 (fsGroup).
RUN mkdir -p /data/tmp && chown appuser:appuser /data/tmp

# Work directory
WORKDIR /app

# Prepare permission
RUN chown -R appuser:appuser /app

# Copy source code
COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser requirements.txt .

# Define user
USER appuser

# Install dependency
RUN pip install --upgrade pip
RUN pip install --no-cache-dir \
    -r requirements.txt

# Cleanup Proxy
ENV http_proxy=
ENV https_proxy=
ENV no_proxy=localhost,127.0.0.1,.bankmega.com
ENV HTTP_PROXY=
ENV HTTPS_PROXY=
ENV NO_PROXY=localhost,127.0.0.1,.bankmega.com

# Expose app port
EXPOSE 8008

# Konfigurasi (JWT_SECRET, DATABASE_URL, ...) lewat environment / Secret k8s.
# Jumlah worker via WEB_CONCURRENCY (default 1). JANGAN dinaikkan selama daftar
# revoke token (app/deps.py REVOKED) masih in-memory: logout di satu worker tidak
# berlaku di worker lain. Total koneksi DB = replika x worker x (pool_size + max_overflow).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8008 --workers ${WEB_CONCURRENCY:-1}"]
