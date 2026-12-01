# AgileSim

Web platform for Agile simulations (Startup Flow, LegoScrum) - diploma project.

## Repository layout

| Path | Contents |
| --- | --- |
| `backend/` | FastAPI service and the simulation rule engine (Python 3.13, [uv](https://docs.astral.sh/uv/)) |
| `frontend/` | React + TypeScript single-page app (Vite, pnpm) |
| `docker-compose.yml` | The whole stack: PostgreSQL, backend, frontend |
| `Dockerfile`, `render.yaml` | The all-in-one image and the Render Blueprint used in production |
| `db/init/` | PostgreSQL first-start script: creates the limited login role of the API |
| `db/demo/` | Demo data: a played session with two teams ([how to load it](docs/database.md#test-data)) |
| `docs/` | [Database](docs/database.md) (ER diagram, data dictionary, roles, indexes), [frontend](docs/frontend.md) (architecture, routes, state, user flows), [testing strategy](docs/testing.md) (layers, numbers, how to run, gaps), [deployment](docs/deployment.md) (Render) |
| `.github/workflows/` | CI: one workflow per component, a Compose smoke test and the browser (e2e) tests |

Branching model, commit rules and quality gates: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Quick start (Docker)

```bash
cp .env.example .env      # then set POSTGRES_PASSWORD and POSTGRES_APP_PASSWORD
docker compose up --build
```

The backend container applies the database migrations (as the schema owner) and then starts the
API as the limited role `agilesim_app`, which is not a superuser. The `db/init/` script runs only
when the data volume is created; after changing `POSTGRES_APP_PASSWORD` run
`docker compose down --volumes` first.

| Service | URL |
| --- | --- |
| App | http://localhost:8080 |
| API (direct) | http://localhost:8000/health, `/health/db` (database readiness), docs at http://localhost:8000/docs |
| PostgreSQL | `localhost:5432` |

The app proxies `/api/*` to the backend, so `http://localhost:8080/api/health` reaches the same endpoint.

## Local development without Docker

```bash
# backend (PostgreSQL 17 must be running)
cd backend
uv sync
export AGILESIM_MIGRATION_DATABASE_URL=postgresql://owner:password@localhost:5432/agilesim
export AGILESIM_DATABASE_URL=postgresql://agilesim_app:password@localhost:5432/agilesim
uv run python -m agilesim.db.migrate            # create / update the schema
uv run uvicorn agilesim.main:app --reload      # http://localhost:8000
export AGILESIM_TEST_DATABASE_URL=postgresql://owner:password@localhost:5432/agilesim_test
uv run pytest                                   # database tests are skipped without the test URL
uv run ruff check . && uv run ruff format --check . && uv run ty check

# frontend (in another terminal)
cd frontend
pnpm install
pnpm dev                                        # http://localhost:5173, /api is proxied to :8000
pnpm lint && pnpm format:check && pnpm typecheck && pnpm test
```
