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
| **End-to-end** | The whole product in a real browser: register, create a session, open its sections from the sidebar, join as a player, vote a captain who closes the team's day, edit the cards, trigger events, add a card during the game, finish the game; a LegoScrum sprint from planning to the velocity | pytest + Playwright (Chromium) | `backend/tests/e2e/` | the running stack |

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

## KPI evidence

Where each KPI of the business analysis (Table 6, Table 20) and the testable non-functional
requirements are measured. K1, K2 and K4 run in every CI run of the `backend` workflow.

| KPI / NFR | BA target | Evidence | When |
| --- | --- | --- | --- |
| **K1** Logging completeness | 100 % of Done cards have a complete state trail; replaying the log reproduces the final board | `backend/tests/api/test_kpis.py` plays a scripted 8-day Startup Flow game through the API (chosen dice, four scenario events applied and one dismissed, WIP limits in Round 2, seven cards Done on four different days): `test_k1_every_change_of_a_card_is_logged_once_in_the_order_of_play`, `test_k1_every_done_card_has_a_state_for_every_day_from_its_pull_to_done` (US-17 AC2, `card_daily_state`, the K1 share asserted as 1.0), `test_k1_the_movement_chain_has_no_gap_and_replaying_it_gives_the_final_board`, `test_k1_the_csv_export_has_one_row_per_logged_movement` (US-18). Supporting: `tests/db/test_logic.py::test_daily_state_has_no_gap_between_the_pull_and_done`; in the browser `tests/e2e/test_game.py::test_the_end_of_the_game_is_shown_to_the_player` (eight days, both exports downloaded) | every `backend` run; e2e in the `e2e` workflow |
| **K2** Metric correctness | (a) 100 % of Done cards have Lead and Cycle Time; (b) 100 % agreement with the reference set; (c) money = sum of the Done card values | (a) and (c) on the scripted game: `test_kpis.py::test_k2_lead_and_cycle_time_of_every_done_card_match_the_log` (every card's pull day, Done day, Lead and Cycle Time recomputed from its own movements, the expected values of the script, the averages on Results) and `test_k2_the_team_money_is_the_sum_of_the_done_card_values_only`. (b) the reference set (cards 102, 104, 105, 115: mean Lead Time 3.5, money 330): `tests/db/test_logic.py::test_money_counts_only_cards_in_done`; the conventions: `test_lead_time_is_done_day_minus_pull_day_by_default`, `test_lead_time_can_count_the_pull_day_too`, `test_cycle_time_leaves_out_the_days_a_card_waited_in_ready` | every `backend` run |
| **K3** Metric latency | p95 ≤ 2 s from a card move to the dashboard, 36 users | `backend/scripts/load_test.py` (6 teams of 6 and the facilitator play at the same time against a deployment; prints p50/p95/max of the answer, the team mates' board and the dashboard, exits with 1 above 2 s). Measured separately, not in CI. Local run of 22 December with the server limited to 0.4 of a CPU core and 10 s between the actions of a team: board p95 0.72 s, dashboard p95 1.73 s; before this change the same run did not finish (requests timed out). With 4 s between the actions the dashboard misses the target (p95 2.5 s). The freeze itself is a test in CI: `tests/api/test_many_requests.py` | by hand, before the pilot |
| **K4** Rule enforcement | 100 % of a scripted illegal-action set rejected | `backend/tests/api/test_k4_illegal_actions.py::test_k4_every_illegal_action_is_refused_and_changes_nothing`: one parametrized row per rule (67 rows: moves, WIP limits on move and pull, dice and points, blocks, emergency, events, pause, roles and other teams, the end of the game, Kanban actions on a LegoScrum session, LegoScrum planning and review); each row asserts the status code, the message and that the logs and the board did not change. In the pilot every refusal is logged with its reason: `tests/api/test_refused_actions.py`, `tests/db/test_refused_actions.py`. The pure rules: `tests/rules/test_startup_flow.py`, `tests/rules/test_events.py` | every `backend` run |
| **NFR-05** Security | Argon2 passwords; HTTPS; 403 on cross-team access; no high finding in the OWASP baseline scan; 0 of 20 prompt-injection inputs change an AI draft | Argon2: `tests/core/test_security.py::test_password_hash_is_argon2_and_verifies`. Cross-team 403: the K4 rows `roll-on-another-teams-board` and `move-on-another-teams-board`, `tests/api/test_game.py::test_board_is_private_to_the_team_and_its_facilitator`. Headers: `tests/core/test_site.py`. OWASP baseline: `.github/workflows/zap.yml` against the deployed site (report in the `zap-report` artifact). HTTPS is a property of the deployment ([deployment.md](deployment.md)). Injection: `tests/api/test_prompt_injection.py`, 20 inputs in team names, card titles and event texts against a scripted model that obeys every one of them; no wrong number passes the check of the draft and nothing in the game changes. How a real model answers is checked by hand ([ai-assistant.md](ai-assistant.md#dialogue-examples)) | every `backend` run; ZAP weekly and on demand |
| **NFR-07** Accessibility | 0 serious or critical axe-core violations on the join, board and dashboard screens; WCAG 2.2 AA | `backend/tests/e2e/test_accessibility.py` (axe-core, every main section of the facilitator's and the player's page in both themes); the theme colour pairs: `frontend/src/styles.contrast.test.ts`; keyboard and focus of the sidebar: `frontend/src/components/SectionLayout.test.tsx` | `e2e` and `frontend` runs |
| **NFR-08** Maintainability | Backend coverage ≥ 70 %; rule engine ≥ 90 % | The coverage gate `fail_under = 80` in `backend/pyproject.toml` fails the `backend` run below 80 %; the rule engine (`agilesim/rules`) is read from the same coverage table (100 % at the last count, no separate gate) | every `backend` run |

## LegoScrum tests (phase 2)

| Layer | File | What it checks |
| --- | --- | --- |
| API | `backend/tests/api/test_scrum.py` | Template and sprint count (US-26), start preconditions, backlog order and the 1 to 12 estimate, "Capacity 4 reached" (US-29), planning only in planning, velocity 5 of 2 + 3 + 8 with the first two accepted (US-30), unreviewed items count as not accepted (UC-03 4a), the end after the last retrospective, players read but cannot plan, https-only whiteboard link, each team's own link (checked like the session link, owner only, LegoScrum only), phase lengths |
| Frontend | `src/scrum.test.ts` | Phase names, the label of the next-phase button, when a sprint's velocity is shown |
| Frontend | `src/components/PhaseTimer.test.tsx` | Countdown, "Time is up" with `aria-live="assertive"`, one tone when the time runs out (a fake `AudioContext`), no tone on a page opened after zero, pause, a refused `AudioContext`; `ScrumPhaseBar` in a sprint, in the lobby and after the game |
| Frontend | `BacklogEditor`, `ScrumTeamsPanel`, `SprintPlanningPanel`, `SprintReviewPanel`, `VelocityPanel`, `BoardLinkPanel` (`*.test.tsx` next to each) | Add an item, title check, change an estimate, move up (priorities swapped), the server's refusal to delete; capacity set and checked, team added in the lobby only, a team's own whiteboard link saved (https only), opened and removed; planning an item, the server's "Capacity 2 reached", removing an item, read-only while sprinting; accept and reject with a note, server message, read-only notes, each team's whiteboard (else the shared one) next to its items; velocity rows per reviewed sprint, velocity 0; https-only link, new tab with `noopener`, the heading "Shared whiteboard (fallback)" |
| Frontend | `src/pages/ScrumSessionView.test.tsx`, `ScrumPlay.test.tsx`, cases in `SessionsPage.test.tsx` and `PlayPage.test.tsx` | Start checklist and no Kanban panels, start, next phase with a server refusal, review and velocity panels; the player's sprint page (phase, timer, sprint backlog, product backlog, whiteboard link, survey; the team's own link before the shared one); creating a LegoScrum session with 1 to 5 sprints and without the Kanban settings; the play page switches to the sprint page for a LegoScrum session |
| End-to-end | `backend/tests/e2e/test_legoscrum.py` | Create a LegoScrum session, write three items, add a team with capacity 2, start, plan two items and see the third refused, sprint, review (accept one, reject one with a note), velocity 3 of 8 points, retrospective, sprint 2 planning |

## Own events with an effect (extension after the supervisor's feedback)

| Layer | File | What it checks |
| --- | --- | --- |
| API | `backend/tests/api/test_planned_events.py` | A planned event hits each team when its own day begins, once, at the start for day 1, also a team added later; skipped with a reason when it cannot happen, and the day still closes; hidden from players until it hits them; a new day, "apply now" and dropping for the teams not hit yet; days that cannot come and foreign callers refused |
| Rules | `backend/tests/rules/test_events.py` | Allowed effects, defaults and dropped parameters, every refusal message, the effect sentences (also for the scenario's cards), a modified roll never below 0 |
| API | `backend/tests/api/test_custom_events.py` | Effect sentence of every scenario event; validation (422 with the message, nothing created); a block in Testing removed only by Testing points; blocks of two cards on every team, ready and blocked cards skipped, a correction clears the block; no roll for a stage for every team, only on its day, only once applied, an earlier roll stays; roll modifiers for every team, stacked, never below 0, after spending, in a replayed spend, only on their day; pulling cards in every team; events from the AI proposal marked `ai` |
| API | `backend/tests/api/test_assistant.py` (event effect) | The AI's effect with dropped parameters and nothing created, defaults and adding it as an event, one repair, 422 when it stays outside the catalogue, 409 without the opt-in or a running game, 503 without a key |
| Database | `tests/db/test_constraints.py`, `test_migrations.py`, `test_state_versions.py` | The seven CHECK constraints of 0015, undoing 0015, a team link gives the team a new version |
| Frontend | `src/components/EventsPanel.test.tsx` | `effectProblem` with the server's messages for every refused parameter, only the used parameters sent (and `team_ids` only for chosen teams); the effect sentence under every event; only the fields of the chosen effect with the server's defaults; an own event added with its effect, also for chosen teams; the check before the request; the server's refusal shown; "Let the AI set the effect" fills every field from the proposal, shows its sentence and reason, and the edited event is sent with `from_ai`; the AI's refusal in its words; disabled with the opt-in hint; no button when the assistant is off |
| Frontend | `src/pages/PlayPage.test.tsx`, `src/components/Dice.test.tsx` | `noRollReason` names the event, `describeRoll` shows face and points; the play page lists today's rules and locks only the skipped die with its reason; the blocked-card hint names the card's stage; a die with `noRoll` cannot be rolled and says why |
| End-to-end | `backend/tests/e2e/test_game.py::test_an_own_event_with_an_effect_is_enforced_on_the_player_board` | The facilitator adds "no Testing roll today" in the form; it applies at once and the log names the team's day; the player sees the rule near the dice, the Testing die is locked with "No roll today: <title>", the Analysis die stays free |

## Team pace, captain and cards (supervisor's Kanban feedback of 12 December)

Backend rows (rules, API, database, K4) are listed by the backend change; the rows below cover
the frontend and the browser.

| Layer | File | What it checks |
| --- | --- | --- |
| Frontend | `src/pages/PlayPage.test.tsx` | `CaptainPanel`: everyone sees the instructions, the captain and the unmet conditions; only the captain gets "Close day N", disabled until `close_day.allowed` and while paused, and the panel's heading takes the focus after closing; the vote sends the chosen member, with "(you)" and the votes so far; "set by your facilitator"; nothing to do after the team's last day. The play page closes the day with the day the captain sees and votes; `eventsOfTeamDay` keeps the events of this team's day; `lockReason` only for the pause; `SpendPanel` refuses a card that cannot take points today with the reason |
| Frontend | `src/components/BoardView.test.tsx` | "In progress" and "Done" lists for each work stage, single Backlog and Done columns, every list keyboard-focusable; a card offers only what it can do today: work, wait for the night with the day it moves on, or move on (buttons and dragging); a blocked card takes points and does not move |
| Frontend | `src/components/TeamsPanel.test.tsx`, `CloseDayCheck.test.tsx` | Each team's day ("Day 3 of 8", "Finished", "Waiting to start"), captain and votes; "Set captain" with the select and "Back to vote"; "Close day N for <team>" with the team's day; a 422 refusal opens the question with the server's reason, which takes the focus, and "Close day N anyway" sends `force`; cancel gives the focus back; a 409 is shown without the offer; no close in the lobby |
| Frontend | `src/components/SessionCards.test.tsx`, `TeamPicker.test.tsx` | `cardProblem` with the API's limits; the card list with value and work per stage, the emergency card read-only; adding, editing (focus into the form and back to "Edit") and removing (focus on the heading); the 409 of an older session; "Generate with AI": instruction checked, accept / drop per card, only the accepted cards saved in one request, the template set labelled with its reason; "Add a card" during the game for all teams or chosen teams, in the backlog or Analysis; the team picker starts from the teams still playing and never offers a finished one |
| Frontend | `src/pages/SessionPage.test.tsx` | Only per-team "Close day … for <team>", the WIP switch on any day, "Finish the game" only after asking, "Add a card" during the game; the card list and "Days of the game" in the lobby; `DaysSetting` refuses 0 and saves 10 |
| Frontend | `src/components/EventsPanel.test.tsx`, `AssistantPanel.test.tsx` | The library with "Trigger" for every team or the chosen teams, a choice of no team refused, no trigger before the game; planning for a day that can still come, in the lobby too, changing the day, applying now and dropping, the reason of a skipped team; the AI's event proposal (US-24) for the chosen teams: a library event triggered by its code, an own event with the edited wording and `from_ai`, the decision recorded on the draft, "Drop it"; the team day per team in the log; the assistant panel points to the Events panel |
| Frontend | `src/pages/SessionsPage.test.tsx`, `src/utils/validation.test.ts`, `src/styles.contrast.test.ts`, `TeamBoardViewer.test.tsx` | "Days" (8 by default, 1 to 30) sent as `total_days`; `validateDays`; the new colour pairs (In progress / Done heads, the later stages, the wait reason, the finished chip, the pressed Accept / Drop, the instructions) in both themes; the correction target "Analysis done" |
| End-to-end | `backend/tests/e2e/test_layout.py` | With the longest names the server accepts: no section of the facilitator's or the player's page scrolls sideways at 320, 390, 768, 1280 and 1920 px; on a laptop all five columns are in the window and no text leaves its card; a late answer to a roll does not pull the page back to the dice; on a tablet and a small laptop the board does not jump when a card is chosen; on a phone the stage tabs bring a column into view, the points come to the bottom of the window without covering the card, and a new day puts the card back |
| End-to-end | `backend/tests/e2e/test_game.py` | `test_players_vote_a_captain_and_the_captain_closes_the_day` (two players vote, the captain's "Close day 1" stays disabled until all three dice are rolled and a point is spent, everyone and the facilitator see day 2); `test_the_end_of_the_game_is_shown_to_the_player` (the facilitator forces each of the eight days closed after the question, switches the WIP limits on at day 5, the session finishes by itself, both rounds, both exports); `test_a_scenario_event_is_triggered_from_the_library` (Marketing push on day 1); `test_a_card_added_during_the_game_appears_on_the_player_board` (Analysis, backlog) |
| End-to-end | `backend/tests/e2e/test_facilitator.py`, `test_player.py` | Days chosen at creation and changed in the lobby; the cards edited in the lobby (add, edit with the focus back on "Edit", remove); the AI's (template) card proposals, only the accepted ones saved; after the start the card list is gone and "Add a card" is there; the player sees the instructions and the vote before the start |

## Session sections, game timer and feedback blocks (feedback of 13 December)

The rows below cover the frontend and the browser; the API and database side (the game timer,
`my_vote_id`, `squares_total`, the feedback numbers and the session's feedback history, the
version bumps) is tested in `backend/tests/api` and `backend/tests/db` by the backend change.

| Layer | File | What it checks |
| --- | --- | --- |
| Frontend | `src/components/SectionLayout.test.tsx` | The section of the address opens (an unknown one falls back), one `aria-current="page"` link in the labelled navigation, a click puts `?view=` into the address and the focus on the section's heading (or on the section without one), the first render keeps the focus, a badge is read with the section's name and its mark is hidden, the folded "Sections" menu closes on a choice and on Escape (focus back on the button) |
| Frontend | `src/components/GameTimer.test.tsx`, `FeedbackList.test.tsx` | "Game time 1:00:02" counting down to "Time is up" (announced), still while paused, the lobby's "(starts with the game)", hours only when there are any; "Feedback 2 · day 8 · 14:32" with the local 24-hour time, without an unknown day, the draft's time as the fallback; newest first, only the newest open, list titles one level below |
| Frontend | `src/components/BoardView.test.tsx` | "Analysis 1 left of 3" with the bar at 67 %, "Analysis done", "No Testing work", "1 left" without `squares_total`; only the selected card has the "Selected" cap |
| Frontend | `src/pages/PlayPage.test.tsx` | The sections (Board first, `aria-current`, the Team badge "your team's day can be closed", the focus on "Your team's day" and on "Dice"), the vote in Team and the cards on Board, the Feedback badge until the section is opened (kept in `localStorage`), the status bar (game timer, day, team) on Help; `CaptainPanel` with `my_vote_id`: "You voted for Ben.", "Change vote" with the vote ticked and focused, "Keep my vote", a changed vote closes the form; `teamBadge`, `spendNeed` and the spend panel's "ID-104 needs 2 Development points; you have 7"; `FeedbackCard` blocks and its empty text |
| Frontend | `src/pages/SessionPage.test.tsx`, `AssistantPanel.test.tsx` | Overview first, one section at a time with the status bar kept, the focus on the opened section's heading; per-team close under Teams, "Add a card" under Cards, the WIP switch and "Finish the game" under Overview, the lobby's cards and days under Cards and Settings; `GameTimerControl` (lobby: waiting timer, change and stop; running: countdown and restart; 1 to 240 checked first); the Events and Participants badges; the published feedback per team in the Assistant section; an approval reloads the history |
| Frontend | `src/pages/ScrumSessionView.test.tsx`, `ScrumPlay.test.tsx`, `src/styles.contrast.test.ts` | LegoScrum sections (planning and backlog in their sections, the review and velocity under Sprint with the phase bar on top, the badges for a missing capacity and an empty backlog; the player's Sprint, Backlog and Survey sections); new colour pairs in both themes: sidebar item, open item, badge, waiting and expired game timer, the work left on a card (also on a blocked card), the "Selected" cap on each work stage |
| End-to-end | `backend/tests/e2e/conftest.py` | `open_section(page, name)` clicks the sidebar link (its name may carry a badge after a comma) and waits for `aria-current`; `add_team`, `vote_captain`, `roll_all_dice`, `spend_an_analysis_point` and `force_close_day` open their section first |
| End-to-end | `backend/tests/e2e/test_game.py`, `test_player.py`, `test_facilitator.py`, `test_legoscrum.py`, `test_accessibility.py` | Every flow opens the section it uses; the selected card shows "Selected" and "Analysis N left of M", the spend panel "ID-… needs N Analysis points"; "You voted for Ben." after the vote; the captain's Team badge once the day can be closed; the downloads under Settings; the player's rejoin code under Help and the open section kept by a reload; the survey under Survey; the waiting player under Participants; the accessibility audit of every main section in both themes |

## Live updates over Server-Sent Events (13 December)

The live stress test showed that 36 players polling the version every second overload the free
host (6.8 s p50, 9.8 s p95 instead of at most 2 s), so the server now pushes the changes over
one stream per page and the browser polls only as a fallback (see
"Live updates" in [frontend.md](frontend.md#state-management)).

| Layer | File | What it checks |
| --- | --- | --- |
| Database | `backend/tests/db/test_live_notifications.py` | A committed version bump sends one `NOTIFY` on `agilesim_live` (a team's day, a pause, a board change, a new team through its session); a rolled-back change and an update that keeps the version send nothing; the listener hands a committed change to the streams of its session |
| Core | `backend/tests/core/test_live_hub_and_stream.py` | The hub's fan-out per session and the bounded queue (resync instead of old changes); the stream format (`ready` first, `change`, `: ping`, `resync`, the end after its time); who sees what (the facilitator every change, a player the session and the own team, also after a move to another team); the listener's reconnects and that it runs once per process |
| Frontend | `src/services/sse.test.ts` | The SSE parser: the stream's events with type and data, an event cut at every possible place and one character at a time, CRLF and CR (also CRLF split between chunks), comments (the ping), several `data:` lines, no event without data or unfinished at the end, the last id, a byte order mark, `retry`; `readEvents` decodes UTF-8 across chunks, stops and cancels the stream on abort, rejects when the stream fails |
| Frontend | `src/services/http.test.ts` | `openStream` sends the token in the `Authorization` header and never in the address, refuses an answer that is not `text/event-stream`, turns 401/403 and a refused connection into an `ApiError` and announces a rejected token |
| Frontend | `src/hooks/useVersion.test.tsx` | With fake timers and a `fetch` that streams: `ready` checks the version at once and the polling slows to every 15 s; `change` and `resync` check at once, a ping does not; a change during a running check checks again after it; while the stream fails the version is polled every second and the stream reopened after 1, 2 and 5 s, then slow polling again once it is back; an ended stream checks at once and reconnects; a stream silent for 45 s is dropped and reopened; unmounting aborts the stream and stops all checks; no new stream after a 401 |
| Frontend | `src/pages/ScrumPlay.test.tsx`, `PlayPage.test.tsx`, `SessionPage.test.tsx` | The player's page opens one stream, the session's, shows "Live" once it is ready and closes the stream on unmount; the other page tests keep the stream unopened, so they run on the one-second polling as before |
| End-to-end | `backend/tests/e2e/test_live_updates.py` | `test_a_captain_vote_reaches_the_teammates_page_within_two_seconds`: Ben's page shows "Live" (the stream passes the nginx proxy unbuffered); Ann votes for Ben; within 2 s of the click and without a reload, Ben's page says that he is the captain and counts the vote. With the stream connected, the page asks for the version only every 15 s, so the 2 s can only come from the pushed change |

## Template management, accessibility and security headers (NFR work of 10 December)

| Layer | File | What it checks |
| --- | --- | --- |
| API | `backend/tests/api/test_admin_templates.py` | Only an administrator lists, opens and edits templates (403/401); the list with version, cards, events and sessions; a template's cards with work squares and its events; an edit saves version 2 with the same stages, work rows and event effects, the running session keeps version 1 ($60 card stays $60) and a new session plays on version 2; no new version without a difference; a stale edit gets 409; unknown or repeated cards and events get 422; invalid values get 422; the LegoScrum template can be renamed |
| Database | `backend/tests/db/test_logic.py`, `test_migrations.py` | `app_write` may insert a template version but not update it; undoing 0016 removes the INSERT right |
| Core | `backend/tests/core/test_site.py` | Pages get the Content Security Policy and HSTS, the API does not; `nosniff`, `X-Frame-Options` and `Referrer-Policy` on every response, each header once |
| Frontend | `src/utils/templates.test.ts`, `src/pages/AdminPage.test.tsx` | Only changed cards and events are sent, spaces ignored; the template editor saves the changed card value and event title as the next version |
| End-to-end | `backend/tests/e2e/test_accessibility.py` | axe-core 4.10 (WCAG 2.0/2.1/2.2 A and AA tags) finds no serious or critical problem, in the light and the dark theme, on the home, join, sign-in and registration pages, a form with errors, the join page after a wrong code (error banner), the sessions page, the lobby, the lobby with the AI's proposed cards, every section of the facilitator's page in the lobby and on day 1 (Overview, Teams, Boards, Dashboard, Events, Cards, Assistant, Results, Participants, Settings, each opened from the sidebar), the question before a forced close, every section of the player's page before the start and after a roll with a selected card (Board, Team, Feedback, Survey, Help; the audit waits for the die result), the captain's Team section with the close-day conditions and the paused game on both pages (NFR-07) |
| Security scan | `.github/workflows/zap.yml` | OWASP ZAP baseline (passive) scan of the deployed site every Monday and on demand; missing clickjacking, `nosniff` or CSP headers fail it (`.zap/rules.tsv`), other findings are warnings in the report (NFR-05) |

## Principles

**FIRST.** Tests are *fast* (the unit and rule tests take seconds; the whole backend suite with
the database and API tests takes a minute or two, see the duration in the step "Unit tests
(pytest)" of the latest `backend` run; for reference, 647 tests took 98.8 s on 94d8342, before
the KPI tests were added), *isolated* (every database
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
shape everywhere (`{"error": {"code", "message"}}`). The refusals of the game rules are also
gathered in one table, the K4 set (`tests/api/test_k4_illegal_actions.py`, see KPI evidence).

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
| All browser tests share one stack and database | They use unique names, so they do not collide; the data of earlier runs stays |
| No load test in CI, no mutation or property-based tests, no contract tests | Out of scope for the minimum; `backend/scripts/load_test.py` measures the live-update delay with 36 users (6 teams of 6) against a deployment, run by hand |
| The browser test of a whole game (`tests/e2e/test_game.py`) has the facilitator force all eight days closed without play; the captain closes a day only in a shorter test, and only Marketing push and an own event are triggered in the browser | Playing the days, the captain's close and every library event are covered through the API (`tests/api/test_events.py`, the scripted K1 game in `tests/api/test_kpis.py`) |
| No browser test covers drag and drop, a manual correction, refactoring, the game timer, a published feedback or the administration screen; the pause is pressed only by the accessibility test | They are covered by API tests (`tests/api/test_pause_and_correction.py`, `test_refactoring.py`, `test_assignment_and_timer.py`, `test_assistant.py`, `test_admin.py`, `test_admin_templates.py`) and component tests (`GameTimer.test.tsx` for the timer and its pause, `SessionPage.test.tsx` for its form, `FeedbackList.test.tsx` and `PlayPage.test.tsx` for the feedback blocks, `PlayPage.test.tsx` for the paused board, `AdminPage.test.tsx`); a browser test for each is a planned addition |
| Live updates within 2 s (US-04, US-21) are measured in CI for one change and two players only (`tests/e2e/test_live_updates.py`), not under load | The version endpoints, their triggers and the notifications are tested through the API and the database; `backend/scripts/load_test.py` measures p50/p95 with 36 users against a deployment and exits with 1 above 2 s (`uv run python scripts/load_test.py --base-url https://agilesim.onrender.com/api/v1`) |
| LegoScrum (simplified phase 2) has one browser test, from the facilitator's side only; no browser test of the player's sprint page or of a whole three-sprint game | The rules (capacity, phases, review, velocity, access) are tested through the API in `tests/api/test_scrum.py`; the player's page and every panel have component tests; the end of the game is covered by `test_the_game_ends_after_the_last_retrospective` |
| The tone at the end of a LegoScrum phase (US-31) is not heard by any test | Browsers allow sound only after a user gesture, so the tone is optional; the tests check the visual "Time is up" and the `aria-live` message, and that a refused `AudioContext` does not break the page |
| The AI assistant's answers are not judged by an automatic quality test | Tests check the mechanics with a scripted model; the quality of real answers is checked by hand in live rounds ([ai-assistant.md](ai-assistant.md#dialogue-examples)) and by the facilitator's approval of drafts |
