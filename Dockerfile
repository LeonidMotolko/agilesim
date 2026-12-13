# syntax=docker/dockerfile:1

# The whole product in one image, for hosts that run a single web service (Render).
# Docker Compose does not use this file: it builds backend/ and frontend/ separately, with nginx
# in front. Here the API serves the built frontend itself (see backend/agilesim/site.py).

# ---- web: compile the frontend into static files ----
FROM node:22-alpine AS web
WORKDIR /app
# The pnpm version is pinned by "packageManager" in package.json.
RUN corepack enable
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

# ---- api: resolve and install runtime dependencies into /app/.venv ----
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS api
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
COPY backend/agilesim ./agilesim

# ---- runtime: no uv, no node, no build tools, non-root user ----
FROM python:3.13-slim-bookworm AS runtime
RUN useradd --system --create-home --uid 10001 app
WORKDIR /app
COPY --from=api --chown=app:app /app /app
COPY --from=web --chown=app:app /app/dist /app/static
# The scenario's catalogue (18 cards, start board, emergency card), loaded once on the first start
# (AGILESIM_LOAD_BACKLOG, on by default); the demo sessions only when AGILESIM_LOAD_DEMO_DATA=true.
COPY --chown=app:app db/demo/backlog.sql /app/db/demo/backlog.sql
COPY --chown=app:app db/demo/demo_data.sql /app/db/demo/demo_data.sql
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    AGILESIM_STATIC_DIR=/app/static
USER app
# Hosts set PORT (Render: 10000); 8000 is the default for a local run.
EXPOSE 8000
# Apply pending migrations (as the schema owner), then start the site (as the limited role when
# the two URLs differ). The web process does not inherit the schema owner's URL.
CMD ["sh", "-c", "python -m agilesim.db.migrate && exec env -u AGILESIM_MIGRATION_DATABASE_URL uvicorn --factory agilesim.site:create_site --host 0.0.0.0 --port ${PORT:-8000} --timeout-graceful-shutdown 5"]
