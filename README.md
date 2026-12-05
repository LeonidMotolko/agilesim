# AgileSim

Web platform for Agile simulations - diploma project. Startup Flow (Kanban) is playable now.
LegoScrum was planned as a reduced phase 2; a simplified version is being added in the next patch.

## Features (Startup Flow)

- **Sessions and teams.** A facilitator creates a session with a join code; players join with a
  display name and consent, and rejoin with a token. Teams change only in the lobby; after the
  start only a player without a team can be put into a team.
- **Start board and backlog.** ID-101 starts in Testing and ID-102 in Development (Q20); on day 1
  the five most valuable backlog cards are pulled. The values of cards 101, 102, 104, 105, 106,
  115, 116 and 118 come from the supervisor's logging table; the other values, the titles and the
  work squares are illustrative. The backlog (`db/demo/backlog.sql`) is loaded on the first start
  (`AGILESIM_LOAD_BACKLOG`, on by default; see [database.md](docs/database.md#test-data) for the
  Compose stack). Demo sessions only with `AGILESIM_LOAD_DEMO_DATA=true`; production keeps it
  off, and migration 0013 removed the old demo sessions.
- **Rules checked by the server.** One roll per stage and day; points go to cards of their own
  stage; help to another stage is a separate action at half value. Players wait (409) while the
  event of the day is open. The day-7 emergency card enters Analysis as ready, takes all dice
  until it is Done, and an unresolved emergency costs a penalty set per session (default 0).
  The refactoring bonus can be capped at 6 per session. WIP limits are switched on from day 4
  and stay on in Round 2 (`wip_switched_on_day`).
- **Facilitator controls.** Step bar, pause (it freezes the day timer), advisory day timer,
  corrections with a comment (they also clear a block), Retrospective 1 rounds side by side,
  results with money per point, dashboard of all teams (US-21), XLSX and CSV export of the log
  (CSV: the facilitator's name on manual rows, times in UTC, formula cells escaped).
- **Live updates.** The pages ask small version endpoints every second and reload only on a
  change (database triggers, migration 0013). This meets the 2 s target in principle; it is a
  stated deviation from the BA, which planned a WebSocket. `backend/scripts/load_test.py` measures
  the delay with 36 users against a deployment (p95 target 2 s).
- **Confidence survey** before and after the game (US-25), with a CSV for the facilitator.
- **Administration** (US-28) for the facilitators listed in `AGILESIM_ADMIN_EMAILS`: switch
  accounts off, delete a participant's data, delete finished sessions. Managing scenario
  templates is not built.
- **AI assistant** for the facilitator ([docs](docs/ai-assistant.md)): chat with 4 read-only
  tools (it needs the opt-in "Send my typed text to the AI"), the wording of today's scheduled
  event within the allowed list, and retrospective drafts with a 10 s timeout and a template
  fallback. Mismatched drafts are blocked; the facilitator edits before approval; the team sees
  approved feedback.

## Repository layout

| Path | Contents |
| --- | --- |
| `backend/` | FastAPI service; the game rules are pure functions in `agilesim/rules/startup_flow.py` (Python 3.13, [uv](https://docs.astral.sh/uv/)) |
| `frontend/` | React + TypeScript single-page app (Vite, pnpm) |
| `docker-compose.yml` | The whole stack: PostgreSQL, backend, frontend |
| `Dockerfile`, `render.yaml` | The all-in-one image and the Render Blueprint used in production |
| `db/init/` | PostgreSQL first-start script: creates the limited login role of the API |
| `db/demo/` | `backlog.sql` (the scenario's cards and start board, loaded on the first start) and `demo_data.sql` (a played session with two teams) ([how to load them](docs/database.md#test-data)) |
| `docs/` | [Database](docs/database.md) (ER diagram, data dictionary, roles, indexes), [frontend](docs/frontend.md) (architecture, routes, state, user flows), [testing strategy](docs/testing.md) (layers, numbers, how to run, gaps), [CI/CD pipeline](docs/ci-cd.md) (stages, quality gates, runs), [AI assistant](docs/ai-assistant.md) (architecture, prompts, API, dialogues), [deployment](docs/deployment.md) (Render) |
| `.github/workflows/` | CI: one workflow per component, a Compose smoke test and the browser (e2e) tests |

Branching model, commit rules and quality gates: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Live demo

https://agilesim.onrender.com (API description: `/api/docs`). The hosting is free: after 15 minutes
without requests the service sleeps, and the first request then takes about a minute.
It is deployed automatically from `main` after the CI checks pass ([deployment](docs/deployment.md)).

## Where each diploma criterion is implemented

| Criterion | Where to look |
| --- | --- |
| **Back-end** | `backend/agilesim/`: `api/routers/` (presentation), `services/` (business logic), `repositories/` (data access), `rules/` (game rules as pure functions, `startup_flow.py`), `schemas/`, `core/` (errors, logging, security). OpenAPI at `/api/docs`; error handling in `core/errors.py`; structured logging in `core/logging.py`; migrations in `backend/agilesim/db/`; database design in [docs/database.md](docs/database.md); deployment in [docs/deployment.md](docs/deployment.md) |
| **Front-end** | `frontend/src/` (pages, components, hooks, services); architecture diagram, user flows and the stack justification in [docs/frontend.md](docs/frontend.md) |
| **Automated tests** | Strategy, numbers and how to run: [docs/testing.md](docs/testing.md). Backend tests `backend/tests/`, frontend tests `frontend/src/**/*.test.ts(x)`, browser tests `backend/tests/e2e/`. Coverage report: step "Unit tests (pytest)" and artifact `backend-reports` (`coverage.xml`) of the `backend` workflow on GitHub Actions; `uv run pytest` prints it locally (backend 96.8 % on 4 December 2026, gate 80 %; current numbers in the latest CI run) |
| **CI/CD** | `.github/workflows/` (backend, frontend, compose, e2e), `render.yaml` and `Dockerfile` (versioned image on ghcr.io and automatic deployment after the checks pass). Description, quality gates, the table "claimed -> where -> how to check" and links to successful and failed runs: [docs/ci-cd.md](docs/ci-cd.md) |
| **AI assistant** | `backend/agilesim/assistant/` (tools, rules retrieval, prompts, checks, service), `backend/agilesim/api/routers/assistant.py`, `frontend/src/components/AssistantPanel.tsx`. Description, architecture, models, prompts, API, limits, user guide, 16 real dialogues and the table "claimed -> where -> how to check": [docs/ai-assistant.md](docs/ai-assistant.md) |

## Quick start (Docker)

```bash
cp .env.example .env      # then set POSTGRES_PASSWORD and POSTGRES_APP_PASSWORD
docker compose up --build
```

The backend container applies the database migrations (as the schema owner) and then starts the
API as the limited role `agilesim_app`, which is not a superuser. The backend image of the Compose
stack does not contain `db/demo/`, so load the cards once by hand before the first game:
`docker compose exec -T db psql -v ON_ERROR_STOP=1 -U agilesim -d agilesim < db/demo/backlog.sql`
(or `demo_data.sql`, which adds two demo sessions). The `db/init/` script runs only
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
export AGILESIM_BACKLOG_FILE=../db/demo/backlog.sql   # the path is relative to backend/
uv run python -m agilesim.db.migrate            # create / update the schema, load the backlog once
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
