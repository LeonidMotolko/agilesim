# syntax=docker/dockerfile:1

# ---- build: resolve and install runtime dependencies into /app/.venv ----
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS builder
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app

# Exactly the versions of uv.lock: the image is the same as the one tested in CI.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

COPY agilesim ./agilesim

# ---- runtime: no uv, no build tools, non-root user ----
FROM python:3.13-slim-bookworm AS runtime
RUN useradd --system --create-home --uid 10001 app
WORKDIR /app
COPY --from=builder --chown=app:app /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
# Apply pending migrations (as the schema owner), then start the API (as the limited role).
# The API process does not inherit the schema owner's URL, so it never holds those credentials.
# On a stop uvicorn waits for open responses; a live event stream lasts up to 30 minutes, so it
# gets 5 s, then the streams are cancelled (the browsers reconnect) and the listener stops.
CMD ["sh", "-c", "python -m agilesim.db.migrate && exec env -u AGILESIM_MIGRATION_DATABASE_URL uvicorn agilesim.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 5"]
