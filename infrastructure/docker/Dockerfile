FROM ghcr.io/astral-sh/uv:0.12.6 AS uv
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev \
    && groupadd --system tracker \
    && useradd --system --gid tracker --home-dir /app tracker \
    && install -d -o tracker -g tracker /app/.data
COPY alembic.ini ./
COPY apps/api ./apps/api
COPY migrations ./migrations
COPY workers ./workers
USER tracker
EXPOSE 8000
CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
