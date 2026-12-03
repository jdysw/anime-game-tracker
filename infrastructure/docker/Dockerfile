FROM ghcr.io/astral-sh/uv:0.12.6 AS uv
FROM node:22-slim AS node
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --chmod=0644 pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev \
    && groupadd --system tracker \
    && useradd --system --gid tracker --home-dir /app tracker \
    && install -d -o tracker -g tracker /app/.data
COPY --chown=tracker:tracker alembic.ini ./
COPY --chown=tracker:tracker apps/api ./apps/api
COPY --chown=tracker:tracker migrations ./migrations
COPY --chown=tracker:tracker workers ./workers
USER tracker
EXPOSE 8000
CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
