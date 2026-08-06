FROM imageregistry.bankmegadev.com:5000/python/python:3.11.15-slim

# Proxy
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

# Create non-root user
RUN useradd -m -u 101 appuser

# Create virtual environment
RUN mkdir -p /pythonlibs && \
    chown -R appuser:appuser /pythonlibs
RUN python -m venv /pythonlibs/.venv

# Work directory
WORKDIR /data/api_user_qc

# Prepare permission
RUN chown -R appuser:appuser /data

# Non-root BEFORE install
USER appuser

# Copy source code
COPY --chown=appuser:appuser app ./app 
COPY --chown=appuser:appuser requirements.txt .

# Define user
USER appuser

# Install dependency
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

CMD ["uvicorn", \
    "app.main:app", \
    "--host", "0.0.0.0", \
    "--port", " 8008"]
