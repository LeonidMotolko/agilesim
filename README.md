# AgileSim

Web platform for Agile simulations - diploma project. Startup Flow (Kanban) is fully playable;
LegoScrum (Scrum) is playable in a simplified form (phase 2, see below).

## Features (Startup Flow)

- **Sessions and teams.** A facilitator creates a session with a join code and the number of
  days (1 to 30, default 8; changeable in the lobby); players join with a display name and
  consent, and rejoin with a token. Teams change only in the lobby; after the start only a player
  without a team can be put into a team.
- **Cards by the facilitator.** Every new session plays on its own copy of the latest template
  (migration 0017). In the lobby the facilitator adds, edits and removes its cards, or lets the AI
  propose cards from an instruction and accepts or drops each one; during the game she writes a
  new card that appears at once on the boards of the teams she chooses (backlog, or Analysis in
  progress). The template and the other sessions never change.
- **Start board and backlog.** ID-101 starts in Testing and ID-102 in Development (Q20); on day 1
  the five most valuable backlog cards are pulled. The values of cards 101, 102, 104, 105, 106,
  115, 116 and 118 come from the supervisor's logging table; the other values, the titles and the
  work squares are illustrative. The backlog (`db/demo/backlog.sql`) is loaded on the first start
  (`AGILESIM_LOAD_BACKLOG`, on by default; see [database.md](docs/database.md#test-data) for the
  Compose stack). Demo sessions only with `AGILESIM_LOAD_DEMO_DATA=true`; production keeps it
  off, and migration 0013 removed the old demo sessions.
- **Every team at its own pace** (the supervisor's feedback of 12 December). Each team has its own
  day. The team votes for a captain (one vote per member, changeable; most votes wins, a tie
  goes to the member who joined first); the facilitator can set the captain herself and hand
  the choice back to the vote. The captain closes the team's day once every die of the day is
  rolled (a die an event forbids today excepted) and at least one point is spent; the
  facilitator can close a team's day too, also past these two conditions. A team that closed its
  last day has finished; the game ends when every team has finished, or when the facilitator
  finishes it. Points that are left never stop a day, and a day on which no card can take a
  point closes without one.
- **A retrospective per team** (US-22; the supervisor's feedback of 22 December). It starts by
  itself when a team closes the day set for the session (day 4 as in the scenario, changeable at
  any time, or switched off), or whenever the facilitator presses the button, with the length she
  gives (15 minutes by default). The team sees its numbers and cannot play until she ends it; the
  other teams go on, and she is told on every section which team is in one. The WIP limits never
  go on by themselves.
- **Rules checked by the server.** One roll per stage and day; points go to cards of their own
  stage; help to another stage is a separate action at half value. One stage a day
  (the supervisor's feedback of 23 December): a card takes points from the moment it is in a
  column; when its last square is crossed out it stays "In progress" until the team's day closes,
  the next day it is under "Done" (the API's `ready`), and the team moves it to the next column
  and works on it there at once. Closing the last day releases the cards finished in Testing to
  Done, because no next day follows. The emergency
  card of the Critical bug enters Analysis as ready, takes all dice once it can take points, and
  an unresolved emergency costs a penalty set per session (default 0). The refactoring bonus can
  be capped at 6 per session.
- **Events as a library, WIP limits any time.** The scenario's events (Marketing push, Integration
  error, Testing pile-up, Technical debt, Critical bug) are no longer tied to days: the
  facilitator triggers any of them, or an own event, for the teams she chooses, and it applies at
  once to each team's current day. Or she plans it for a day, before or during the game, and can
  change the day later: it hits each team by itself when that team begins the day (0022).
  Nothing waits for her. She switches the WIP limits on and off
  on any day; Round 2 of a team starts on its day when the limits were first switched on (one
  round if never).
- **Facilitator controls.** Step bar, pause (it freezes the game timer), advisory timer of the
  whole game (0-240 minutes, set in the lobby or during the game),
  corrections with a comment (they also clear a block), Round 1 and Round 2 side by side,
  results with money per point, dashboard of all teams (US-21), XLSX and CSV export of the log
  (CSV: the facilitator's name on manual rows, times in UTC, formula cells escaped).
- **Live updates.** Every change raises a version number (database triggers, migration 0013),
  and the database announces it with `NOTIFY` (migration 0019). The server pushes it to the open
  pages as Server-Sent Events (`GET /v1/sessions/{id}/live`), and a page reloads only the data
  that changed. While the stream is up a page checks its version only every 15 s as a safety
  net; when it drops, the page falls back to a check every second and reconnects. SSE replaces
  the WebSocket the BA planned (one-way push is all the game needs, and it passes the same
  proxies as plain HTTP). `backend/scripts/load_test.py` measures the delay with 36 users
  and the facilitator against a deployment (p95 target 2 s).
- **Refused actions.** Every roll, spend, move or closed day the rules refuse is logged with its
  reason (migration 0021) and can be exported as CSV for the debrief.
- **Confidence survey** before and after the game (US-25), with a CSV for the facilitator.
- **Administration** (US-28) for the facilitators listed in `AGILESIM_ADMIN_EMAILS`: switch
  accounts off, delete a participant's data, delete finished sessions, and edit scenario templates
  (card titles and values, event texts). An edit is saved as the next template version: new
  sessions use it, existing sessions keep theirs.
- **AI assistant** for the facilitator ([docs](docs/ai-assistant.md)): chat with 4 read-only
  tools (it needs the opt-in "Send my typed text to the AI"), an event proposal from the library
  or the catalogue of effects, card proposals, and retrospective drafts with a 10 s timeout and a template
  fallback. Mismatched drafts are blocked; the facilitator edits before approval; the team sees
  approved feedback.
- **Own events with an effect the server enforces** (an extension after the supervisor's
  feedback on 7 December; the final BA (Q22) had the scenario fix the events). In "Add your own
  event" the facilitator picks an effect: block the most valuable cards of a stage until N points
  of that stage are spent on them, no roll for a stage today, a roll modifier of -3 to +3 for a
  stage today, or pull the most valuable backlog cards into Analysis (or no effect). She sets it
  by hand or lets the AI turn her typed text into one of these effects (opt-in needed; a
  proposal she reviews and edits before adding the event). Every event shows one sentence of
  what it does; the players see today's rules near the dice and a skipped die is locked.

## LegoScrum, simplified (phase 2)

The facilitator chooses "LegoScrum (Scrum)" when creating a session (US-26) and plays the Product
Owner (Q21). What the platform does:

- **Sprints and phases.** 1 to 5 sprints (3 by default; the scenario plays 2 or 3). Every sprint
  has Planning (3 min), Sprinting (8), Review (5) and Retrospective (4); in the last sprint of a
  game with 3 or more sprints, Sprinting, Review and Retrospective take 10, 7 and 5 minutes. Each phase starts its timer; all
  pages count down and show "Time is up" at zero, with a screen-reader message and a short tone
  where the browser allows it (US-31). Pause and the timer restart work as in Startup Flow.
- **Product backlog.** The facilitator writes the items, estimates them from 1 to 12 story points
  and orders them by priority, in the lobby and during planning.
- **Teams and capacity.** Every team gets a capacity (items per sprint). In planning the
  facilitator moves items into each team's sprint; one more than the capacity is refused with
  "Capacity N reached" (US-29).
- **Whiteboards per team** (extension, 7 December). Each team can have its own https whiteboard
  link (Save, Remove, Open in "Teams and capacity"); the review shows each team's board next to
  its items, and the players open their own team's board. The session's link stays as the shared
  fallback for teams without one.
- **Review and velocity.** At the review she accepts or rejects each item with an optional note;
  rejected and unreviewed items go back to the product backlog. The velocity of a sprint is the
  story points of the accepted items; a table and bars per team and sprint show planned points,
  velocity, accepted items and the notes for the retrospective, to everybody from the review on
  (US-30, UC-03).
- **Players** see the sprint and phase with the countdown, their team's sprint backlog with the
  review results, the velocities of all teams, the product backlog (read-only), their team's
  whiteboard link (else the shared one) and the confidence survey ("How confident are you in
  Scrum?").

What it does not have: no LEGO canvas or piece library. Following Q9, the teams build on an
online whiteboard (for example Miro); the facilitator pastes its https links and the platform keeps
the plan, the timer, the review and the numbers. No Scrum Master or Product Owner roles in the
data (each team picks its Scrum Master offline), no burndown chart, no XLSX/CSV export of a
LegoScrum session, no dashboard, rounds or results screen, and the AI assistant knows Startup
Flow only. Teams are of any size; the scenario's "4 to 6 players" is not enforced.

## Repository layout

| Path | Contents |
| --- | --- |
| `backend/` | FastAPI service; the Startup Flow rules are pure functions in `agilesim/rules/startup_flow.py`, LegoScrum is `agilesim/services/scrum.py` (Python 3.13, [uv](https://docs.astral.sh/uv/)) |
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
| **CI/CD** | `.github/workflows/`: five workflows (backend, frontend, compose and e2e on pushes and pull requests; zap, the OWASP ZAP baseline scan of the live site, weekly and on demand), `render.yaml` and `Dockerfile` (versioned image on ghcr.io and automatic deployment after the checks pass). Description, quality gates, the table "claimed -> where -> how to check" and links to successful and failed runs: [docs/ci-cd.md](docs/ci-cd.md) |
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
# first time only: create the role agilesim_app (see below the code block)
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

Outside Docker nothing creates the limited role `agilesim_app` that `AGILESIM_DATABASE_URL` uses
(in Compose `db/init/10-app-role.sh` does). Create it once after the first `migrate`, which creates
its group role `app_write`: connect as a superuser (for example `postgres`) and
run the SQL of [deployment.md](docs/deployment.md#setting-it-up-once), step 5 "Limited database
role", with the password of your `AGILESIM_DATABASE_URL`.
