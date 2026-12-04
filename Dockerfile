FROM python:3.12-slim AS test

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv/healthalert
COPY requirements-dev.txt requirements.txt ./
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements-dev.txt
COPY app ./app
COPY scripts ./scripts
COPY tests ./tests
COPY run.py ./
CMD ["python", "-m", "pytest", "-q"]

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    DATA_DIR=/data \
    SESSION_COOKIE_SECURE=false

WORKDIR /srv/healthalert

COPY requirements.txt ./
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt \
    && groupadd --system --gid 10001 healthalert \
    && useradd --system --uid 10001 --gid 10001 --home-dir /nonexistent \
       --shell /usr/sbin/nologin healthalert \
    && mkdir -p /data \
    && chown 10001:10001 /data \
    && chmod 0750 /data

COPY --chown=10001:10001 app ./app
COPY --chown=10001:10001 run.py ./

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=20s --timeout=4s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]

CMD ["gunicorn", "--workers=2", "--threads=4", "--timeout=30", "--bind=0.0.0.0:8000", "run:app"]
