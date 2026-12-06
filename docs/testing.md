# Testing strategy

This document describes what is tested in AgileSim, with which tools, how to run it, what the
numbers are, and what is deliberately not covered.

## Test pyramid

| Layer | What it proves | Tool | Where | Needs |
| --- | --- | --- | --- | --- |
| **Unit: rules** | The game rules (pure functions in `rules/startup_flow.py`) are right: WIP limits, help as a separate action at half value, the blocked card, the emergency card, the move and spend messages | pytest | `backend/tests/rules/` | nothing |
| **Unit: core** | Password hashing (Argon2), JWT, error mapping, logging, configuration; AI assistant parts: rules retrieval, number checks, rate limit, HTTP client of the model | pytest | `backend/tests/core/` | nothing |
| **Database** | Every constraint, trigger, view and role privilege of the schema; migrations apply to a clean database; the data dictionary matches the models | pytest + PostgreSQL 17 | `backend/tests/db/` | PostgreSQL |
| **API integration** | Every endpoint with the real application, real database, real roles: status codes, error bodies, authorization, idempotency, game flow; the AI assistant with a scripted model instead of the real one | pytest + FastAPI `TestClient` | `backend/tests/api/` | PostgreSQL |
| **Frontend unit and component** | Pure functions (validation, error texts, table sort and filter), the HTTP client, hooks, components as a user sees them | Vitest + Testing Library | `frontend/src/**/*.test.ts(x)` | nothing |
| **End-to-end** | The whole product in a real browser: register, create a session, join as a player, play a day, finish the game; a LegoScrum sprint from planning to the velocity | pytest + Playwright (Chromium) | `backend/tests/e2e/` | the running stack |

The base of the pyramid is large and fast (seconds); the top is small and slow (about a minute)
and covers the journeys a user takes, not every branch.

## Numbers

The patch of 5 December adds and changes tests, so the exact counts are those of the latest CI
run of the workflows `backend`, `frontend` and `e2e` (step summaries and JUnit files). The last
counted state, 4 December 2026 on `main` 6df36e8, is given for reference:

| Measure | Result (4 Dec) | Now | Gate |
| --- | --- | --- | --- |
| Backend tests | 395 passed | see the latest `backend` run | all must pass |
| Backend line coverage (`pytest-cov`, the `agilesim` package) | 96.8 % (96.76 %; about 3,000 statements, about 100 not covered) | see the latest `backend` run | CI fails below **80 %** (`fail_under` in `backend/pyproject.toml`; the course minimum is 70 %) |
| Frontend tests | 91 passed in 20 files | see the latest `frontend` run | all must pass |
| End-to-end tests | 25 browser tests in 5 files | see the latest `e2e` run | all must pass (workflow `e2e`) |

Coverage per layer (backend, 4 Dec): routers 95–100 %, services 87–100 %, repositories 94–100 %,
rules 100 %, models and schemas 100 %, AI assistant 94–100 %. The lowest files are `services/sessions.py` (87 %) and
the Alembic `env.py` (73 %, the offline-mode branch, which CI exercises through the
`schema.sql` check instead).

Where to see the report: open the run of the `backend` workflow on GitHub Actions, step
"Unit tests (pytest)" shows the table with the missing lines; the artifact `backend-reports`
holds `coverage.xml` and `junit.xml`. The `e2e-reports` artifact holds the JUnit file and, for
a failed test, a screenshot and a Playwright trace.

## How to run

