# The backend of the app (FastAPI). Built from the repository's top folder:
#   docker compose -p <service> -f deploy/compose.yaml build
# Every base image is pinned by its digest and listed in factory/tools.yaml.
FROM ghcr.io/astral-sh/uv:0.12.7@sha256:95f2aa1fe59274951cfe9b0cbc7972e879ff1004bc8945d130a32eb0dbd85945 AS uv

FROM python:3.13-slim@sha256:70729b46c69b4f1e97c4822c1af3df53a1476cf5ddc6c087c0c10bc3a5678c2f
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PYTHONUNBUFFERED=1
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
# The code and its migrations (src/app/migrations), applied when the app starts.
COPY backend/src ./src
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir /data && chown app /data
ENV PATH=/opt/venv/bin:$PATH \
    DATABASE_PATH=/data/app.db
USER app
EXPOSE 8020
# Liveness only: no database, no outside call.
HEALTHCHECK --interval=5s --timeout=3s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8020/health/live', timeout=3)"]
# --no-access-log: the app writes its own request log, with the route and never the raw path.
CMD ["uvicorn", "app.main:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8020", "--no-access-log"]
