FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HUB_DISABLE_TELEMETRY=1 \
    HF_HUB_ENABLE_HF_TRANSFER=0 TOKENIZERS_PARALLELISM=false \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
RUN python - <<'PY'
from huggingface_hub import snapshot_download
snapshot_download(repo_id='Systran/faster-whisper-tiny', local_dir='/opt/whisper-model', allow_patterns=['model.bin','config.json','tokenizer.json','vocabulary.txt'])
PY
RUN echo 'dcb76c6586fc06cbdac6dd21f14cfd129cc4cdd9dce19bf4ffa62e59cbe6e6d1  /opt/whisper-model/model.bin' | sha256sum -c -
COPY server.py .
RUN python -m py_compile /app/server.py && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin msw && chmod -R 755 /app && chmod -R a-w /opt/whisper-model
USER 10001
EXPOSE 10000
CMD ["sh","-c","exec uvicorn server:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1 --no-access-log"]
