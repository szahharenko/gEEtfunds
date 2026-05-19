FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# No EXPOSE — Railway / Fly / Render use $PORT (dynamic) and detect the
# listening port automatically. For local docker-compose we map host:8000 →
# container:8000 explicitly in compose.yml, and uvicorn falls back to 8000
# when $PORT is unset.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