```bash
# Backend: unit, database and API tests (PostgreSQL 17 must run)
cd backend
export AGILESIM_TEST_DATABASE_URL=postgresql://owner:password@localhost:5432/agilesim_test
uv run pytest                      # prints the coverage table; fails below 80 %

# Without the variable the database tests are skipped, the rest still runs.

# Frontend
cd frontend
pnpm test                          # Vitest, once
pnpm lint && pnpm typecheck        # static checks

# End-to-end: start the stack (the Compose backend image has no db/demo/: load the demo data
# by hand as below; the all-in-one image loads db/demo/backlog.sql on its first start),
# optionally load the demo sessions, run the browser tests
cp .env.example .env               # set the two passwords
docker compose up --build --detach --wait
docker compose exec -T db psql -v ON_ERROR_STOP=1 -q -U agilesim -d agilesim < db/demo/demo_data.sql
cd backend
uv run playwright install chromium            # once
E2E_BASE_URL=http://localhost:8080 uv run pytest tests/e2e --no-cov
# add --headed --slowmo 300 to watch the browser
```

The end-to-end tests are skipped when `E2E_BASE_URL` is not set, so a plain `pytest` never
needs a browser.

## What runs in CI

| Workflow | Steps that test or check quality |
| --- | --- |
| `backend` | ruff (lint and format), ty (types), pytest with PostgreSQL service and the coverage gate, `schema.sql`, the demo data and `db/demo/backlog.sql` are up to date, pip-audit of runtime dependencies |
| `frontend` | ESLint, Prettier, TypeScript, Vitest, production build, `pnpm audit` |
| `compose` | The Docker images build; the stack becomes healthy; the API role is not a superuser; the API process does not hold the migration credentials; the proxy `/api` works |
| `e2e` | The stack starts with Docker Compose, demo data is loaded, the browser tests run; reports, screenshots and traces are uploaded |

Tests run on every push to `main` and `dev` and on every pull request that changes the files a
workflow watches (each workflow has a `paths` filter). Nothing is merged with a red check: this is
a team rule followed by hand, because branch protection is not switched on in GitHub.

## LegoScrum tests (phase 2)

| Layer | File | What it checks |
| --- | --- | --- |
| API | `backend/tests/api/test_scrum.py` | Template and sprint count (US-26), start preconditions, backlog order and the 1 to 12 estimate, "Capacity 4 reached" (US-29), planning only in planning, velocity 5 of 2 + 3 + 8 with the first two accepted (US-30), unreviewed items count as not accepted (UC-03 4a), the end after the last retrospective, players read but cannot plan, https-only whiteboard link, phase lengths |
| Frontend | `src/scrum.test.ts` | Phase names, the label of the next-phase button, when a sprint's velocity is shown |
| Frontend | `src/components/PhaseTimer.test.tsx` | Countdown, "Time is up" with `aria-live="assertive"`, one tone when the time runs out (a fake `AudioContext`), no tone on a page opened after zero, pause, a refused `AudioContext`; `ScrumPhaseBar` in a sprint, in the lobby and after the game |
| Frontend | `BacklogEditor`, `ScrumTeamsPanel`, `SprintPlanningPanel`, `SprintReviewPanel`, `VelocityPanel`, `BoardLinkPanel` (`*.test.tsx` next to each) | Add an item, title check, change an estimate, move up (priorities swapped), the server's refusal to delete; capacity set and checked, team added in the lobby only; planning an item, the server's "Capacity 2 reached", removing an item, read-only while sprinting; accept and reject with a note, server message, read-only notes; velocity rows per reviewed sprint, velocity 0; https-only link, new tab with `noopener` |
| Frontend | `src/pages/ScrumSessionView.test.tsx`, `ScrumPlay.test.tsx`, cases in `SessionsPage.test.tsx` and `PlayPage.test.tsx` | Start checklist and no Kanban panels, start, next phase with a server refusal, review and velocity panels; the player's sprint page (phase, timer, sprint backlog, product backlog, whiteboard link, survey); creating a LegoScrum session with 1 to 5 sprints and without the Kanban settings; the play page switches to the sprint page for a LegoScrum session |
| End-to-end | `backend/tests/e2e/test_legoscrum.py` | Create a LegoScrum session, write three items, add a team with capacity 2, start, plan two items and see the third refused, sprint, review (accept one, reject one with a note), velocity 3 of 8 points, retrospective, sprint 2 planning |

## Principles

