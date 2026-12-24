FROM ghcr.io/astral-sh/uv:0.12.6 AS uv
FROM node:22-slim AS node
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY --chmod=0644 pyproject.toml uv.lock ./
RUN groupadd --system tracker \
    && useradd --system --gid tracker --home-dir /app tracker \
    && install -d -o tracker -g tracker /app/.data

FROM base AS api
RUN uv sync --locked --no-dev
COPY --chown=tracker:tracker alembic.ini ./
COPY --chown=tracker:tracker apps/api ./apps/api
COPY --chown=tracker:tracker migrations ./migrations
COPY --chown=tracker:tracker workers ./workers
USER tracker
EXPOSE 8000
CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

FROM base AS worker
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
RUN uv sync --locked --no-dev --extra worker
COPY --chown=tracker:tracker alembic.ini ./
COPY --chown=tracker:tracker apps/api ./apps/api
COPY --chown=tracker:tracker migrations ./migrations
COPY --chown=tracker:tracker workers ./workers
USER tracker
EXPOSE 8000
CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
