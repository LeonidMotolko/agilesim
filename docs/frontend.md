# Frontend documentation

The frontend is a single-page application (SPA) in `frontend/`. It has two kinds of users:
the **facilitator**, who creates a game session and runs it day by day, and the **player**,
who joins a team with a six-character join code and plays the Startup Flow Kanban game. A session
can also be a simplified **LegoScrum** game (phase 2): sprints with timed phases, a product
backlog, sprint planning up to a capacity, a review and the velocity (see
[LegoScrum](#legoscrum-phase-2)). Since the supervisor's feedback on 7 December the facilitator
can also add own events with an effect the server enforces, set by hand or by the AI (see
[Own events with an effect](#own-events-with-an-effect)). Since the feedback of 12 December
each team plays at its own pace and its captain closes the team's day, the facilitator writes
the cards and triggers events from a library on any day (see
[Team pace, captain and cards](#team-pace-captain-and-cards-feedback-of-12-december)).

Contents: [Stack and why](#stack-and-why) · [Architecture](#architecture) ·
[Routes](#routes) · [State](#state-management) · [API client](#api-client) ·
[User flows](#user-flows) · [Own events](#own-events-with-an-effect) · [Team pace and cards](#team-pace-captain-and-cards-feedback-of-12-december) · [LegoScrum](#legoscrum-phase-2) · [Errors and loading](#errors-and-loading-states) ·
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
      TeamBoardViewer --- AssistantPanel --- StepBar --- CloseDayCheck --- GameTimer
      SectionLayout["SectionLayout (status bar, sidebar, one section)"] --- FeedbackList["FeedbackList (FeedbackBlocks, FeedbackHistory)"]
      SessionCards["SessionCards (CardsEditor, CardGenerator, AddCardForm)"] --- TeamPicker
      FormField --- ErrorBanner --- LoadingState --- ApiStatus
      ConfirmButton --- CommitSelect
      ScrumPhaseBar --- PhaseTimer --- BacklogEditor --- ScrumTeamsPanel
      SprintPlanningPanel --- SprintReviewPanel --- VelocityPanel --- BoardLinkPanel
    end
    subgraph Hooks["hooks/ and state/ — behaviour"]
      useAsync["useAsync (load + reload on change)"] --- useAction["useAction (busy + error)"]
      useVersion["useVersion (live stream + version check)"]
      AuthContext["AuthContext (who is signed in)"]
    end
    subgraph Services["services/ and utils/ — no React"]
      api["api.ts (one function per endpoint)"] --> http["http.ts (fetch, errors, token)"]
      sse["sse.ts (Server-Sent Events parser)"]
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
| `/join` | `JoinPage` | public | Player enters join code, picks a team, gives a display name and consent. "What is stored about you" lists the data, who sees them and how to have them deleted |
| `/sessions` | `SessionsPage` | facilitator | List and create game sessions: "Game" chooses Startup Flow (Kanban, with "Days", 1 to 30, default 8, and its settings) or LegoScrum (Scrum, with the number of sprints, 1 to 5, default 3). The list shows "Day N of T" (N: the furthest team) or the sprint |
| `/admin` | `AdminPage` | facilitator listed in `AGILESIM_ADMIN_EMAILS` | Accounts, all sessions, deletion of participant data and finished sessions, scenario templates (US-28) |
| `/sessions/:sessionId` | `SessionPage` | facilitator | One section at a time from the sidebar (`?view=`, see [Session sections](#session-sections-feedback-of-13-december)): Overview (day strip, start, pause, WIP switch on any day, "Finish the game" after asking, step bar, the game timer's form), Teams (each team's day, captain, votes, "Set captain", "Back to vote", "Close day N" per team with `CloseDayCheck` before a forced close), Boards (live team boards), Dashboard, Events (library with "Trigger", own event, AI proposal, all with a team picker), Cards (the lobby's `CardsEditor` with "Generate with AI", "Add a card" during the game), Assistant (chat, retrospective drafts, the published feedback per team), Results (results and rounds), Participants (who joined, teams, the confidence survey), Settings ("Days of the game" in the lobby, the session's settings, the log exports). There is no session-wide "Close day" and no event lock any more. For a LegoScrum session (`kind` `scrum`) the page shows `ScrumSessionView` instead (see [LegoScrum](#legoscrum-phase-2)). |
| `/play` | `PlayPage` | player | Sections from the tabs: Board (today's events, dice, spend points, the board: move cards, drag), Team (`CaptainPanel`: instructions, captain, unmet close-day conditions, the captain's "Close day N", the captain vote or "You voted for …"), Feedback (the published feedback blocks), Survey (the confidence question), Help (rules and the rejoin code). The status bar keeps the day, the game timer and the paused and emergency banners in view. Each work stage shows an "In progress" and a "Done" list. It first reads the session (`GET /sessions/{id}`); in a LegoScrum session it shows `ScrumPlay` (sprint page) instead |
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
edit the same object at once, and the live stream (with polling as its fallback) keeps each
screen fresh. A store would only copy
server data into a second place and then need synchronising. The one thing every screen needs,
the signed-in user, is a few lines of Context.

**Live updates (US-04, US-21), pushed since 13 December:** the board is shared by a team's
players and watched by the facilitator. Each page keeps a short version string of its data:
`GET /teams/{id}/version` (player page) or `GET /sessions/{id}/version` (facilitator page), a
number that database triggers change whenever something visible changes (migration 0013). The
page passes it to `useAsync` as `refreshKey`, so the data is fetched again only after a change,
plus a slow safety reload every 15 s (`SAFETY_POLL_MS`). Polling is silent: it does not flash a
loading state.

Until 13 December the version was polled every second. The live stress test showed that the
free host serves about 17 requests per second, so 36 players polling every second waited
6.8 s (p50) and 9.8 s (p95) for a teammate's move. Now the server pushes the changes:

- `useVersion(load, VERSION_POLL_MS, { stream })` opens **one** stream of Server-Sent Events per
  page, `GET /sessions/{id}/live` (`api.sessionLive`; the player pages pass their session too,
  the server sends a player only her own team's and the session's changes). It is a `fetch`
  whose body is read as it arrives (`openStream` in `http.ts`), not an `EventSource`, because
  `EventSource` cannot send the `Authorization` header and the token must never go into the
  address. `sse.ts` parses the lines by the WHATWG rules (chunks split anywhere, CRLF, comments,
  several `data:` lines).
- Every `ready` (a new stream), `change` and `resync` (the server dropped events for a slow
  client) triggers a version check at once; the data follows through `refreshKey` as before. A
  check asked for while one runs is made again when it is done, since the running one may have
  read the version just before the change was committed.
- A `change` event carries the new version of what changed (0021), so a player's page takes it
  from the event (`afterChange`, `utils/versions.ts`) and asks nothing. Versions never go back:
  an older answer that arrives late is ignored.
- Each resource follows only its own part of the version `"session.team"`: the board follows the
  team, the session and the events follow the session, the feedback follows the board's
  `feedback_count`. A move therefore costs one board load per team mate; before 22 December it
  cost seven requests per player. `useAsync` skips a reload when the loaded data already show
  the change (`isCurrent`). The step guide is loaded only on the facilitator's Overview.
- While the stream is connected the version is still asked for every 15 s
  (`LIVE_VERSION_POLL_MS`) as a safety net. It counts as connected only after its `ready` event,
  so a proxy that buffers the stream is noticed.
- When the stream fails, ends (the server closes it after 30 minutes) or stays silent for 45 s
  (`LIVE_STALL_MS`; the server pings every 15 s), the page polls every second again
  (`VERSION_POLL_MS`, as before) and opens the stream again after 1, 2, 5, 10, then every 30 s
  (`LIVE_RECONNECT_MS`). After a 401 it is not opened again (the app signs out). An answer that
  is not `text/event-stream` counts as a failure.
- The stream is aborted when the page unmounts, which also happens on sign-out.
- `LiveIndicator` shows "Live" or "Reconnecting" in the status bar of the four live pages
  (nothing while the stream opens). Visually hidden text completes it for screen readers
  ("Live: changes appear as they happen"); it is not a live region, so a flapping connection
  does not keep interrupting.

The BA architecture planned a WebSocket channel; Server-Sent Events are one-way like the need
(the server tells, the client fetches), run over plain HTTP through the free host's proxy and
the nginx `/api/` location, and fall back to the old polling by themselves. Requests are
cancelled with `AbortController` when the page closes. `backend/scripts/load_test.py` measures
the delay with 36 users and the facilitator against a deployment; there is no load test in CI.

## API client

`src/services/` is the only code that talks to the network.

- `http.ts` — `request(method, path, { body, auth, signal })`. Adds `Authorization: Bearer …`,
  sends JSON, parses the answer, and turns every failure into an `ApiError`
  (`status`, `code`, `message`, `details`). A refused connection becomes status `0`,
  code `network_error`. A `401` with a token fires the `agilesim:unauthorized` event, and
  `AuthContext` signs the user out. `openStream(path, signal)` opens a stream of Server-Sent
  Events the same way (token in the header, the same errors) and returns its body; an answer
  that is not `text/event-stream` is refused with code `not_a_stream`.
- `sse.ts` — `SseParser` (event stream text in chunks of any size to events) and
  `readEvents(body, signal, onEvent, onChunk)` (reads a body to its end, UTF-8 across chunks).
- `api.ts` — one typed function per endpoint, so a page never builds a URL:

| Function | Endpoint |
| --- | --- |
| `register`, `login`, `authMe` | `POST /auth/register`, `POST /auth/login`, `GET /auth/me` (`is_admin`) |
| `listSessions`, `createSession`, `getSession`, `updateSettings` | `GET/POST /sessions` (`total_days`), `GET /sessions/{id}`, `PATCH /sessions/{id}/settings` (the AI opt-in; `total_days` in the lobby) |
| `sessionVersion`, `teamVersion`, `sessionLive`, `dashboard` | `GET /sessions/{id}/version`, `GET /teams/{id}/version` (live updates), `GET /sessions/{id}/live` (`text/event-stream`: `ready`, `change`, `resync`, a ping comment every 15 s), `GET /sessions/{id}/dashboard` (all teams, US-21) |
| `listTeams`, `createTeam`, `teamsByJoinCode` | `GET/POST /sessions/{id}/teams` (`TeamState`: each team's `current_day`, `finished`, captain and `votes`; players read it for the vote), `GET /join/{code}/teams` |
| `closeTeamDay`, `captainVote`, `setCaptain`, `finishSession` | `POST /teams/{tid}/next-day` (`expected_day`, `force`: the captain or the facilitator; 422 names an unmet condition, 409 a day closed meanwhile), `POST /teams/{tid}/captain-vote`, `PUT /sessions/{id}/teams/{tid}/captain` (`participant_id`, null: back to the vote), `POST /sessions/{id}/finish` |
| `listCards`, `addCard`, `addCards`, `updateCard`, `deleteCard`, `deleteAllCards`, `proposeCards` | `GET/POST /sessions/{id}/cards` (during the game with `team_ids` and `column`), `POST …/cards/bulk` (accepted AI cards), `PUT/DELETE …/cards/{card}` and `DELETE …/cards` (all but the emergency card; lobby only), `POST /sessions/{id}/assistant/cards` (`instruction`, `count`: proposals only, a template set without the AI) |
| `join`, `rejoin` | `POST /join`, `POST /rejoin` |
| `listParticipants`, `assignTeam`, `me` | `GET /sessions/{id}/participants`, `PUT …/participants/{pid}/team` (US-03), `GET /participants/me` (a waiting player learns the team) |
| `refactor` | `POST /teams/{tid}/refactor` (US-14: the whole Development roll of the technical-debt day; later rolls +1) |
| `pause`, `correctCard` | `POST /sessions/{id}/pause`, `POST /teams/{tid}/cards/{cid}/correct` (US-06: manual correction with a comment) |
| `setTimer` | `POST /sessions/{id}/timer` (`minutes` 0-240: the advisory timer of the whole game, Q14; 0 stops it; set in the lobby it starts with the game; LegoScrum: restarts the phase timer while running) |
| `step`, `openHelp` | `GET /sessions/{id}/step` (the step bar, US-32), `POST …/help` (counts a help opening) |
| `rounds` | `GET /sessions/{id}/rounds`: Retrospective 1 and both rounds side by side (US-22) |
| `exportLog` | `GET /sessions/{id}/export.xlsx` or `…/export.csv` (file with the access token, saved by `saveFile`) |
| `startGame`, `setWipLimits`, `results` | `POST /sessions/{id}/start`, `…/wip-limits` (any day), `GET …/results` |
| `exportRefused` | `GET /sessions/{id}/refused.csv`: the actions the rules refused, with the reason (UC-02 step 4a) |
| `mySurvey`, `answerSurvey`, `surveyResults`, `exportSurvey` | `GET/POST /participants/me/survey`, `GET /sessions/{id}/survey`, `…/survey.csv` (US-25) |
| `sessionRetros`, `startRetro`, `endRetro` | `GET /sessions/{id}/retrospectives` (every retrospective with its numbers), `POST /teams/{tid}/retrospective` (`minutes`), `POST /teams/{tid}/retrospective/end` |
| `listEvents`, `eventLibrary`, `createEvent`, `planEvent`, `applyEvent`, `dismissEvent` | `…/events` (every event carries `effect_text`, `team_ids` and `team_days`), `GET …/events/library` (the scenario's event cards), `POST …/events` (`library_code`, or an own event: title, text, `effect`, `stage`, `amount`, `points`, `from_ai`; both with `team_ids`, default every team playing; applied at once, or with `planned` and `planned_day` kept for that day of each team), `PUT …/events/{id}/plan` (the day of a planned event; null: decided later), `…/events/{id}/apply`, `…/dismiss` (a planned event or a waiting draft) |
| `board`, `flow`, `teamFeedback`, `sessionFeedback` | `GET /teams/{id}/board` (cards with `squares_left` and `squares_total`, the player's `my_vote_id`), `GET /teams/{id}/flow`, `GET /teams/{id}/feedback` (approved retrospective feedback, newest first, each with `number`, `team_day`, `created_at`), `GET /sessions/{id}/feedback` (the facilitator's history: every team with its `items`) |
| `rollDie`, `spend`, `moveCard` | `POST /teams/{id}/dice`, `…/spend` (`help: true` for help to another stage), `…/cards/{card}/move` |
| `assistantStatus`, `assistantChat`, `proposeEvent`, `retroDraft`, `reviewDraft` | `GET /assistant/status`, `POST /sessions/{id}/assistant/chat`, `…/event-proposal` (`hint`, `team_ids`: one library or own event, a proposal only), `…/retro`, `…/drafts/{draft}/review` (with the edited text) ([ai-assistant.md](ai-assistant.md)) |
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
    D -->|days of the game, cards: edit, add, generate with AI| D
    D -->|Start game| E[Day 1 for every team: start board, five cards pulled]
    E -->|trigger a library event or an own event for chosen teams| E
    E -->|add a card to the boards of chosen teams| E
    E -->|switch the WIP limits on or off, any day| E
    E -->|set a captain, back to the vote| E
    E -->|close a team's day, forced after a question| E
    E -->|pause / resume, game timer, correction| E
    E -->|dashboard of all teams, one team's board| E
    E -->|every team after its last day, or Finish the game| F[Game over: results, rounds, export, survey, AI feedback]
```

Each team's captain closes the team's day; the facilitator watches each team's day in the teams
panel and can close a day herself. The step bar names the next action from the server's texts
("Game paused", what the teams do now). After the start, only a player without a team can be put
into a team ("Players change teams only in the lobby").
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
    D -->|vote for a captain of the team| D
    D -->|roll the die for a stage| D
    D -->|spend points on a card, or help another stage| D
    D -->|move a card whose stage work is done: drag or button| D
    D -->|refactor after Technical debt| D
    D -->|captain: Close day N once all dice are rolled and a point is spent| D
    D -->|Feedback: a block per published feedback| D
    D -->|after the team's last day| E[Read-only board, survey after the game, approved feedback]
```

While the game is paused, the player's dice, spend, move and refactor controls are disabled with
the reason (`paused` in the board). While the emergency card is open a banner says "All dice go
to the emergency card" (`emergency_open`). Today's rules of applied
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
parameters, enforces the effect at once on the current day of each chosen team (all teams still
playing by default, since 12 December) and explains every event in one sentence (`effect_text`).

| Part | What it does |
| --- | --- |
| `EventsPanel` list | Every event shows its `effect_text` ("Blocks the 1 most valuable card in Development of every team until 3 Development points are spent on it", "No effect on the boards"), plus "effect set with the AI" for an event added from the AI's proposal, and the team day it hit per team. Apply and Dismiss remain only for a draft that still waits |
| `EventsPanel` form "Add your own event" | Title, "What happens", an "Effect" select (No effect, Block cards, No roll for a stage, Change a roll, Pull cards) and only the matching fields: "Stage" (Analysis, Development, Testing), "Number of cards" (1-3 to block, 1-5 to pull), "Points to unblock" (1-6) or "Points per roll" (-3 to +3, not 0). Choosing an effect fills the server's defaults (block: Development, 1 card, 3 points). `effectProblem()` checks the fields before the request with the server's own messages ("Choose the stage whose die is not rolled", "Pull 1 to 5 cards", …); a refusal of the server is shown in the form |
| "Let the AI set the effect" | Shown when the assistant is enabled on the server (`GET /assistant/status`); usable only with the session's opt-in `ai_free_text` on, otherwise disabled with the hint to switch on "Send my typed text to the AI" in the AI assistant panel. Sends the typed title and text to `eventEffect`, fills every field from the proposal and shows its `effect_text` and reason. The facilitator can change everything; "Add event" then sends `from_ai: true`. Errors use the assistant's wording (`assistantErrorText`) |
| `PlayPage` (player) | `rules_today` above the dice; `DieTray` takes `noRoll` (the reason): the die is disabled and the reason replaces "Press to roll" (`aria-describedby`); `noRollReason()` names the event; the spend hint for a blocked card names the card's own stage |

```mermaid
flowchart LR
    A[Type title and text] -->|choose the effect by hand| C[Form with effect fields]
    A -->|Let the AI set the effect, opt-in on| B[AI proposal: effect, sentence, reason]
    B --> C
    C -->|Add event, for the chosen teams| D[Event in the list with its sentence]
    D --> E[Server enforces it at once on each team's current day]
    E --> F[Players: rules near the dice, a skipped die locked]
```

## Team pace, captain and cards (feedback of 12 December)

The supervisor's Kanban feedback of 12 December changes how a Startup Flow game runs; LegoScrum
is unchanged. The server enforces every rule; the pages show the state and the server's reasons.

| Part | What it does |
| --- | --- |
| `SessionsPage` | "Days" (1 to 30, default 8) next to the game; `validateDays()` checks it before the request |
| `SessionPage` lobby | `DaysSetting` ("Days of the game", saved with `updateSettings`); `CardsEditor`: the session's own card list as a table (ID, title, value, work per stage), "Edit" opens the card form below the table (its title field takes the focus; after saving the row's "Edit" gets it back), "Remove" (the heading takes the focus), "Add a card", the emergency card read-only; a session made before card editing answers 409 and the panel shows the server's sentence. `cardProblem()` checks title (1-120), value (0-1000) and work (0-12 per stage, at least one above 0) with the API's limits |
| `CardGenerator` ("Generate with AI") | Instruction and number of cards (1-30); the instruction goes to the AI only when "Generate" is pressed (the hint says so). The proposals are a list with "Accept" and "Drop" per card and a bar with "Accept all" and "Drop all" that stays in sight (`aria-pressed`), a live count ("2 accepted, 1 dropped, 0 to decide") and "Add accepted cards (N)", which saves them with one bulk request. A template set (AI off or failed) is labelled with the server's reason; dropped invalid AI cards are counted. The dialog takes the focus when it opens; "Generate with AI" gets it back |
| `TeamsPanel` | Per team: its day ("Day 3 of 8", "Finished", "Waiting to start"), the captain and how she was chosen ("by vote" or "set by you"), the votes per member; "Set captain" (`CommitSelect`; the option "Chosen by vote" hands the choice back), "Back to vote"; "Close day N" (accessible name "Close day N for Rockets"). A 422 refusal (a die not rolled, no point spent) opens `CloseDayCheck` with the server's reason and "Close day N anyway" (`force: true`); other refusals (409 closed meanwhile, paused) are shown as errors |
| `EventsPanel` | One `TeamPicker` ("All teams" by default, finished teams cannot be chosen) for everything in the panel. Every event has its own `WhenSelect` ("Now", the days that can still come, "Decide later"; no "Now" in the lobby), so a choice changes only that event. In this order: "Planned events" with the day of each (a select), "Apply now" and "Remove", and the teams it still waits for; "Add your own event" with "Let the AI set the effect"; "Let the AI propose an event" (US-24, also in the lobby: a library or an own event, with the cards it would affect and the reason; an own event's wording can be edited; triggering it records the approval, "Drop it" the rejection); "Ready-made events", the scenario's library, folded away because none of them happens unless the facilitator adds it, each with its day, its "Trigger" or "Plan" and a mark when it is in the plan; the log "Events so far" with the team day each event hit ("Rockets day 3, Comets day 4") |
| `AddCardForm` | During the game: title, value, work, team picker and column (Backlog, or Analysis where the team can work on it at once); the result is announced |
| `PlayPage` / `CaptainPanel` | "Your team's day": the instructions ("Roll all three dice, spend points, then your captain closes the day."), the captain, the unmet conditions of `close_day.reasons`, the captain's "Close day N" (disabled until `close_day.allowed`; after closing, the panel's heading takes the focus), and the vote (radio buttons with the votes so far, "Vote"). The team's own day and `total_days` drive the day strip; `finished` makes the board read-only; `eventsOfTeamDay()` keeps the events of this team's current day |
| `BoardView` | Analysis, Development and Testing each hold two lists, "In progress" and "Done" (the API's `ready`); the backlog and the final Done column stay single. A card offers only what it can do today: "Work on it" while work is left in its stage or a block has to go (`canTakePoints`), "Move to …" and dragging once it is in the backlog or under "Done" (`canMoveOn`), and otherwise a line that says when it moves on (`waitText`: "Finished today: moves on from day 5"; after the last day "Goes to Done when the day closes"). `SpendPanel` gives the same reason |
| `TeamBoardViewer` | The correction targets say "Analysis done" for the state `ready` |

```mermaid
flowchart LR
    A[Players vote] --> B[Captain]
    F[Facilitator: Set captain / Back to vote] --> B
    C[Roll all three dice, spend a point] --> D{close_day.allowed}
    B --> E[Captain: Close day N]
    D -->|yes| E
    E --> G[The team's next day]
    H[Facilitator: Close day N] -->|422: asked, then force| G
```

## Retrospective of a team (feedback of 22 December)

US-22 and step 8a of UC-01: every team has its own retrospective, by itself after the chosen day or
by hand at any time.

| Component | What it does |
| --- | --- |
| `SessionPage` | A banner in the status bar for every team in a retrospective, a badge on the section, and a toast when one starts by itself, so the facilitator learns it on any section |
| `RetroPanel` | "Starts by itself after day" (empty: only by hand) and "Length in minutes", saved at any time; per team "Start retrospective" with the minutes given, or the timer and "End retrospective"; the numbers of every retrospective. It never touches the WIP limits |
| `TeamRetro` | The player's Board section during a retrospective: cards in Done, stuck cards, money, points, the timer and three questions; the board below is locked (`lockReason`) |
| `CloseDayBar` | "End of day N" on the Board section: the captain's "Close day N", what is missing, and that unused points do not stop the day |
| `usablePoints` | The spend form offers no more points than the card can use |

## Session sections (feedback of 13 December)

After the supervisor saw a Kanban game on 13 December, the long session pages became pages in
sections, the day timer became a timer for the whole game, the board shows more clearly what a
card still needs, the vote form folds away after a vote, and the published feedback has its own
place. LegoScrum pages use the same sidebar with their own sections and keep their logic.

| Part | What it does |
| --- | --- |
| `SectionLayout` | The status bar (`top`), a sidebar (or, with `variant="tabs"`, the players' row of tabs, which keeps the open tab in view): `<nav aria-label="Session sections">` of links and the open section. The section is in the address (`?view=teams`, read by `useSection(ids, fallback)`), so reload and Back keep it; an unknown value opens the fallback. The active link has `aria-current="page"`. When another section opens, its first `h1`/`h2` takes the focus (or the section itself when it has none); the first render leaves the focus alone. A badge (`SectionBadge`: a short mark and a sentence) is drawn `aria-hidden` and read as ", 2 events wait for you" after the section's name. Under 900 px the list folds behind a "Sections: <open section>" button (`aria-expanded`); a choice or Escape closes it. `SectionPlaceholder` fills a section that has nothing yet (Boards, Dashboard and Results in the lobby) with a heading and one sentence |
| Facilitator sections (`SessionPage`) | Overview, Teams, Boards, Dashboard, Events, Cards, Assistant, Results, Participants, Settings. Badges: Events (events that wait for a decision, `waitingEvents()`), Participants (participants without a team). The status bar (`.session-head`): name, status, days, "WIP limits on", "Paused" (an `aria-live` line), "Live" / "Reconnecting" (`LiveIndicator`), the game timer, the join code |
| Player sections (`PlayPage`) | Board, Team, Feedback, Survey, Help. Badges: Team ("Close" when the captain can close the day, else "Vote" until the player has voted, `teamBadge()`), Feedback (feedback the player has not opened; the newest opened number is kept in `localStorage` per team, and a toast says when one arrives on another section), Survey (a question is open). The status bar: "Your board", "Playing as Ann in Rockets", "Live" / "Reconnecting" (`LiveIndicator`), the day strip, the game timer and the paused, emergency and game-over messages in a live region |
| LegoScrum sections | Facilitator (`ScrumSessionView`): Overview, Teams, Sprint (planning or review, velocity), Backlog, Participants; badges for teams without a capacity and an empty backlog in the lobby; the phase bar with its timer in the status bar. Player (`ScrumPlay`): Sprint, Velocity, Backlog, Survey, Help |
| `GameTimer` | "Game time 1:23:45" (hours only when there are any), "Time is up" at zero with a polite announcement, "(paused)" while the game is paused; it counts from the server's `timer_seconds_left`. A timer set in the lobby (`timer_minutes`, no seconds yet) shows "Game time 1:30:00 (starts with the game)" on the facilitator's page. It replaced `DayTimer`; `formatSeconds` moved here and `PhaseTimer` uses it |
| `GameTimerControl` (Overview) | "Length in minutes" (1 to 240, checked before the request), "Set game timer" / "Change game timer" in the lobby, "Start game timer" / "Restart game timer" during the game, "Stop game timer" (sends 0); hidden after the game |
| `BoardView` / `StageProgress` | Every card in a work stage shows the squares left in its stage as a number and as squares, full ones still to do: "Development 3 left of 5" (`squares_total`), "Development done", "No Testing work". The card chosen with "Work on it" gets a ring and a cap in its stage colour with "Selected", lifted above the other cards |
| `SpendPanel` | Names the chosen card and what it needs from its own stage: "ID-104 needs 3 Development points; you have 5" (`spendNeed()`), in a live region, with an edge in the card's stage colour. Below 75rem the panel of a chosen card is fixed to the bottom of the window; its slot in the desk keeps the height, so the board does not move, and the page scrolls only when the panel would cover the card. A new day, a move or the end of the game puts the card back; after the game the desk is gone |
| `CaptainPanel` | With `my_vote_id` set, the vote form gives way to "You voted for Anna." and "Change vote", which opens the form with the vote ticked (focus on it); "Keep my vote" or a saved vote closes it again and the focus returns to "Change vote" |
| `FeedbackList` | `FeedbackBlocks`: one `<details>` per feedback, labelled "Feedback 2 · day 8 · 14:32" (`feedbackLabel()`: number, the team's day of the draft, the local time of the approval), newest first and open, older ones folded. The player's Feedback section (`FeedbackCard`) lists `GET /teams/{id}/feedback`; `FeedbackHistory` in the facilitator's Assistant section lists `GET /sessions/{id}/feedback` per team (teams without feedback are left out) and reloads after an approval on the page (`onFeedbackPublished`) |
| `LogExport` | The XLSX and CSV downloads and the CSV of the refused actions, now under Settings |
| `CardTimes` | Results: Lead Time, Cycle Time and the elapsed time of the Kanban Guide for every card of one team (US-19) |

## LegoScrum (phase 2)

A simplified LegoScrum (US-26, US-29 to US-31, UC-03). The facilitator is the Product Owner; the
teams build on an online whiteboard (Q9), so the pages hold the plan, the timer, the review and
the velocity, not a LEGO canvas. `GameSession.kind` (`kanban` or `scrum`) decides which page is
shown; `src/scrum.ts` holds the phase names, the label of the next-phase button and the rule
when a sprint's velocity is shown (from its review on).

| Component | What it does |
| --- | --- |
| `ScrumSessionView` (page part) | The facilitator's LegoScrum page in sections (see above): phase bar, "Start sprint 1" with a checklist of what is missing (a team, a capacity for every team, a backlog), "Next phase: …" / "Next sprint: …" / "Finish the game", pause, restart of the phase timer, and the panels below. No events, rounds, results, export, dashboard, team boards or assistant. |
| `ScrumPhaseBar`, `PhaseTimer` | Sprint N of M, the four phases with the current one, the phase length and its countdown. At zero: "Time is up" in red, an `aria-live="assertive"` message and a short Web Audio tone once (silent where the browser refuses it) (US-31). |
| `ScrumTeamsPanel` | Add teams (lobby) and set each team's capacity (1 to 50); each team's own whiteboard link (https, checked like the shared one) with Save, Remove and an "Open" link, or "Uses the shared whiteboard" |
| `BoardLinkPanel`, `BoardLink` | "Shared whiteboard (fallback)": the session's https link for teams without their own; `BoardLink` opens a board in a new tab (`noopener`); `teamBoardUrl()` picks the team's link, else the shared one |
| `BacklogEditor` | Product backlog: add an item (title, 1 to 12 story points), change an estimate, move up or down (swaps priorities), delete an item that was never in a sprint; read-only outside the lobby and planning |
| `SprintPlanningPanel` | Per team: the items of the sprint ("2 of 4 items, 8 points"), an open item to add, "Remove"; the server's "Capacity N reached" is shown in the team's box. Read-only while sprinting. |
| `SprintReviewPanel` | Per team: its whiteboard link (else the shared one) next to its items; per item: optional note, "Accept", "Reject", status badge, accepted points so far; read-only in the retrospective |
| `VelocityPanel` | Table per team and sprint (planned points, velocity, accepted items, review notes) and CSS bars (velocity against planned points), no chart library |
| `ScrumPlay` (player) | Sprint and phase with the countdown and a one-line hint per phase, the team's sprint backlog with review results, the velocities of all teams, the product backlog, the team's own whiteboard link (else the shared one), the survey ("How confident are you in Scrum?") |

Live updates work as for Startup Flow: both pages follow the session's live stream
(`GET /sessions/{id}/live`); the facilitator's page then checks `GET /sessions/{id}/version`,
the player's page `GET /teams/{id}/version` (it includes the session's version), and
`GET /sessions/{id}/scrum` is fetched again on a change. `ScrumSessionView` does not poll by
itself: it gets the version and the stream's state from `SessionPage`.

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

- **Responsive:** no page scrolls sideways from 320 px to a projector, in both themes and with
  text at 200 %. The board follows the width of its own container, not of the window (container
  query `board`), because the same board stands beside the desk, in a facilitator's panel and
  alone: under 54rem one column at a time with a row of stage tabs (`StageTabs`), from 54rem all
  five columns with "In progress" above "Done", from 92rem the two lists side by side. The page
  scrolls, never a column. The points of the chosen card stay in reach: a panel at the bottom of
  the window under 75rem, the first panel of the sticky desk on a low laptop screen. Players
  switch sections with tabs, the facilitator has a sidebar that folds into a "Sections" menu under
  900 px. Tables keep their first column on a phone and show a shade where more columns follow.
  Text breaks inside long words (`overflow-wrap: anywhere`), so a 60-letter name cannot widen a
  page; on a wide screen (112rem) all sizes grow by an eighth for the back row.
- **Typefaces:** Bricolage Grotesque for headings and numbers, Instrument Sans for text, both from
  npm (`@fontsource-variable/*`) and served by the site itself: no request to another host, so the
  Content Security Policy allows none.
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
  back to the trigger afterwards, `CloseDayCheck` takes it when it opens and the team's "Close
  day" gets it back, the captain's panel heading takes it after "Close day N", the card form
  takes it on "Edit" and gives it back to the row's "Edit", the cards heading takes it after a
  removal, the AI card dialog takes it when it opens, the heading of a section takes it when the
  section opens from the sidebar, and the vote form and "Change vote" hand it to each other.
- **Announcements:** toasts are read out through two live regions that are in the page from the
  first render (polite for info, assertive for errors). They have `aria-live` but no role, so
  they never add a second `alert` or `status` next to the page's own banners. Info toasts close
  after 4 s; error toasts stay until they are dismissed.
- **Selects with lasting effects:** the team of a participant, the captain of a team and the
  story points of a backlog item use `CommitSelect`. A choice with the mouse or by touch is saved at once; with the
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
`AssistantPanel`, `CloseDayCheck`, `GameTimer`, `EventsPanel` (effect fields per effect, the
server's messages, the AI fill and the opt-in hint, `effect_text`; the library, the team picker,
the AI's event proposal), `ParticipantsPanel`, `RoundsPanel`, `StepBar`, `TeamBoardViewer` and
`App`; `PlayPage` and `Dice` also cover today's rules and the locked die. The feedback of 12
December: `TeamsPanel` (days, captain, votes, set captain, back to vote, close a day, the
forced close), `SessionCards` (card checks, editor, AI proposals, adding a card during the game),
`TeamPicker`, `BoardView` (In progress / Done, the overnight rule, stage tabs), `PlayPage` (`CaptainPanel`, the
vote, the captain's close, `eventsOfTeamDay`), `SessionPage` (per-team close only, WIP switch,
finish, the lobby's days and cards, `DaysSetting`), `SessionsPage` (days) and `validateDays`. LegoScrum: `scrum.test.ts`, `PhaseTimer` (with `ScrumPhaseBar`),
`BacklogEditor`, `ScrumTeamsPanel`, `SprintPlanningPanel`, `SprintReviewPanel`, `VelocityPanel`,
`BoardLinkPanel`, `ScrumSessionView`, `ScrumPlay`, plus LegoScrum cases in `SessionsPage` and
`PlayPage`; their shared test data is in `src/testing/scrumFixtures.ts`. The feedback of 13
December: `SectionLayout` (address, `aria-current`, focus on the heading, badges, the folded
menu), `GameTimer`, `FeedbackList` (labels, order, folding), `BoardView` (`StageProgress`, the
selected card), `PlayPage` (sections, badges, `spendNeed`, "You voted for …" and "Change vote",
the feedback blocks), `SessionPage` (sections, `GameTimerControl`, badges, the published
history), `ScrumSessionView` and `ScrumPlay` (their sections) and the new colour pairs in
`styles.contrast.test.ts`. The current list and count are in the latest `frontend` CI run.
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
│   ├── services/     http.ts, api.ts, sse.ts, authStorage.ts (no React)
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
