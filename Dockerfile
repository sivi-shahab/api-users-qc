FROM python:3.11.15-slim

# Proxy
ENV http_proxy=http://10.190.21.24:3128
ENV https_proxy=http://10.190.21.24:3128
ENV no_proxy=localhost,127.0.0.1,.bankmega.com
ENV HTTP_PROXY=http://10.190.21.24:3128
ENV HTTPS_PROXY=http://10.190.21.24:3128
ENV NO_PROXY=localhost,127.0.0.1,.bankmega.com

# Create non-root user
RUN useradd -m -u 101 appuser && \
    mkdir -p /pythonlibs && \
    chown -R appuser:appuser /pythonlibs

# Work directory
WORKDIR /data/api_user_qc

# Prepare permission
RUN chown -R appuser:appuser /data

# Copy source code
COPY --chown=appuser:appuser app ./app 
COPY --chown=appuser:appuser requirements.txt .

# Define user
USER appuser

# Install dependency
RUN pip install --no-cache-dir \
    --target=/pythonlibs \
    -r requirements.txt

# Python path untuk dependency custom
ENV PYTHONPATH=/pythonlibs
ENV PYTHONUNBUFFERED=1

# Cleanup Proxy
ENV http_proxy=
ENV https_proxy=
ENV no_proxy=localhost,127.0.0.1,.bankmega.com
ENV HTTP_PROXY=
ENV HTTPS_PROXY=
ENV NO_PROXY=localhost,127.0.0.1,.bankmega.com

# Expose app port
EXPOSE 8008

CMD ["/pythonlibs/bin/uvicorn", \
    "app.main:app", \
    "--host", "0.0.0.0", \
    "--port", " 8008"]