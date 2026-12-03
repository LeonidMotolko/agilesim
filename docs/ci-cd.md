# CI/CD pipeline

AgileSim is built, checked and tested by GitHub Actions on every push and pull request. A commit
on `main` whose checks pass is published as a versioned Docker image and deployed to Render
automatically. Nothing is built, uploaded or deployed by hand.

Contents: [Diagram](#pipeline-diagram) · [Tool](#tool) · [Stages](#what-is-automated-and-why) ·
[Artifacts](#artifacts) · [Environments](#environments) · [Workflows](#workflows) ·
[Quality gates](#quality-and-error-handling) · [Deployment](#deployment) ·
[Security](#security) · [Requirements map](#requirements-map) ·
[Evidence](#evidence-pipeline-runs) · [Limits](#known-limits)

## Pipeline diagram

```mermaid
flowchart LR
    commit["Commit<br/>(pre-commit: ruff,<br/>gitleaks, message)"] --> trigger["push / pull request /<br/>manual run"]
    trigger --> checks["1. Code checks<br/>ruff · ty · ESLint ·<br/>Prettier · tsc"]
    checks --> build["2. Build<br/>Vite bundle ·<br/>Docker images"]
    build --> tests["3. Tests<br/>pytest (255) · Vitest (59)<br/>smoke · Playwright e2e (24)"]
    tests --> security["4. Security<br/>pip-audit · pnpm audit"]
    security --> artifacts["5. Artifacts<br/>reports · dist/ ·<br/>image on ghcr.io"]
    artifacts -->|"main only,<br/>all checks green"| deploy["6. Deploy<br/>Render builds the image,<br/>migrates the database"]
    deploy --> health{"/api/health/db<br/>OK?"}
    health -->|yes| live(("Production<br/>agilesim.onrender.com"))
    health -->|no| keep["old version<br/>keeps serving"]
```

The stages run in parallel jobs where they do not depend on each other; every job fails the
pipeline on the first error, and Render deploys only a commit whose checks all passed.

## Tool

**GitHub Actions**, because the code is on GitHub: workflows are YAML files in the repository,
versioned with the code, run on hosted Ubuntu runners for free, show the result on every commit
and pull request, and can publish to GitHub Container Registry with a token the job gets
automatically. **Render** is the hosting: it reads `render.yaml` (infrastructure as code) and
deploys after the GitHub checks pass. **pre-commit** runs fast checks before a commit is made.

| File | Purpose |
| --- | --- |
| `.github/workflows/backend.yml` | Backend: lint, types, tests with coverage, generated files, dependency audit |
| `.github/workflows/frontend.yml` | Frontend: lint, format, types, tests, build, dependency audit |
| `.github/workflows/compose.yml` | Containers: build, run and test the stack and the production image; publish the image |
| `.github/workflows/e2e.yml` | Browser tests against the whole running stack |
| `render.yaml` | Production environment: web service, database, environment variables, deploy rule |
| `Dockerfile`, `docker-compose.yml` | The production image (multi-stage) and the multi-service local/test stack |
| `.pre-commit-config.yaml` | Local checks before a commit |

## What is automated and why

| # | Stage | Tools | Why |
| --- | --- | --- | --- |
| 1 | Code checks | ruff (lint and format), ty (types) for Python; ESLint, Prettier, `tsc` for TypeScript | Style and type errors are found in seconds, before a reviewer or a test sees them |
| 2 | Build | `pnpm build` (Vite); `docker compose build`; `docker build` of the root `Dockerfile` | Proves the code compiles and the images build exactly as production builds them |
| 3a | Unit and integration tests | pytest with a real PostgreSQL 17 (255 tests, coverage gate 80 %); Vitest (59 tests) | The game rules, API, database constraints and UI components are checked on every change |
| 3b | Smoke tests of containers | `compose.yml`: health checks, API, migrated schema, limited database role, nginx proxy; the production image plays a game | A green build is not enough: the containers must start and work together |
| 3c | End-to-end tests | pytest + Playwright, Chromium, 24 tests on the running stack | The main user journeys work in a real browser |
| 4 | Security analysis | pip-audit (Python runtime dependencies), `pnpm audit --prod --audit-level=high` | Known vulnerabilities in dependencies stop the pipeline |
| 5 | Artifacts | JUnit and coverage reports, frontend `dist/`, e2e report, Docker image on ghcr.io | Results can be downloaded and inspected; the image is versioned by commit |
| 6 | Deploy | Render, triggered by a green commit on `main`; database migrations run in the container before the web process | Production always runs a tested commit, with no manual step |

Generated files are also checked: `docs/schema.sql` must equal the schema the migrations produce,
and `db/demo/demo_data.sql` must equal what the generator script produces.

## Artifacts

| Artifact | Produced by | Where to find it | Kept |
| --- | --- | --- | --- |
| `backend-reports`: `junit.xml`, `coverage.xml`, `schema.sql` | `backend` workflow, also when tests fail | Run page → Artifacts | 90 days (GitHub default) |
| Test summary (tests passed/failed/skipped, coverage) | `backend` workflow, step "Test report" | Run page → Summary | with the run |
| `frontend-dist`: the production bundle | `frontend` workflow, step "Upload build output" | Run page → Artifacts | 90 days |
| `e2e-reports`: JUnit, screenshots and Playwright traces of failed tests | `e2e` workflow | Run page → Artifacts | 90 days |
| Docker image `ghcr.io/leonidmotolko/agilesim`, tags `sha-<full commit>`, `<date>-<short sha>`, `latest` | `compose` workflow, job "publish image", commits on `main` only | Repository → Packages | until deleted |
| Running release | Render | https://agilesim.onrender.com | latest green commit of `main` |

## Environments

| Environment | What it is | How it is created | Data |
| --- | --- | --- | --- |
| **Development** | A developer's machine: `docker compose up` (PostgreSQL, backend, nginx + frontend) or the dev servers (`uv run uvicorn`, `pnpm dev`) | `docker-compose.yml`, `.env` from `.env.example` | Local database, demo data on request |
| **Test (CI)** | Short-lived GitHub runners: PostgreSQL service containers, the Compose stack, the production image | The workflows, on every push and pull request; destroyed after the run | Throw-away databases, demo data, random test accounts |
| **Production** | Render web service (Docker) + Render PostgreSQL, Frankfurt | `render.yaml` Blueprint; deployed from `main` | Real games; backlog cards loaded once at the first start |

`dev` is the integration branch and is checked by the same workflows as `main`; only `main` is
deployed. A pull request is the "staging" check: it runs the full pipeline, including the
production image, before anything reaches `main`.

## Workflows

### backend

Triggers: push to `main`/`dev` and pull requests that change `backend/`, `db/demo/` or the
workflow; manual run. Cache: `astral-sh/setup-uv` with `enable-cache`.

Job **lint, types, tests** (with a PostgreSQL 17 service container): install, `ruff check`,
`ruff format --check`, `ty check`, `pytest` with coverage (fails below 80 %), test summary,
schema and demo data checks, upload of `backend-reports`.
Job **dependency audit**: `pip-audit` of the runtime dependencies.

### frontend

Triggers: push to `main`/`dev` and pull requests that change `frontend/`; manual run. Cache:
`actions/setup-node` with `cache: pnpm`; install with `--frozen-lockfile`, so the build uses
exactly the locked versions. Steps: ESLint, Prettier, `tsc`, Vitest, `vite build`,
`pnpm audit`, upload of `frontend-dist`.

### compose

Triggers: changes to the code, Docker files, Compose file, `render.yaml` or database scripts;
manual run.

- **build and smoke test**: builds the images, waits for the health checks and tests the running
  stack (see stage 3b). Prints the container logs when a step fails, and always tears down.
- **all-in-one image**: builds the root `Dockerfile`, starts it with a database, waits until it
  answers `/api/health/db`, opens the app, calls the API and plays a game through one address.
- **publish image (ghcr.io)**: only for pushes to `main`, and only after the two jobs above
  passed. Builds the image with layer caching and pushes it with version tags.

### e2e

Triggers: like `backend` and `frontend` together. Starts the Compose stack, loads the backlog
cards, installs Chromium, runs the browser tests, uploads `e2e-reports`, prints logs on failure.

All workflows have `permissions: contents: read` (the publish job adds `packages: write`) and
`concurrency` with `cancel-in-progress`, so a newer push cancels an older run of the same branch.

## Quality and error handling

| Gate | The pipeline fails when |
| --- | --- |
| ruff, ty, ESLint, Prettier, `tsc` | any finding |
| pytest, Vitest, Playwright | any failed test |
| Coverage | backend line coverage below 80 % (`fail_under` in `backend/pyproject.toml`) |
| pip-audit, `pnpm audit` | a known vulnerability (frontend: high or critical) |
| Lockfile | `package.json` and `pnpm-lock.yaml` disagree |
| Generated files | `schema.sql` or `demo_data.sql` differs from the generated one |
| Smoke tests | a container is unhealthy, or an endpoint answers wrongly |
| Publish | the smoke tests of the same commit failed (the job does not start) |
| Deploy | a check of the `main` commit failed (Render does not deploy), or the new version does not pass `/api/health/db` (Render keeps the old version) |

Reports in CI: the backend run summary shows the number of tests (passed, failed, skipped), the
failing test names and the coverage; the pytest log prints coverage per file; the Vitest log
prints the number of tests per file; the linter steps print every finding with file and line.
Each step has a descriptive name, so the failed stage is visible on the run page.

## Deployment

1. A pull request from `dev` is merged into `main`.
2. GitHub Actions runs all checks on the merge commit; `compose` publishes the image to ghcr.io.
3. When the checks pass, Render builds the `Dockerfile` (multi-stage: Node builds the frontend,
   uv installs the backend, the runtime image has neither and runs as a non-root user).
4. The container applies the database migrations, loads the backlog cards once if the
   database has none, and starts the web process without the migration credentials.
5. Render waits for `/api/health/db` and only then moves traffic to the new version; until then
   the old version keeps serving (no downtime). A failed health check cancels the deploy.

**Rollback:** in the Render dashboard, "Rollback" to an earlier deploy; or revert the commit on
`main`, which goes through the same pipeline. Setup and free-plan limits:
[deployment.md](deployment.md).

## Security

| Secret | Where it lives |
| --- | --- |
| Production database URLs | Render, taken from the database (`fromDatabase` in `render.yaml`) |
| JWT signing key in production | Render, generated once (`generateValue: true`); the app refuses the default key outside development |
| Registry login in CI | `secrets.GITHUB_TOKEN`, created by GitHub for each job and valid only during it |
| JWT key in CI | generated per run (`openssl rand`), never written down |
| Test databases in CI | service containers that accept local connections without a password; they exist only inside the job |
| Local passwords | `.env` (git-ignored); `.env.example` has placeholders only |

No password, token or key is written in the code or in the YAML files. Static analysis:
pip-audit and `pnpm audit` in CI; `gitleaks` and `detect-private-key` in pre-commit; ruff with
the bandit rules (`S`) for Python security issues.

## Requirements map

Course requirements for CI/CD (Knowledge Base, "CI/CD") and the diploma application (*an
automated pipeline that builds, tests (pytest) and deploys the application on every push, GitHub
Actions*).

### Minimum

| Requirement | Where it is implemented | How to check |
| --- | --- | --- |
| Pipeline diagram build → tests → artifacts → deploy | [Pipeline diagram](#pipeline-diagram) | This document |
| Description of the tool | [Tool](#tool) | This document |
| What is automated and why | [What is automated and why](#what-is-automated-and-why) | This document |
| List of artifacts | [Artifacts](#artifacts) | Artifacts of any run; Packages of the repository |
| Environments | [Environments](#environments) | This document |
| CI stage: code checks (lint, format) | ruff, ESLint, Prettier, ty, `tsc` in `backend.yml`, `frontend.yml` | Steps "Lint", "Format check", "Type check" of a run |
| CI stage: build | `frontend.yml` "Build"; `compose.yml` image builds | Steps "Build", "Build and start the stack", "Build the image" |
| CI stage: unit tests (+ e2e, integration) | pytest, Vitest, Playwright | Steps "Unit tests (pytest)", "Unit tests (vitest)", workflow `e2e` |
| CD: deploy to a cloud | Render, `render.yaml`, `autoDeployTrigger: checksPass` | Merge into `main` → new deploy on https://agilesim.onrender.com |
| Starts on push, pull request, manually | `on: push`, `pull_request`, `workflow_dispatch` in every workflow | [Actions](https://github.com/LeonidMotolko/agilesim/actions): "Run workflow" button; runs on every PR |
| Dependency caching | uv cache (`setup-uv`), pnpm store (`setup-node cache: pnpm`), Docker layers (`cache-from: type=gha`) | "Post" cache steps in run logs |
| Produces artifacts | reports, `dist/`, Docker image | [Artifacts](#artifacts) |
| Fails on build or test errors | every step; coverage gate | [Failed runs](#failed-runs) |
| Clear stage logs; number of tests and linter results | named steps; run summary of `backend`; Vitest and linter output | Summary and logs of a run |
| Deployment errors handled | Render deploys only green commits; health check `/api/health/db`; CI waits for the containers to become healthy | `render.yaml`; `compose.yml` steps |
| Secrets in secure storage, none in code or YAML | Render environment, `GITHUB_TOKEN`, generated per run | [Security](#security); the workflows contain no literal password, token or key |
| Static security analysis | pip-audit, `pnpm audit` | Job "dependency audit"; step "Dependency audit" |
| No manual uploads, no single-command pipeline, tests present, pipeline documented | multi-stage workflows, automatic publish and deploy, this document | Workflows and this document |

### Maximum (at least two directions)

| Direction | Done | Where |
| --- | --- | --- |
| 1. Advanced CD | Zero-downtime deploy (traffic moves after the health check), rollback, automatic database migration in CD | [Deployment](#deployment); `python -m agilesim.db.migrate` runs before the web process |
| 2. Containerization | Docker multi-stage build (3 stages, non-root runtime); Docker Compose with several services (PostgreSQL, backend, nginx + frontend), tested in CI | `Dockerfile`, `docker-compose.yml`, `compose.yml` |
| 3. Observability (part) | Containers auto-tagged with versions (commit SHA, date) on ghcr.io; structured JSON logs with a request id in the app | job "publish image"; `backend/agilesim/core/logging.py` |
| 4. Quality gates | Test coverage gate 80 % (current 96 %); a successful pipeline is required before merge (project rule) | `backend/pyproject.toml`; [CONTRIBUTING.md](../CONTRIBUTING.md) |
| 5. Infrastructure as code | The production environment (service, database, variables, deploy rule) is created from the versioned `render.yaml` Blueprint | `render.yaml` |

## Evidence: pipeline runs

### Successful runs

The release merge of 2 December 2026 (`Merge pull request #33`) on `main`, all green, then
deployed by Render:

| Workflow | Run |
| --- | --- |
| backend | https://github.com/LeonidMotolko/agilesim/actions/runs/46848761267 |
| compose | https://github.com/LeonidMotolko/agilesim/actions/runs/46848761053 |
| e2e | https://github.com/LeonidMotolko/agilesim/actions/runs/46848761197 |
| frontend (last change of `frontend/` on `main`, PR #29) | https://github.com/LeonidMotolko/agilesim/actions/runs/46685591740 |

### Failed runs

Real failures on pull requests; each stopped the merge until it was fixed:

| Date | Workflow, step | What it caught | Run |
| --- | --- | --- | --- |
| 27.11.2026 | backend, "Unit tests (pytest)" | 1 of 253 tests failed: a test helper added a team after the game had started, which a new rule now rejects | https://github.com/LeonidMotolko/agilesim/actions/runs/46073311076 |
| 22.11.2026 | frontend, "Unit tests (vitest)" | `useAsync` test timed out: `reload()` did not wait for the new data | https://github.com/LeonidMotolko/agilesim/actions/runs/44970344232 |
| 21.11.2026 | compose, "Build and start the stack" | The backend image did not build: a lock file pointed to a package index that CI cannot reach | https://github.com/LeonidMotolko/agilesim/actions/runs/44962345272 |
| 15.11.2026 | backend, "Type check (ty)" | Wrong argument type in the demo data generator | https://github.com/LeonidMotolko/agilesim/actions/runs/43763682147 |
| 14.11.2026 | backend, "docs/schema.sql is up to date" | The committed schema did not match the migrations | https://github.com/LeonidMotolko/agilesim/actions/runs/43651615517 |

From the run history at the time of writing: about 180 runs, 15 of them failed and 5 were
cancelled by a newer push.

## Known limits

| Limit | Why, and the plan |
| --- | --- |
| Render builds its own image from the repository instead of pulling the one on ghcr.io | Both are built from the same commit and `Dockerfile`; deploying the registry image would need registry credentials on Render |
| No separate staging server | The free plan allows one web service; pull requests run the full pipeline, including the production image, instead |
| `backend/uv.lock` is not committed yet | Planned: commit it and switch to `uv sync --locked` (marked `TODO(lock)` in `backend.yml`) |
| No notifications to a chat, no external monitoring (Prometheus, Grafana) | Out of scope for one person; GitHub e-mails about failed runs |
| Free hosting sleeps after 15 minutes without requests | The first request then takes about a minute |