**FIRST.** Tests are *fast* (the backend suite takes about 20 s), *isolated* (every database
test runs in a transaction that is rolled back; e2e tests create their own accounts and
sessions with random names), *repeatable* (the die is injected into the game service, so API
tests choose the roll; e2e tests read the rolled value from the page instead of assuming one),
*self-validating* (plain asserts) and *timely* (written together with the feature; a bug found
in a manual test gets a test of its own).

**Normal cases and boundaries.** For each rule: the allowed case, the limit and the violation.
Examples: WIP limit at 2 and 3 cards, one roll per stage and day, help from another stage
rounded down, a card that skips a stage, a player of another team, a team added after the
start, names that differ only in case, a password that is too short.

**Authorization and errors are tested as features.** The API tests assert more than 60
error answers: 401 (no or wrong credentials), 403 (wrong role or someone else's session), 404,
409 (conflict) and 422 (invalid input or a rule of the game), and the error body has the same
shape everywhere (`{"error": {"code", "message"}}`).

**The API runs with production privileges.** API tests switch to the limited role
`app_write`, so a statement the production role may not run fails in the test, not only in
Docker.

**Mocks only where there is something to mock.** The only external service is the language
model of the AI assistant: tests replace it with a scripted model (and the HTTP client is tested
against a mock transport), so CI needs no key and no network. Besides that only the die (random
number) and the HTTP layer in frontend unit tests are replaced.
Database, rules and API are always real, which avoids tests that pass while the product is
broken.

**Naming and structure.** Files are `test_<unit>.py` / `<Unit>.test.tsx`; test names say the
behaviour (`test_a_team_name_can_be_used_only_once`). Folders mirror the layers above.

## Known gaps

| Gap | Why it is acceptable now |
| --- | --- |
| Frontend line coverage is not measured; component and e2e tests cover the screens | Frontend logic is thin (state is local to pages). Measuring it with Vitest coverage is a planned addition |
| E2E tests cover the main journeys, not every rule in the browser | Rules are tested at the API level, where each case is cheap and exact |
| Two browser tests share one stack and database | They use unique names, so they do not collide; the data of earlier runs stays |
| No load test in CI, no mutation or property-based tests, no contract tests | Out of scope for the minimum; `backend/scripts/load_test.py` measures the live-update delay with 36 users (6 teams of 6) against a deployment, run by hand |
| Event days 2–7 are tested through the API; the browser test only plays day 1 | Events are applied by the facilitator and covered by `tests/api/test_events.py` |
| No browser test covers drag and drop, export, pause and correction, refactoring, the timer, the dashboard, the survey or the administration screen | They are covered by API tests (for example `tests/api/test_export.py`, `test_pause_and_correction.py`, `test_refactoring.py`) and component tests (`BoardView.test.tsx`); a browser test for each is a planned addition |
| Live updates within 2 s (US-04, US-21) are not measured in CI | The version endpoints and their triggers are tested through the API; `backend/scripts/load_test.py` measures p50/p95 with 36 users and exits with 1 above 2 s (`uv run python scripts/load_test.py --base-url https://agilesim.onrender.com/api/v1`) |
| LegoScrum (simplified phase 2) has one browser test, from the facilitator's side only; no browser test of the player's sprint page or of a whole three-sprint game | The rules (capacity, phases, review, velocity, access) are tested through the API in `tests/api/test_scrum.py`; the player's page and every panel have component tests; the end of the game is covered by `test_the_game_ends_after_the_last_retrospective` |
| The tone at the end of a LegoScrum phase (US-31) is not heard by any test | Browsers allow sound only after a user gesture, so the tone is optional; the tests check the visual "Time is up" and the `aria-live` message, and that a refused `AudioContext` does not break the page |
| The AI assistant's answers are not judged by an automatic quality test | Tests check the mechanics with a scripted model; the quality of real answers is checked by hand in live rounds ([ai-assistant.md](ai-assistant.md#dialogue-examples)) and by the facilitator's approval of drafts |
