# Frontend documentation

The frontend is a single-page application (SPA) in `frontend/`. It has two kinds of users:
the **facilitator**, who creates a game session and runs it day by day, and the **player**,
who joins a team with a six-character join code and plays the Startup Flow Kanban game.

Contents: [Stack and why](#stack-and-why) · [Architecture](#architecture) ·
[Routes](#routes) · [State](#state-management) · [API client](#api-client) ·
[User flows](#user-flows) · [Errors and loading](#errors-and-loading-states) ·
[Quality tools](#quality-tools) · [Tests](#tests) · [Folder structure](#folder-structure)

## Stack and why

| Choice | Why |
| --- | --- |
| **React 19** with function components and hooks | Component model fits the board (columns, cards, dice, panels). Hooks give reusable behaviour (`useAsync`, `useAction`) without a class hierarchy. The author knows it best, which lowers risk in a one-person project. |
| **TypeScript** (strict) | The API has 57 endpoints (plus 2 health checks) and many response shapes. Types in `src/types/api.ts` make a mismatch with the backend a compile error, not a bug found in a demo. |
| **Vite 7** | Fast dev server with a built-in proxy for `/api` (no CORS in development), production build in seconds. |
| **React Router 7** | Declarative routes, nested layouts and route guards (`RequireAuth`) with the standard library of the React ecosystem. |
| **Context + hooks, no Redux** | The only global state is "who is signed in". Everything else is data of one page and is loaded where it is shown. Redux would add code without removing any. See [State](#state-management). |
| **Own CSS** (`styles.css`, custom properties) | No UI library: the interface is small and has its own look (the "startup wall"), and a library would bring paid tiers or heavy bundles. Light and dark themes are a set of CSS variables. |
| **Vitest + Testing Library** | Same config as Vite, runs in milliseconds, tests what a user sees. |
| **ESLint + Prettier** | One style, checked in CI. |
| **nginx** in the production image | Serves the static bundle and proxies `/api/*` to the backend, so the browser talks to one origin. |

## Architecture

The code has four layers. A layer only calls the one below it.

```mermaid
flowchart TD
    subgraph Pages["pages/ — containers: one per route"]
      HomePage --- LoginPage --- RegisterPage --- JoinPage
      SessionsPage --- SessionPage --- PlayPage --- NotFoundPage
    end
    subgraph Components["components/ — reusable, mostly presentational"]
      Layout --- RequireAuth --- ErrorBoundary --- Toasts
      BoardView --- Dice --- DayStrip --- SortableTable
      TeamsPanel --- ParticipantsPanel --- EventsPanel --- ResultsPanel --- RoundsPanel
      TeamBoardViewer --- AssistantPanel --- StepBar --- CloseDayCheck --- DayTimer
      FormField --- ErrorBanner --- LoadingState --- ApiStatus
    end
    subgraph Hooks["hooks/ and state/ — behaviour"]
      useAsync["useAsync (load + reload on change)"] --- useAction["useAction (busy + error)"]
      useVersion["useVersion (asks for the version every 1 s)"]
      AuthContext["AuthContext (who is signed in)"]
    end
    subgraph Services["services/ and utils/ — no React"]
      api["api.ts (one function per endpoint)"] --> http["http.ts (fetch, errors, token)"]
      http --> storage["authStorage.ts (localStorage)"]
      validation["validation.ts"] --- errors["errors.ts"] --- table["table.ts"]
    end
    Pages --> Components
    Pages --> Hooks
    Components --> Hooks
    Hooks --> Services
    http -->|"/api/v1/*"| Backend[("FastAPI backend")]
```

- **Pages (containers)** own the data of a screen: they call `useAsync`, hold form state and pass
  plain props to components.
- **Components** are reused across pages. `FormField`, `ErrorBanner`, `LoadingState`,
  `SortableTable`, `Dice` and `BoardView` carry no knowledge of the API.
- **Hooks** hold behaviour that several pages share: loading with polling, running an action
  with a busy flag.
- **Services** have no React in them and are tested without a DOM: the HTTP client, the token
  store, the validation rules, the error texts and the table sort and filter functions.

## Routes

Defined in `src/App.tsx`. All pages sit in `Layout` (top bar with navigation and sign-out).

| Path | Page | Access | Purpose |
| --- | --- | --- | --- |
| `/` | `HomePage` | public | Landing page with the two ways in: facilitator or player |
| `/login` | `LoginPage` | public | Facilitator sign-in |
| `/register` | `RegisterPage` | public | Create a facilitator account |
| `/join` | `JoinPage` | public | Player enters join code, picks a team, gives a display name and consent |
| `/sessions` | `SessionsPage` | facilitator | List and create game sessions |
| `/admin` | `AdminPage` | facilitator listed in `AGILESIM_ADMIN_EMAILS` | Accounts, all sessions, deletion of participant data and finished sessions (US-28) |
| `/sessions/:sessionId` | `SessionPage` | facilitator | Teams, start, next day, events, AI assistant, live team boards, results. "Close day" first checks for open steps: an event that is still waiting (US-11) and, at the end of day 4, the WIP limits of Round 2 (US-15, switched on by default); `CloseDayCheck` asks before skipping. A button switches the limits on from day 4; from day 5 they stay on (US-15). The step bar (`StepBar`) says what to do now, disables "Close day" while the event of the day waits, and opens the rule of the step. |
| `/play` | `PlayPage` | player | The team board: dice, spend points, move cards, events of the day |
| `*` | `NotFoundPage` | public | Unknown address |

`RequireAuth` guards the facilitator and player routes. Without a session it redirects to
`/login` (facilitator) or `/join` (player) and remembers the page to return to. With the wrong
role it shows "You do not have access to this page." (the client side of HTTP 403).

## State management

| Kind | Where | Example |
| --- | --- | --- |
| **Global** | `AuthContext` (+ `localStorage` through `authStorage.ts`) | Token, role, player, rejoin token. Survives a page reload. |
| **Server data** | `useAsync` in the page that shows it | Session, teams, board, events, results. Reloaded after an action and when the server's version of the data changes (see Live updates). |
| **Local** | `useState` in the component | Form fields, which table column is sorted, the search text |

**Why no Redux or Zustand:** the data of one screen is not needed by another. Two screens never
edit the same object at once, and polling keeps each screen fresh. A store would only copy
server data into a second place and then need synchronising. The one thing every screen needs,
the signed-in user, is a few lines of Context.

**Live updates (US-04, US-21):** the board is shared by a team's players and watched by the
facilitator. `useVersion` asks `GET /teams/{id}/version` (player page) or
`GET /sessions/{id}/version` (facilitator page) every second (`VERSION_POLL_MS`). The answer is a
short string that database triggers change whenever something visible changes (migration 0013).
The page passes it to `useAsync` as `refreshKey`, so the data is fetched again only after a
change, plus a slow safety reload every 15 s (`SAFETY_POLL_MS`). A change therefore appears
within about one second plus one request, which meets the BA target of 2 s in principle; there
is no load test in CI; `backend/scripts/load_test.py` measures it with 36 users against a
deployment. This is a stated deviation from the BA
architecture, which planned a WebSocket channel: polling a version needs no extra server
process and works through the free host's proxy. Polling is silent: it does not flash a
loading state. Requests are cancelled with `AbortController` when the page closes.

## API client

`src/services/` is the only code that talks to the network.

- `http.ts` — `request(method, path, { body, auth, signal })`. Adds `Authorization: Bearer …`,
  sends JSON, parses the answer, and turns every failure into an `ApiError`
  (`status`, `code`, `message`, `details`). A refused connection becomes status `0`,
  code `network_error`. A `401` with a token fires the `agilesim:unauthorized` event, and
  `AuthContext` signs the user out.
- `api.ts` — one typed function per endpoint, so a page never builds a URL:

| Function | Endpoint |
| --- | --- |
| `register`, `login`, `authMe` | `POST /auth/register`, `POST /auth/login`, `GET /auth/me` (`is_admin`) |
| `listSessions`, `createSession`, `getSession`, `updateSettings` | `GET/POST /sessions`, `GET /sessions/{id}`, `PATCH /sessions/{id}/settings` (the AI opt-in) |
| `sessionVersion`, `teamVersion`, `dashboard` | `GET /sessions/{id}/version`, `GET /teams/{id}/version` (live updates), `GET /sessions/{id}/dashboard` (all teams, US-21) |
| `listTeams`, `createTeam`, `teamsByJoinCode` | `GET/POST /sessions/{id}/teams`, `GET /join/{code}/teams` |
| `join`, `rejoin` | `POST /join`, `POST /rejoin` |
| `listParticipants`, `assignTeam`, `me` | `GET /sessions/{id}/participants`, `PUT …/participants/{pid}/team` (US-03), `GET /participants/me` (a waiting player learns the team) |
| `refactor` | `POST /teams/{tid}/refactor` (US-14: the whole Development roll of the technical-debt day; later rolls +1) |
| `pause`, `correctCard` | `POST /sessions/{id}/pause`, `POST /teams/{tid}/cards/{cid}/correct` (US-06: manual correction with a comment) |
| `setTimer` | `POST /sessions/{id}/timer` (advisory day timer, Q14; 0 stops it) |
| `step`, `openHelp` | `GET /sessions/{id}/step` (the step bar, US-32), `POST …/help` (counts a help opening) |
| `rounds` | `GET /sessions/{id}/rounds`: Retrospective 1 and both rounds side by side (US-22) |
| `exportLog` | `GET /sessions/{id}/export.xlsx` or `…/export.csv` (file with the access token, saved by `saveFile`) |
| `startGame`, `nextDay`, `setWipLimits`, `results` | `POST /sessions/{id}/start`, `…/next-day` (`dismiss_event_ids`: only the events the facilitator saw are dismissed), `…/wip-limits`, `GET …/results` |
| `mySurvey`, `answerSurvey`, `surveyResults`, `exportSurvey` | `GET/POST /participants/me/survey`, `GET /sessions/{id}/survey`, `…/survey.csv` (US-25) |
| `listEvents`, `createEvent`, `applyEvent`, `dismissEvent` | `…/events`, `…/events/{id}/apply`, `…/dismiss` |
| `board`, `flow`, `teamFeedback` | `GET /teams/{id}/board`, `GET /teams/{id}/flow`, `GET /teams/{id}/feedback` (approved retrospective feedback) |
| `rollDie`, `spend`, `moveCard` | `POST /teams/{id}/dice`, `…/spend` (`help: true` for help to another stage), `…/cards/{card}/move` |
| `assistantStatus`, `assistantChat`, `proposeEvent`, `retroDraft`, `reviewDraft` | `GET /assistant/status`, `POST /sessions/{id}/assistant/chat`, `…/event-proposal`, `…/retro`, `…/drafts/{draft}/review` (with the edited text) ([ai-assistant.md](ai-assistant.md)) |
| `adminFacilitators`, `setFacilitatorActive`, `adminSessions`, `adminParticipants`, `deleteParticipant`, `deleteSession` | `GET /admin/facilitators`, `PUT …/{id}/active`, `GET /admin/sessions`, `GET /admin/sessions/{id}/participants`, `DELETE /admin/participants/{id}`, `DELETE /admin/sessions/{id}` (US-28) |

- Responses are typed in `src/types/api.ts` (mirrors the backend schemas).
- Moves and spends carry a client-made `request_id` (`newRequestId()`); the server ignores a
  repeated id, so a double click or a retry cannot play a turn twice.
- The full, always current API description is the backend's OpenAPI page: `/api/docs` on the
  live site and in the all-in-one image, `http://localhost:8000/docs` when the backend runs on
  its own.
- No secrets in code: the base path is `/api/v1`, and the token is only in `localStorage`
  after sign-in.

## User flows

### Facilitator

```mermaid
flowchart LR
    A[Home] --> B[Register / Sign in]
    B --> C[Sessions list]
    C -->|create| D[Session page: join code]
    D -->|add teams| D
    D -->|put waiting players into teams| D
    D -->|Start game| E[Day 1: start board, five cards pulled]
    E -->|step bar: confirm the event of the day| E
    E -->|day 4 or 5: switch on the WIP limits| E
    E -->|pause / resume, timer, correction| E
    E -->|dashboard of all teams, one team's board| E
    E -->|Close day| E
    E -->|after day 4: Retrospective 1 rounds| E
    E -->|after day 8| F[Game over: results, rounds, export, survey, AI feedback]
```

The step bar names the next action: "Day N: confirm the event", "Day N: switch on the WIP
limits", "Day N: pull cards, then roll the dice", "Close day N", "Game paused". After the start,
only a player without a team can be put into a team ("Players change teams only in the lobby").
Facilitators listed in `AGILESIM_ADMIN_EMAILS` also see the administration screen (US-28):
accounts on or off, delete a participant's data, delete a finished session.

### Player

```mermaid
flowchart LR
    A[Home] --> B[Join: code]
    B --> C[Pick team, name, consent]
    C --> D[Play page]
    D -->|confidence survey before the game| D
    D -->|wait while the event of the day is open| D
    D -->|roll the die for a stage| D
    D -->|spend points on a card, or help another stage| D
    D -->|move a finished card: drag or button| D
    D -->|refactor on day 6| D
    D -->|game over banner| E[Read-only board, survey after the game, approved feedback]
```

While the event of the day waits or the game is paused, the player's dice, spend, move and
refactor controls are disabled with the reason (`event_waiting`, `paused` in the board). On day 7
a banner says "All dice go to the emergency card" (`emergency_open`).

The server enforces all game rules (WIP limits, one roll per stage per day, help gives half
points). The UI only disables controls that cannot work and shows the server's reason as a
message when it refuses an action.

## Errors and loading states

| Situation | What the user sees | Where |
| --- | --- | --- |
| Loading a page | `LoadingState` placeholder | `useAsync`, `loading` |
| A form field is wrong | Message under the field, before any request | `validation.ts`, `FormField` |
| The server rejects a form (422) | The same message under the field | `fieldErrors()` |
| Unreachable server | "Cannot reach the server. Check your connection and try again." | `describeError()` |
| 401 | Signed out, "Your session has expired. Please sign in again." | `UNAUTHORIZED_EVENT` |
| 403 | "You do not have access to this." / the role guard | `describeError()`, `RequireAuth` |
| 404 | "Not found. It may have been removed, or the link is wrong." / `NotFoundPage` | `describeError()` |
| 5xx | "Something went wrong on the server. Please try again in a moment." | `describeError()` |
| A game action fails (rule, WIP limit, …) | A toast with the server's reason | `Toasts`, `useAction` |
| A bug in the UI code | "Something went wrong" page with a Reload button, error logged to the console | `ErrorBoundary` |

## Interface quality

- **Responsive:** the board scrolls and wraps on narrow screens; forms and tables adapt
  (CSS grid with `minmax`, media queries).
- **Themes:** light and dark from CSS custom properties, chosen by the system setting (`prefers-color-scheme`).
- **Accessibility:** form labels linked to inputs, `role="alert"` on errors, visible focus,
  `prefers-reduced-motion` respected.
- **Drag and drop:** a player drags a card onto the next column to move it (native HTML5
  drag and drop, no library). Only the next column accepts the drop and is outlined while the
  card is dragged; the server still checks the rules and the toast shows its reason when a move
  is refused. The "Move to …" button stays on every card, so the move also works with the
  keyboard and on touch screens, where browsers do not support HTML5 drag and drop.
- **Table with sort and filter:** the results table (`SortableTable`) sorts by any column and
  filters teams by name.

## Quality tools

| Tool | Command | Runs in CI |
| --- | --- | --- |
| ESLint (typescript-eslint, react-hooks) | `pnpm lint` | yes |
| Prettier | `pnpm format:check` | yes |
| TypeScript, strict | `pnpm typecheck` | yes |
| Vitest | `pnpm test` | yes |
| Production build | `pnpm build` | yes |
| `pnpm audit --prod` (high and above) | — | yes |

`any` is not used; `console.error` is used only in the error boundary (basic logging of
unhandled UI errors).

## Tests

Unit and component tests (Vitest + Testing Library) sit next to the code, `*.test.ts(x)`:
HTTP client (`http.test.ts`), error texts, validation, table sort and filter, `useAsync`,
`Toasts`, `Dice`, `BoardView`, `SortableTable`, `LoginPage`, `PlayPage` helpers, `ApiStatus`,
`AssistantPanel`, `CloseDayCheck`, `DayTimer`, `ParticipantsPanel`, `RoundsPanel`, `StepBar`,
`TeamBoardViewer` and `App`. The current list and count are in the latest `frontend` CI run.
End-to-end tests in a real browser are in `backend/tests/e2e/` and are described in
[testing.md](testing.md).

## Folder structure

```
frontend/
├── src/
│   ├── pages/        one container per route (+ page tests)
│   ├── components/   reusable UI (+ component tests)
│   ├── hooks/        useAsync, useAction, useVersion
│   ├── state/        AuthContext (global state)
│   ├── services/     http.ts, api.ts, authStorage.ts (no React)
│   ├── types/        API types
│   ├── utils/        validation, errors, table helpers (pure functions)
│   ├── App.tsx       routes and providers
│   └── styles.css    design tokens, themes, layout
├── nginx.conf        production: static files + /api proxy + cache rules
├── Dockerfile        build with Node, serve with nginx
└── vite.config.ts    dev proxy, test setup
```
