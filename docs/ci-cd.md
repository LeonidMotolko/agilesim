# CI/CD pipeline

AgileSim is built, checked and tested by GitHub Actions on every push and pull request that touches
the files a workflow watches; a fifth workflow scans the deployed site every week. A commit
on `main` is deployed to Render automatically once all its checks pass, and its Docker image is
published to GitHub Container Registry once the container tests of the same commit pass. Nothing
is built, uploaded or deployed by hand.

Contents: [Diagram](#pipeline-diagram) · [Tool](#tool) · [Stages](#what-is-automated-and-why) ·
[Artifacts](#artifacts) · [Environments](#environments) · [Workflows](#workflows) ·
[Quality gates](#quality-and-error-handling) · [Deployment](#deployment) ·
[Security](#security) · [Requirements map](#requirements-map) ·
[Evidence](#evidence-pipeline-runs) · [Limits](#known-limits)

## Pipeline diagram

```mermaid
flowchart TD
    trigger["push / pull request / manual run<br/>(local pre-commit: ruff, gitleaks)"]
    trigger --> backend["backend workflow<br/>ruff · ty · pytest + coverage gate ·<br/>generated files · pip-audit"]
    trigger --> frontend["frontend workflow<br/>ESLint · Prettier · tsc · Vitest ·<br/>Vite build · pnpm audit"]
    trigger --> compose["compose workflow<br/>build images · smoke tests ·<br/>production image loads the backlog, starts a game"]
    trigger --> e2e["e2e workflow<br/>Compose stack · Playwright"]
    compose -->|"main only"| publish["publish image<br/>ghcr.io, tags: SHA, date, latest"]
    backend & frontend & compose & e2e -->|"main, all checks green"| deploy["Render deploy<br/>build Dockerfile, migrate database"]
    deploy --> health{"/api/health/db OK?"}
    health -->|yes| live(("Production<br/>agilesim.onrender.com"))
    health -->|no| keep["old version keeps serving"]
    weekly["every Monday / manual run"] --> zap["zap workflow<br/>passive ZAP baseline scan"]
    zap -.->|scans| live
```

There are five workflows. The four started by a push or pull request (`backend`, `frontend`,
`compose`, `e2e`) run in parallel and are the checks of a commit. The fifth, `zap`, is not started
by commits: it scans the deployed site every Monday and on demand. Inside each workflow the steps
run in order (checks, build, tests, audit, artifacts), and the first error fails the workflow. Render deploys only a commit
whose checks all passed. The ghcr.io image waits only for the container tests of its own workflow
(GitHub cannot make a job wait for other workflows); it is an extra artifact, not what Render runs.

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
| `.github/workflows/zap.yml` | OWASP ZAP baseline scan of the deployed site (weekly and on demand) |
| `.zap/rules.tsv` | ZAP rules that fail the scan: clickjacking, `nosniff` and CSP headers |
| `render.yaml` | Production environment: web service, database, environment variables, deploy rule |
| `Dockerfile`, `docker-compose.yml` | The production image (multi-stage) and the multi-service local/test stack |
| `.pre-commit-config.yaml` | Local checks before a commit |

## What is automated and why

| # | Stage | Tools | Why |
| --- | --- | --- | --- |
| 1 | Code checks | ruff (lint and format), ty (types) for Python; ESLint, Prettier, `tsc` for TypeScript | Style and type errors are found in seconds, before a reviewer or a test sees them |
| 2 | Build | `pnpm build` (Vite); `docker compose build`; `docker build` of the root `Dockerfile` | Proves the code compiles and the images build exactly as production builds them |
| 3a | Unit and integration tests | pytest with a real PostgreSQL 17 (coverage gate 80 %); Vitest. Current numbers: [testing.md](testing.md#numbers) | The game rules, API, database constraints and UI components are checked on every change |
| 3b | Smoke tests of containers | `compose.yml`: health checks, API, migrated schema, limited database role, nginx proxy; the production image loads the backlog by itself (demo data off, as on Render) and starts a game | A green build is not enough: the containers must start and work together |
| 3c | End-to-end tests | pytest + Playwright, Chromium, on the running stack (count: [testing.md](testing.md#numbers)) | The main user journeys work in a real browser |
| 4 | Security analysis | pip-audit (Python runtime dependencies), `pnpm audit --prod --audit-level=high` | Known vulnerabilities in dependencies stop the pipeline |
| 5 | Artifacts | JUnit and coverage reports, frontend `dist/`, e2e report, Docker image on ghcr.io | Results can be downloaded and inspected; the image is versioned by commit |
| 6 | Deploy | Render, triggered by a green commit on `main`; database migrations run in the container before the web process | Production always runs a commit whose checks passed, with no manual step |

Generated files are also checked: `docs/schema.sql` must equal the schema the migrations produce,
and `db/demo/demo_data.sql` and `db/demo/backlog.sql` must equal what the generator script
produces (`generate_demo_data.py` and `generate_demo_data.py --backlog`).

## Artifacts

| Artifact | Produced by | Where to find it | Kept |
| --- | --- | --- | --- |
| `backend-reports`: `junit.xml`, `coverage.xml`, `schema.sql` | `backend` workflow, also when tests fail | Run page → Artifacts | 90 days (GitHub default) |
| Test summary (tests passed/failed/skipped, coverage) | `backend` workflow, step "Test report" | Run page → Summary | with the run |
| `frontend-dist`: the production bundle | `frontend` workflow, step "Upload build output" | Run page → Artifacts | 90 days |
| `e2e-reports`: JUnit, screenshots and Playwright traces of failed tests | `e2e` workflow | Run page → Artifacts | 90 days |
| `zap-report`: HTML, JSON and Markdown report of the ZAP baseline scan | `zap` workflow | Run page → Artifacts | 90 days |
| Docker image `ghcr.io/leonidmotolko/agilesim`, tags `sha-<full commit>`, `<date>-<short sha>`, `latest` | `compose` workflow, job "publish image", commits on `main` only, after the smoke tests and the production image test of that commit | Repository → Packages | until deleted |
| Running release | Render | https://agilesim.onrender.com | latest green commit of `main` |

## Environments

| Environment | What it is | How it is created | Data |
| --- | --- | --- | --- |
| **Development** | A developer's machine: `docker compose up` (PostgreSQL, backend, nginx + frontend) or the dev servers (`uv run uvicorn`, `pnpm dev`) | `docker-compose.yml`, `.env` from `.env.example` | Local database; the backlog and the demo sessions loaded with `psql` ([database.md](database.md#test-data)) |
| **Test (CI)** | Short-lived GitHub runners: PostgreSQL service containers, the Compose stack, the production image | The workflows, on every push and pull request; destroyed after the run | Throw-away databases; demo data in the Compose stack, the backlog file alone in the production image (as on Render); random test accounts |
| **Production** | Render web service (Docker) + Render PostgreSQL, Frankfurt | `render.yaml` Blueprint; deployed from `main` | Real games only. The backlog (`db/demo/backlog.sql`: 18 cards, the start board, the emergency card) is loaded once at the first start; no demo sessions (`AGILESIM_LOAD_DEMO_DATA=false`; migration 0013 removed the old ones) |

`dev` is the integration branch of the documented flow and is checked by the same workflows as
`main`; it is not used at the moment (see [Deployment](#deployment)). Only `main` is deployed. A
pull request is the "staging" check: it runs the full pipeline, including the production image,
before anything reaches `main`.

## Workflows

### backend

Triggers: push to `main`/`dev` and pull requests that change `backend/`, `db/demo/`,
`docs/schema.sql`, `docs/database.md` (both are checked by this workflow: the schema diff and
`tests/db/test_data_dictionary.py`) or the workflow; manual run. Cache: `astral-sh/setup-uv`
with `enable-cache`.

Job **lint, types, tests** (with a PostgreSQL 17 service container): install, `ruff check`,
`ruff format --check`, `ty check`, `pytest` with coverage (fails below 80 %), test summary,
schema, demo data and backlog checks, upload of `backend-reports`.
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
- **all-in-one image**: builds the root `Dockerfile` and starts it with an empty database and
  the production settings of `render.yaml` (`AGILESIM_APP_ENV=production`,
  `AGILESIM_LOAD_DEMO_DATA=false`), so the cards can only come from `db/demo/backlog.sql` in the
  image, as on a new Render database. It waits until the site answers `/api/health/db`, checks
  that the container log says `backlog loaded` and loaded no demo data, opens the app, calls the
  API and starts a game through one address.
- **publish image (ghcr.io)**: only for pushes to `main`, and only after the two jobs above
  passed. Builds the image with layer caching and pushes it with version tags. It does not wait
  for the `backend`, `frontend` and `e2e` workflows, which run at the same time.

### e2e

Triggers: push to `main`/`dev` and pull requests that change `backend/`, `frontend/`, `db/`,
`docker-compose.yml` or the workflow; manual run. Starts the Compose stack, loads the demo data
(it brings the backlog cards), installs Chromium, runs the browser tests, uploads `e2e-reports`, prints logs on failure.
`test_accessibility.py` downloads axe-core from cdnjs and fails on serious or critical WCAG
2.2 AA problems (NFR-07).

### zap

Triggers: every Monday at 04:17 UTC and on demand (with another address if needed). Wakes the
Render service, runs `zap-baseline.py` from the `ghcr.io/zaproxy/zaproxy:stable` image (a passive
scan: spider and response checks, no attacks), writes the report to the job summary and uploads
`zap-report`. Missing clickjacking, `nosniff` or Content Security Policy headers fail the job
(`.zap/rules.tsv`); the other findings are warnings (NFR-05). Scope: the spider does not run
JavaScript (no `-j`), so the scan covers the pages and their headers, not the `/api/v1` calls the
app makes; an active scan of production is not run because it would write data. The schedule
runs on the default branch (`main`); start a run by hand with *Actions → zap → Run workflow* or
`gh workflow run zap.yml`, and the report is the `zap-report` artifact of that run.

First run, 12 December 2026, against https://agilesim.onrender.com
([run 48975171369](https://github.com/LeonidMotolko/agilesim/actions/runs/48975171369)): 0 FAIL,
62 PASS, 6 warnings, none of high risk: cache-control directives (10015), storable content
(10049), `style-src 'unsafe-inline'` in the CSP (10055, kept for the styles React sets at run time),
"modern web application" (10109, informational), no Subresource Integrity on the Google Fonts
stylesheet (90003; the fonts are served by the site since 23 December) and no Cross-Origin-Embedder-Policy (90004). NFR-05 asks for no high-severity
finding, so it is met.

All workflows have `permissions: contents: read` (the publish job adds `packages: write`) and a
`concurrency` group. In `backend`, `frontend`, `compose` and `e2e` it has `cancel-in-progress`, so
a newer push cancels an older run of the same branch; in `zap` a second scan waits for the first.

## Quality and error handling

| Gate | The pipeline fails when |
| --- | --- |
| ruff, ty, ESLint, Prettier, `tsc` | any finding |
| pytest, Vitest, Playwright | any failed test |
| Coverage | backend line coverage below 80 % (`fail_under` in `backend/pyproject.toml`) |
| pip-audit, `pnpm audit` | a known vulnerability (frontend: high or critical) |
| Lockfile | `package.json` and `pnpm-lock.yaml` disagree, or `backend/uv.lock` is out of date with `pyproject.toml` (`uv sync --locked` in CI and in the Dockerfiles) |
| Generated files | `schema.sql`, `demo_data.sql` or `backlog.sql` differs from the generated one |
| Smoke tests | a container is unhealthy, an endpoint answers wrongly, or the production image did not load the backlog |
| Publish | the smoke tests or the production image test of the same commit failed (the job does not start) |
| Deploy | a check of the `main` commit failed (Render does not deploy), or the new version does not pass `/api/health/db` (Render keeps the old version) |

Reports in CI: the backend run summary shows the number of tests (passed, failed, skipped), the
failing test names and the coverage; the pytest log prints coverage per file; the Vitest log
prints the number of tests per file; the linter steps print every finding with file and line.
Each step has a descriptive name, so the failed stage is visible on the run page.

## Deployment

1. A pull request is merged into `main` with all checks green. The documented flow merges `dev`
   into `main` ([CONTRIBUTING.md](../CONTRIBUTING.md)); because of the defence deadline, feature
   and fix branches currently go straight to `main` (pull requests #53 to #67 so far) and `dev` is
   not used.
2. GitHub Actions runs all checks on the merge commit; `compose` publishes the image to ghcr.io
   after its own container tests.
3. When the checks pass, Render builds the `Dockerfile` (multi-stage: Node builds the frontend,
   uv installs the backend, the runtime image has neither and runs as a non-root user).
4. The container applies the database migrations, loads `db/demo/backlog.sql` once if the
   database has no cards (in production it stops with an error if there are no cards and the
   file is missing), and starts the web process without the migration credentials.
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
| Compose stack in CI (`compose`, `e2e`) | the workflows copy `.env.example`, whose passwords are public placeholders; the stack lives only inside the job |
| Local passwords | `.env` (git-ignored); `.env.example` has placeholders only |

No real password, token or key is written in the code or in the YAML files. Static analysis in CI:
pip-audit and `pnpm audit` (known vulnerabilities in dependencies) and ruff with the bandit rules
(`S`, security issues in Python code). `gitleaks` and `detect-private-key` run only in the local
pre-commit hook, not in CI.

Every response carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy` and `Permissions-Policy` (`agilesim/core/security_headers.py`); the pages also
get a Content Security Policy (scripts, styles and fonts only from the site) and, on Render, HSTS. nginx of Docker Compose sends the same page headers
(`frontend/nginx.conf`). The `zap` workflow checks them on the deployed site.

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
| Starts on push, pull request, manually | `on: push`, `pull_request`, `workflow_dispatch` in `backend`, `frontend`, `compose`, `e2e`; `zap`: `schedule` (weekly) and `workflow_dispatch` | [Actions](https://github.com/LeonidMotolko/agilesim/actions): "Run workflow" button; runs on every PR |
| Dependency caching | uv cache (`setup-uv`), pnpm store (`setup-node cache: pnpm`), Docker layers in the publish job (`cache-from: type=gha`) | "Post" cache steps in run logs |
| Produces artifacts | reports, `dist/`, Docker image | [Artifacts](#artifacts) |
| Fails on build or test errors | every step; coverage gate | [Failed runs](#failed-runs) |
| Clear stage logs; number of tests and linter results | named steps; run summary of `backend`; Vitest and linter output | Summary and logs of a run |
| Deployment errors handled | Render deploys only green commits; health check `/api/health/db`; CI waits for the containers to become healthy | `render.yaml`; `compose.yml` steps |
| Secrets in secure storage, none in code or YAML | Render environment, `GITHUB_TOKEN`, generated per run | [Security](#security); the workflows contain no literal password, token or key |
| Static security analysis | pip-audit, `pnpm audit`, ruff bandit rules | Job "dependency audit"; step "Dependency audit"; step "Lint (ruff)" |
| No manual uploads, no single-command pipeline, tests present, pipeline documented | multi-stage workflows, automatic publish and deploy, this document | Workflows and this document |

### Maximum (at least two directions)

| Direction | Done | Where |
| --- | --- | --- |
| 1. Advanced CD | Zero-downtime deploy (traffic moves after the health check), rollback, automatic database migration in CD | [Deployment](#deployment); `python -m agilesim.db.migrate` runs before the web process |
| 2. Containerization | Docker multi-stage build (3 stages, non-root runtime); Docker Compose with several services (PostgreSQL, backend, nginx + frontend), tested in CI | `Dockerfile`, `docker-compose.yml`, `compose.yml` |
| 3. Observability (part) | Containers auto-tagged with versions (commit SHA, date) on ghcr.io; structured JSON logs with a request id in the app | job "publish image"; `backend/agilesim/core/logging.py` |
| 4. Quality gates | Test coverage gate 80 % (96.8 % on 4 December 2026); a successful pipeline is required before merge (a project rule followed by hand; branch protection is not switched on) | `backend/pyproject.toml`; [CONTRIBUTING.md](../CONTRIBUTING.md) |
| 5. Infrastructure as code | The production environment (service, database, variables, deploy rule) is created from the versioned `render.yaml` Blueprint | `render.yaml` |

## Evidence: pipeline runs

### Successful runs

As of 4 December 2026: the last commit on `main`, `6df36e8` (pull request #59), all green, then
deployed by Render. The backend and e2e logs show `uv sync --locked`:

| Workflow | Run |
| --- | --- |
| backend | https://github.com/LeonidMotolko/agilesim/actions/runs/47425455580 |
| frontend | https://github.com/LeonidMotolko/agilesim/actions/runs/47425455408 |
| compose (smoke tests, production image, publish to ghcr.io) | https://github.com/LeonidMotolko/agilesim/actions/runs/47425455485 |
| e2e | https://github.com/LeonidMotolko/agilesim/actions/runs/47425455482 |

The earlier release merge of 3 December 2026 (`Merge pull request #44`, commit `5ef8008`):
[backend](https://github.com/LeonidMotolko/agilesim/actions/runs/47097738691),
[frontend](https://github.com/LeonidMotolko/agilesim/actions/runs/47097738676),
[compose](https://github.com/LeonidMotolko/agilesim/actions/runs/47097739008),
[e2e](https://github.com/LeonidMotolko/agilesim/actions/runs/47097738790).

### Failed runs

Real failures on pull requests; each stopped the merge until it was fixed:

| Date | Workflow, step | What it caught | Run |
| --- | --- | --- | --- |
| 27.11.2026 | backend, "Unit tests (pytest)" | 1 of 253 tests failed: a test helper added a team after the game had started, which a new rule now rejects | https://github.com/LeonidMotolko/agilesim/actions/runs/46073311076 |
| 22.11.2026 | frontend, "Unit tests (vitest)" | `useAsync` test timed out: `reload()` did not wait for the new data | https://github.com/LeonidMotolko/agilesim/actions/runs/44970344232 |
| 21.11.2026 | compose, "Build and start the stack" | The backend image did not build: a lock file pointed to a package index that CI cannot reach | https://github.com/LeonidMotolko/agilesim/actions/runs/44962345272 |
| 15.11.2026 | backend, "Type check (ty)" | Wrong argument type in the demo data generator | https://github.com/LeonidMotolko/agilesim/actions/runs/43763682147 |
| 14.11.2026 | backend, "docs/schema.sql is up to date" | The committed schema did not match the migrations | https://github.com/LeonidMotolko/agilesim/actions/runs/43651615517 |

From the run history on 4 December 2026, before the merges of that day: 251 runs, 17 of them
failed and 5 were cancelled by a newer push. These numbers are not refreshed after the patch of
5 December.

## Known limits

| Limit | Why, and the plan |
| --- | --- |
| Render builds its own image from the repository instead of pulling the one on ghcr.io | Both are built from the same commit and `Dockerfile`; deploying the registry image would need registry credentials on Render |
| The ghcr.io image does not wait for the `backend`, `frontend` and `e2e` workflows | A job cannot depend on another workflow; Render, which serves users, does wait for all checks |
| Branch protection is not switched on | "Merge only with green checks" is followed by hand; switching it on in the repository settings is planned |
| No separate staging server | The free plan allows one web service; pull requests run the full pipeline, including the production image, instead |
| Dependency updates are not automatic: `backend/uv.lock` and `frontend/pnpm-lock.yaml` pin every version, so a new release reaches the project only through `uv lock --upgrade` or `pnpm update` in a pull request | On purpose, after a new `opentelemetry-api` release broke every request on 4 December 2026 while the lock file was missing. CI and both Dockerfiles install exactly the lock files (`uv sync --locked`, `pnpm install --frozen-lockfile`) |
| No notifications to a chat, no external monitoring (Prometheus, Grafana) | Out of scope for one person; GitHub e-mails about failed runs |
| Free hosting sleeps after 15 minutes without requests | The first request then takes about a minute |
