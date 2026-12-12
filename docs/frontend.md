# Frontend documentation

The frontend is a single-page application (SPA) in `frontend/`. It has two kinds of users:
the **facilitator**, who creates a game session and runs it day by day, and the **player**,
who joins a team with a six-character join code and plays the Startup Flow Kanban game. A session
can also be a simplified **LegoScrum** game (phase 2): sprints with timed phases, a product
backlog, sprint planning up to a capacity, a review and the velocity (see
[LegoScrum](#legoscrum-phase-2)). Since the supervisor's feedback on 7 December the facilitator
can also add own events with an effect the server enforces, set by hand or by the AI (see
[Own events with an effect](#own-events-with-an-effect)).

Contents: [Stack and why](#stack-and-why) · [Architecture](#architecture) ·
[Routes](#routes) · [State](#state-management) · [API client](#api-client) ·
[User flows](#user-flows) · [Own events](#own-events-with-an-effect) · [LegoScrum](#legoscrum-phase-2) · [Errors and loading](#errors-and-loading-states) ·
[Quality tools](#quality-tools) · [Tests](#tests) · [Folder structure](#folder-structure)

## Stack and why

| Choice | Why |
| --- | --- |
| **React 19** with function components and hooks | Component model fits the board (columns, cards, dice, panels). Hooks give reusable behaviour (`useAsync`, `useAction`) without a class hierarchy. The author knows it best, which lowers risk in a one-person project. |
| **TypeScript** (strict) | The API has 73 endpoints (plus 2 health checks) and many response shapes. Types in `src/types/api.ts` make a mismatch with the backend a compile error, not a bug found in a demo. |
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
      AdminPage --- ScrumSessionView --- ScrumPlay
    end
    subgraph Components["components/ — reusable, mostly presentational"]
      Layout --- RequireAuth --- ErrorBoundary --- Toasts
      BoardView --- Dice --- DayStrip --- SortableTable
      TeamsPanel --- ParticipantsPanel --- EventsPanel --- ResultsPanel --- RoundsPanel
      TeamBoardViewer --- AssistantPanel --- StepBar --- CloseDayCheck --- DayTimer
      FormField --- ErrorBanner --- LoadingState --- ApiStatus
      ConfirmButton --- CommitSelect
      ScrumPhaseBar --- PhaseTimer --- BacklogEditor --- ScrumTeamsPanel
      SprintPlanningPanel --- SprintReviewPanel --- VelocityPanel --- BoardLinkPanel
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
| `/sessions` | `SessionsPage` | facilitator | List and create game sessions: "Game" chooses Startup Flow (Kanban, with its settings) or LegoScrum (Scrum, with the number of sprints, 1 to 5, default 3) |
| `/admin` | `AdminPage` | facilitator listed in `AGILESIM_ADMIN_EMAILS` | Accounts, all sessions, deletion of participant data and finished sessions, scenario templates (US-28) |
| `/sessions/:sessionId` | `SessionPage` | facilitator | Teams, start, next day, events, AI assistant, live team boards, results. "Close day" first checks for open steps: an event that is still waiting (US-11) and, at the end of day 4, the WIP limits of Round 2 (US-15, switched on by default); `CloseDayCheck` asks before skipping. A button switches the limits on from day 4; from day 5 they stay on (US-15). The step bar (`StepBar`) says what to do now, disables "Close day" while the event of the day waits, and opens the rule of the step. For a LegoScrum session (`kind` `scrum`) the page shows `ScrumSessionView` instead (see [LegoScrum](#legoscrum-phase-2)). |
| `/play` | `PlayPage` | player | The team board: dice, spend points, move cards, events of the day. It first reads the session (`GET /sessions/{id}`); in a LegoScrum session it shows `ScrumPlay` (sprint page) instead |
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
| `listEvents`, `createEvent`, `applyEvent`, `dismissEvent` | `…/events` (an own event: title, text, `effect`, `stage`, `amount`, `points`, `from_ai`; every event carries `effect_text`), `…/events/{id}/apply`, `…/dismiss` |
| `board`, `flow`, `teamFeedback` | `GET /teams/{id}/board`, `GET /teams/{id}/flow`, `GET /teams/{id}/feedback` (approved retrospective feedback) |
| `rollDie`, `spend`, `moveCard` | `POST /teams/{id}/dice`, `…/spend` (`help: true` for help to another stage), `…/cards/{card}/move` |
| `assistantStatus`, `assistantChat`, `proposeEvent`, `retroDraft`, `reviewDraft` | `GET /assistant/status`, `POST /sessions/{id}/assistant/chat`, `…/event-proposal`, `…/retro`, `…/drafts/{draft}/review` (with the edited text) ([ai-assistant.md](ai-assistant.md)) |
| `eventEffect` | `POST /sessions/{id}/assistant/event-effect` (`text`): the AI's effect for an own event, a proposal only; needs the opt-in (409 otherwise) |
| `scrumState` | `GET /sessions/{id}/scrum`: sprint, phase, timer, product backlog, sprint backlogs, velocities (facilitator and players of the session) |
| `addBacklogItem`, `updateBacklogItem`, `deleteBacklogItem` | `POST /sessions/{id}/scrum/backlog`, `PATCH …/backlog/{item}` (title, story points, priority), `DELETE …/backlog/{item}` (never in a sprint) |
| `setBoardUrl`, `setTeamBoardUrl`, `setCapacity` | `PUT /sessions/{id}/scrum/board-url` (the shared link, https only, Q9), `PUT /teams/{tid}/board-url` (a team's own link; null removes it), `PUT /teams/{tid}/capacity` (US-29) |
| `startScrum`, `nextPhase` | `POST /sessions/{id}/scrum/start` (sprint 1, planning), `POST …/scrum/next-phase` (next phase, next sprint or the end; starts the phase timer, US-31) |
| `planItem`, `unplanItem`, `reviewItem` | `POST /teams/{tid}/sprint-items` ("Capacity N reached"), `DELETE /teams/{tid}/sprint-items/{item}` (during planning), `POST /sessions/{id}/scrum/review/{sprint_item}` (accept or reject with a note) |
| `adminFacilitators`, `setFacilitatorActive`, `adminSessions`, `adminParticipants`, `deleteParticipant`, `deleteSession` | `GET /admin/facilitators`, `PUT …/{id}/active`, `GET /admin/sessions`, `GET /admin/sessions/{id}/participants`, `DELETE /admin/participants/{id}`, `DELETE /admin/sessions/{id}` (US-28) |
| `adminTemplates`, `adminTemplate`, `editTemplate` | `GET /admin/templates`, `GET /admin/templates/{code}`, `PUT /admin/templates/{code}` (US-28: an edit is saved as the next template version) |

- Responses are typed in `src/types/api.ts` (mirrors the backend schemas).
- Moves and spends carry a client-made `request_id` (`newRequestId()`), and the server answers
  a request with an id it has already seen by replaying the stored result. The UI makes a new id
  for every press, so this protects against a request the network repeats, not against a second
  press: a double click is stopped by the busy flag (`useAction`), which disables the buttons
  until the board has been reloaded. A press repeated by hand after a lost answer is a new
  request and is checked against the rules again.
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
    E -->|add an own event with an effect, apply it| E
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
accounts on or off, delete a participant's data, delete a finished session, and edit the card
titles and values and the event texts of a scenario template (saved as the next version).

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
a banner says "All dice go to the emergency card" (`emergency_open`). Today's rules of applied
own events ("The Testing die is not rolled today", "Testing rolls give 1 point fewer today",
`rules_today`) are listed above the dice; the die of a stage in `no_roll_stages` is disabled and
says "No roll today: <event title>". A roll toast shows the points when they differ from the face
("Testing die: 4 → 3 points").

A player who joined without a team waits on the play page until the facilitator assigns one. The
confidence question there names the method of the session's game ("How confident are you in
Scrum?" in a LegoScrum session, "… in Kanban?" otherwise), and it appears only once the session
has been read: the server stores just the phase and the answer, so the question before and the
question after the game must be the same.

The server enforces all game rules (WIP limits, one roll per stage per day, help gives half
points). The UI only disables controls that cannot work and shows the server's reason as a
message when it refuses an action.

## Own events with an effect

An extension after the supervisor's feedback on 7 December (the final BA, Q22, had the scenario
fix the events). The facilitator adds an own event in the Events panel; the server checks the
parameters, enforces the effect for every team on the event's day and explains every event in
one sentence (`effect_text`).

| Part | What it does |
| --- | --- |
| `EventsPanel` list | Every event shows its `effect_text` ("Blocks the 1 most valuable card in Development of every team until 3 Development points are spent on it", "No effect on the boards"), plus "effect set with the AI" for an event added from the AI's proposal. Apply and Dismiss as before |
| `EventsPanel` form "Add your own event" | Title, "What happens", an "Effect" select (No effect, Block cards, No roll for a stage, Change a roll, Pull cards) and only the matching fields: "Stage" (Analysis, Development, Testing), "Number of cards" (1-3 to block, 1-5 to pull), "Points to unblock" (1-6) or "Points per roll" (-3 to +3, not 0). Choosing an effect fills the server's defaults (block: Development, 1 card, 3 points). `effectProblem()` checks the fields before the request with the server's own messages ("Choose the stage whose die is not rolled", "Pull 1 to 5 cards", …); a refusal of the server is shown in the form |
| "Let the AI set the effect" | Shown when the assistant is enabled on the server (`GET /assistant/status`); usable only with the session's opt-in `ai_free_text` on, otherwise disabled with the hint to switch on "Send my typed text to the AI" in the AI assistant panel. Sends the typed title and text to `eventEffect`, fills every field from the proposal and shows its `effect_text` and reason. The facilitator can change everything; "Add event" then sends `from_ai: true`. Errors use the assistant's wording (`assistantErrorText`) |
| `PlayPage` (player) | `rules_today` above the dice; `DieTray` takes `noRoll` (the reason): the die is disabled and the reason replaces "Press to roll" (`aria-describedby`); `noRollReason()` names the event; the spend hint for a blocked card names the card's own stage |

```mermaid
flowchart LR
    A[Type title and text] -->|choose the effect by hand| C[Form with effect fields]
    A -->|Let the AI set the effect, opt-in on| B[AI proposal: effect, sentence, reason]
    B --> C
    C -->|Add event| D[Event in the list with its sentence]
    D -->|Apply on its day| E[Server enforces it for every team]
    E --> F[Players: rules near the dice, a skipped die locked]
```

## LegoScrum (phase 2)

A simplified LegoScrum (US-26, US-29 to US-31, UC-03). The facilitator is the Product Owner; the
teams build on an online whiteboard (Q9), so the pages hold the plan, the timer, the review and
the velocity, not a LEGO canvas. `GameSession.kind` (`kanban` or `scrum`) decides which page is
shown; `src/scrum.ts` holds the phase names, the label of the next-phase button and the rule
when a sprint's velocity is shown (from its review on).

| Component | What it does |
| --- | --- |
| `ScrumSessionView` (page part) | The facilitator's LegoScrum page: phase bar, "Start sprint 1" with a checklist of what is missing (a team, a capacity for every team, a backlog), "Next phase: …" / "Next sprint: …" / "Finish the game", pause, restart of the phase timer, and the panels below. No events, rounds, results, export, dashboard, team boards or assistant. |
| `ScrumPhaseBar`, `PhaseTimer` | Sprint N of M, the four phases with the current one, the phase length and its countdown. At zero: "Time is up" in red, an `aria-live="assertive"` message and a short Web Audio tone once (silent where the browser refuses it) (US-31). |
| `ScrumTeamsPanel` | Add teams (lobby) and set each team's capacity (1 to 50); each team's own whiteboard link (https, checked like the shared one) with Save, Remove and an "Open" link, or "Uses the shared whiteboard" |
| `BoardLinkPanel`, `BoardLink` | "Shared whiteboard (fallback)": the session's https link for teams without their own; `BoardLink` opens a board in a new tab (`noopener`); `teamBoardUrl()` picks the team's link, else the shared one |
| `BacklogEditor` | Product backlog: add an item (title, 1 to 12 story points), change an estimate, move up or down (swaps priorities), delete an item that was never in a sprint; read-only outside the lobby and planning |
| `SprintPlanningPanel` | Per team: the items of the sprint ("2 of 4 items, 8 points"), an open item to add, "Remove"; the server's "Capacity N reached" is shown in the team's box. Read-only while sprinting. |
| `SprintReviewPanel` | Per team: its whiteboard link (else the shared one) next to its items; per item: optional note, "Accept", "Reject", status badge, accepted points so far; read-only in the retrospective |
| `VelocityPanel` | Table per team and sprint (planned points, velocity, accepted items, review notes) and CSS bars (velocity against planned points), no chart library |
| `ScrumPlay` (player) | Sprint and phase with the countdown and a one-line hint per phase, the team's sprint backlog with review results, the velocities of all teams, the product backlog, the team's own whiteboard link (else the shared one), the survey ("How confident are you in Scrum?") |

Live updates work as for Startup Flow: the facilitator's page polls `GET /sessions/{id}/version`,
the player's page `GET /teams/{id}/version` (it includes the session's version), and
`GET /sessions/{id}/scrum` is fetched again on a change.

```mermaid
flowchart LR
    A[Sessions list] -->|Game: LegoScrum, sprints| B[Session page: lobby]
    B -->|backlog items, teams, capacities, whiteboard links| B
    B -->|Start sprint 1| C[Planning: items into each team's sprint]
    C -->|Next phase| D[Sprinting: teams build on the whiteboard]
    D -->|Next phase| E[Review: accept or reject, notes]
    E -->|Next phase| F[Retrospective: velocity and notes]
    F -->|Next sprint| C
    F -->|after the last sprint| G[Game over: velocities of all sprints]
```

## Errors and loading states

| Situation | What the user sees | Where |
| --- | --- | --- |
| Loading a page | `LoadingState` placeholder | `useAsync`, `loading` |
| A form field is wrong | Message under the field, before any request | `validation.ts`, `FormField` |
| The server rejects a form (422) | The same message under the field | `fieldErrors()` |
| Unreachable server | "Cannot reach the server. Check your connection and try again." | `describeError()` |
| 401 | The stored sign-in is cleared and the route guard sends the person to `/login` or `/join`. Only a failed player action (roll, spend, move) also leaves the toast "Your session has expired. Please sign in again."; a 401 from polling or on a facilitator page shows no message | `UNAUTHORIZED_EVENT`, `describeError()` |
| 403 | "You do not have access to this." / the role guard | `describeError()`, `RequireAuth` |
| 404 | "Not found. It may have been removed, or the link is wrong." / `NotFoundPage` | `describeError()` |
| 5xx | "Something went wrong on the server. Please try again in a moment." | `describeError()` |
| A game action fails (rule, WIP limit, …) | A toast with the server's reason; it stays until it is dismissed or replaced | `Toasts`, `useAction` |
| A bug in the UI code | "Something went wrong" page with a Reload button, error logged to the console | `ErrorBoundary` |

## Interface quality

- **Responsive:** the board scrolls and wraps on narrow screens; forms and tables adapt
  (CSS grid with `minmax`, media queries).
- **Themes:** light and dark from CSS custom properties, chosen by the system setting (`prefers-color-scheme`).
  Every text colour pair of both themes reaches WCAG AA (4.5:1); `styles.contrast.test.ts`
  recomputes the ratios from `styles.css`, including the striped blocked card that axe cannot
  judge.
- **Accessibility:** form labels linked to inputs, `role="alert"` on errors, visible focus,
  `prefers-reduced-motion` respected, and one browser tab title per route (`pageTitle` in
  `Layout`).
- **Focus after an action:** when the pressed control disappears, focus is moved on purpose
  instead of falling back to the page: a moved card takes the focus in its new column, the
  rolled die face takes it after a roll, `ConfirmButton` moves it to "Cancel" when it asks and
  back to the trigger afterwards, `CloseDayCheck` takes it when it opens and "Close day" gets it
  back.
- **Announcements:** toasts are read out through two live regions that are in the page from the
  first render (polite for info, assertive for errors). They have `aria-live` but no role, so
  they never add a second `alert` or `status` next to the page's own banners. Info toasts close
  after 4 s; error toasts stay until they are dismissed.
- **Selects with lasting effects:** the team of a participant and the story points of a backlog
  item use `CommitSelect`. A choice with the mouse or by touch is saved at once; with the
  keyboard the arrow keys only prepare it (on Windows they fire `change` on every press), and
  Enter or the "Assign" / "Save" button beside the select saves it, Escape drops it.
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
`Toasts` (live regions), `Dice` and `BoardView` (focus after a roll and a move), `ConfirmButton`,
`Layout` (page titles), the theme contrast (`styles.contrast.test.ts`), `SortableTable`,
`LoginPage`, `PlayPage` helpers, `ApiStatus`,
`AssistantPanel`, `CloseDayCheck`, `DayTimer`, `EventsPanel` (effect fields per effect, the
server's messages, the AI fill and the opt-in hint, `effect_text`), `ParticipantsPanel`,
`RoundsPanel`, `StepBar`, `TeamBoardViewer` and `App`; `PlayPage` and `Dice` also cover today's
rules and the locked die. LegoScrum: `scrum.test.ts`, `PhaseTimer` (with `ScrumPhaseBar`),
`BacklogEditor`, `ScrumTeamsPanel`, `SprintPlanningPanel`, `SprintReviewPanel`, `VelocityPanel`,
`BoardLinkPanel`, `ScrumSessionView`, `ScrumPlay`, plus LegoScrum cases in `SessionsPage` and
`PlayPage`; their shared test data is in `src/testing/scrumFixtures.ts`. The current list and count are in the latest `frontend` CI run.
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
│   ├── testing/      shared test data (LegoScrum fixtures)
│   ├── scrum.ts      LegoScrum phases and display rules
│   ├── App.tsx       routes and providers
│   └── styles.css    design tokens, themes, layout
├── nginx.conf        production: static files + /api proxy + cache rules
├── Dockerfile        build with Node, serve with nginx
└── vite.config.ts    dev proxy, test setup
```
