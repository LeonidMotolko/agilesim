# AgileSim database

PostgreSQL 17, schema `public`, managed only through Alembic migrations
(`backend/agilesim/db/migrations/versions/`). Models: `backend/agilesim/db/models.py`.

| File | Purpose |
| --- | --- |
| [er-diagram.svg](er-diagram.svg) / [er-diagram.mmd](er-diagram.mmd) | Logical schema (Mermaid source and rendered image) |
| [schema.sql](schema.sql) | DDL script: the SQL that the migrations run (`alembic upgrade head --sql`) |
| this file | Data dictionary, integrity rules, roles, indexes, versioning |

![Logical schema](er-diagram.svg)

The diagram shows the key columns only; the full list of columns is in the
[data dictionary](#data-dictionary).

The tables fall into four blocks; the diagram shows each block in its own colour:

* **Scenario catalogue** (blue) (reference data): `scenarios`, `scenario_stages`, `scenario_cards`,
  `scenario_card_work`, `scenario_events`. Changed by migrations and the data script
  `db/demo/backlog.sql` (the DB role `app_admin`). The administration page (US-28) never changes a
  stored template: an edit of card titles, values or event texts is inserted as the next
  `version` (0016, INSERT only), new sessions take the latest version and existing sessions keep
  theirs. Since 0017 every new Startup Flow session gets a private copy of the latest version
  (`scenarios.owner_session_id`): the facilitator edits that session's cards in the lobby and
  adds cards during the game, and the shared versions stay unchangeable (trigger
  `guard_card_list()`). Sessions created before 0017 keep the shared version, read only.
* **Accounts and sessions** (green): `facilitators`, `game_sessions`, `session_stage_limits`, `teams`,
  `participants`.
* **Game state** (yellow): `cards`, `card_work`, `game_events`, `game_event_teams` (which team
  an event hit and on which day of that team, 0017), `team_retrospectives` (0020), `refused_actions` (0021), `survey_responses`, `ai_drafts`,
  and for LegoScrum (0014) `backlog_items` (the product backlog of a session) and `sprint_items`
  (an item a team planned in a sprint, with the review result). A LegoScrum session is a
  `game_sessions` row with `sprint_count` set; it uses no cards, stages or events. The velocity
  of a sprint (US-30) is not stored: it is the sum of `story_points` of the team's `accepted`
  sprint items of that sprint.
* **Append-only logs** (red): `card_movements`, `dice_rolls`, `point_spends`. The metrics (Lead Time,
  money, daily states) are computed from `card_movements` by views.

## Design decisions

**Third normal form.** Facts are stored once. A team's `cards` row holds only the team's own
state (current column, blocked flag); title, value and the work each stage needs are read from
the scenario card. The work still open per stage is one row per stage in `card_work`
(no repeating columns such as `analysis_left`, `development_left`). The scenario's stages are rows of
`scenario_stages`, not columns or an enum, so another scenario can have other columns.
`scenario_card_work.scenario_id` repeats the scenario on purpose: two composite foreign keys use it
to guarantee that a card and a stage belong to the same scenario without a trigger.

**Where the schema is deliberately not minimal.** Each of these columns depends on another
non-key column; each is kept for a stated reason and cannot drift from its source:

* `cards.stage_id/stage_state` is the *current* position and could be derived from the log; it is
  kept (and synchronised by a trigger) because the board reads it on every request.
* `card_movements.team_id` and `point_spends.team_id` follow from `card_id`; they are the second
  half of the composite foreign key to `cards (id, team_id)` (so they cannot disagree with the
  card) and scope the idempotency key `(team_id, request_id)`.
* `participants.session_id` follows from `team_id` when a team is chosen; it is needed because
  `team_id` is optional (a player waits in the lobby without a team), and the composite foreign
  key to `teams (id, session_id)` keeps both consistent.
* `point_spends.squares_crossed` follows from `points_spent` and whether the two stages are equal;
  it records the outcome the players saw, and `ck_point_spends_half_value_rule` rejects any value
  that does not match the rule.
* `game_events.day/title/description` start as a copy of the scenario event for
  `source = template`; the table also holds AI and manual events that have no catalogue row, so
  the text of every event of a session is in one place.

`card_movements` stores stage ids of the moment, which are immutable because a scenario version
is never edited after it is used (a change is a new `version` row).

**No JSON.** No column stores JSON or JSONB. Scenario rules that are not tabular (event effects)
are a closed list in `scenario_events.effect`, applied by the services (`services/events.py`);
the game rules are pure functions in `rules/startup_flow.py`.

**Enumerations** are `varchar` columns with a CHECK constraint listing the values (`*_valid`
constraints), not native PostgreSQL enums, so a new value is a one-line migration.

**Money** is `numeric(10,2)`; all points in time are `timestamptz`; days of the game are
`smallint` (the game has 8 days).

**Passwords** are never stored in plain text. `facilitators.password_hash` must be a complete
Argon2 hash in the PHC string format (`$argon2id$v=19$m=...,t=...,p=...$salt$hash`) or a complete
bcrypt hash (`$2b$12$` and 53 characters) (`ck_facilitators_password_hashed`, migration 0005), so
plain text, MD5 and SHA-1 are rejected by the database itself.

**Join tokens.** Participants have no password: they hold a random join token of which only the
SHA-256 hash is stored (`participants.token_hash`, lower-case hex, unique). A fast hash is enough
here because the token is not chosen by a person: the API must generate it with a CSPRNG and at
least 128 bits of entropy (for example `secrets.token_urlsafe(32)`), so guessing it from the hash
is infeasible, while a deterministic hash lets the API find the participant by an index lookup.
Slow password hashes (Argon2, bcrypt) are for low-entropy secrets that people choose.

## Integrity and transactions

* Every table has a primary key; every relationship is a foreign key with an `ON DELETE` rule:
  `CASCADE` for owned data (a session owns its teams, cards, logs), `RESTRICT` for catalogue data
  and for the facilitator of a session, `SET NULL` for optional actors, so removing a participant
  anonymises the log instead of deleting history. The one foreign key with the default rule
  (`NO ACTION`) is `participants (team_id, session_id)`: a team that still has members cannot be
  deleted on its own, while deleting the whole session removes teams and participants together
  (the check runs at the end of the statement).
* Business rules that fit in one row are CHECK constraints: dice value 1 to 6, join code format
  (`^[A-Z0-9]{6}$`), manual log rows need a comment and a facilitator, an applied event needs its
  timestamps, help points count half rounded down (`ck_point_spends_half_value_rule`), and more.
* Rules that span rows are UNIQUE constraints: one roll per team, stage and day; one log row per
  `(team, request_id)` (this makes retried requests idempotent); one instance of a scenario event
  per session; one answer per participant and survey phase.
* Composite foreign keys keep related rows inside one team or session: a log row's card must
  belong to the log row's team; a participant's team must belong to the participant's session.
* Each game action is one transaction in the API (`services/game.py`): the log row, the card
  update (done by trigger) and the work squares change commit or roll back together. Isolation is the PostgreSQL default (read committed); two concurrent moves of one card
  cannot both succeed because the `apply_card_movement` trigger updates the card only if it is
  still where the move says (a move without a source stage locks the card and is accepted only as
  its first movement).
* Known limit: stage references in the game tables (`cards.stage_id`, `card_work.stage_id`,
  `session_stage_limits.stage_id`, the stage columns of the logs) and `cards.scenario_card_id`
  point at existing catalogue rows, but the database does not check that they belong to the
  *session's* scenario (only `scenario_card_work` checks this, with composite keys). The API
  takes them from the session's scenario. The catalogue holds several scenarios (Startup Flow,
  LegoScrum since 0014) and, since 0016, a new version row for every template edit, so this check
  rests on the API alone.

## Functions, triggers and views (migrations 0002, 0005, 0007, 0013, 0014, 0015, 0017, 0018, 0019, 0020, 0021 and 0022)

| Object | What it does |
| --- | --- |
| `forbid_modification()` + triggers `*_append_only` | `card_movements`, `dice_rolls` and `point_spends` reject direct UPDATE and DELETE. Cascades (deleting a session) and the anonymising `SET NULL` still work because they arrive from a foreign-key trigger one level deeper (`pg_trigger_depth()`). |
| `apply_card_movement()` + trigger `card_movements_apply` | After a log row is inserted, moves the card to the logged position; refuses a move whose source position is stale. A row without a source stage (a card entering the board directly, such as the emergency card) is accepted only as the card's first movement. |
| `set_updated_at()` + triggers `*_set_updated_at` | Maintains `updated_at` on `facilitators`, `game_sessions`, `cards`. |
| sequence `state_version_seq` + triggers (0013) | Set `teams.state_version` when a card of the team is updated, a log row, die roll or point spend is inserted, or `refactored_on_day` changes (and `capacity` in 0014, `board_url` in 0015); set `game_sessions.state_version` on any update of the session, a new or changed event, a participant joining, changing or leaving, and a new team. `GET /sessions/{id}/version` and `GET /teams/{id}/version` read these numbers; the browser checks them when the live stream reports a change (0019), every 15 s as a safety net, or every second without a stream, and reloads only when they change. |
| `bump_backlog_session_version()`, `bump_sprint_session_version()` + triggers `backlog_items_session_version`, `sprint_items_session_version` (0014) | Set `game_sessions.state_version` when a LegoScrum backlog item or a sprint item is inserted, changed or deleted (the sprint item finds its session through its team), so a page that polls the session's version sees the change. 0014 also adds `teams_capacity_version` and 0015 `teams_board_url_version`, both on `set_state_version()`. |
| `guard_card_list()` + triggers `scenario_cards_guard`, `scenario_card_work_guard` (0017) | `app_write` may UPDATE and DELETE card list rows (0017 grant) only on the private copy of a session that is still in the lobby; anything else, a shared template version above all, is refused (`restrict_violation`). A row never moves to another scenario. The schema owner, `app_admin` (migrations, data repairs) and a cascade from a deleted card or session (a nested trigger) pass. INSERT stays as in 0016: a card the facilitator writes during the game is an INSERT into the private copy. |
| `bump_card_list_version()` + triggers `scenario_cards_session_version`, `scenario_card_work_session_version` (0017) | A new, changed or deleted card or work row of a private copy gives the owning session a new `state_version`, so the facilitator's page reloads the card list. |
| triggers `teams_play_version`, `cards_new_team_version`, `game_event_teams_team_version` (0017) | Give the team a new `state_version` when its day, finished state, captain or round start changes, when a card is added to its board (a card the facilitator writes during the game), and when an event hits it. A captain vote gives the team a new version (`participants_vote_team_version`, 0021; before, it gave the session one, and every player of every team reloaded). |
| trigger `ai_drafts_feedback_team_version` (0018) | Gives the team a new `state_version` (`bump_team_version()`) when a retrospective feedback of the team is approved, edited or not: on INSERT or on UPDATE OF `status`, `content`, only WHEN `kind = 'retro_feedback'`, `status = 'approved'` and `team_id` is set. The players' page polls the team's version and shows the published feedback within 1-2 s; a new draft, a rejection or an event proposal changes nothing they see. |
| `bump_survey_version()` + trigger `survey_responses_version` (0018) | A stored survey answer (INSERT or UPDATE) gives the player's team a new `state_version`, or the session's own number when the player has no team yet, so the player's page and the facilitator's survey results reload. |
| `notify_live_change()` + triggers `teams_live_notify`, `game_sessions_live_notify` (0019) | AFTER UPDATE FOR EACH ROW, WHEN `OLD.state_version IS DISTINCT FROM NEW.state_version`: `pg_notify('agilesim_live', …)` with `{"scope": "team", "id": <team>, "session_id": <session>}` or `{"scope": "session", "id": <session>, "session_id": <session>}`. PostgreSQL delivers a notification only at commit (nothing for a rolled-back change) and once per transaction for identical payloads, so a request that moves several cards sends one. A plain AFTER UPDATE, not `UPDATE OF state_version`: a column list sees only the SET list of the statement, and most numbers are set by the BEFORE triggers on `set_state_version()` (a new day, a captain, a pause, any session update). Every bump is an UPDATE of `teams` or `game_sessions` (a new team or participant bumps its session), so no INSERT trigger is needed. One `LISTEN agilesim_live` connection per API process (`backend/agilesim/live/`) passes the change to the open event streams `GET /sessions/{id}/live` (Server-Sent Events); the browser then checks its version as before. |
| `notify_live_change()` as DEFERRED constraint triggers (0021) | The notification also carries `version`, the `state_version` at the commit, so a page knows what changed without asking for the version. Deferred to the commit, a request that bumps a team several times sends one notification. |
| trigger `team_retrospectives_team_version` (0020) | Gives the team a new `state_version` (`bump_team_version()`) when its retrospective starts or ends, so the team's boards lock or open and the facilitator is told at once. |
| `mask_email(text)` | `anna.k@example.com` becomes `a***@example.com`. |
| `mask_name(text)` | `Anna Kowalska` becomes `A***` (0005). |
| view `facilitators_masked` | Facilitators without the password hash, with a masked name and e-mail (`display_name_masked`, `email_masked`); the only way `app_read` sees who an account belongs to. |
| view `participants_masked` | Participants without the join-token hash and with a masked name (`display_name_masked`) (0005). |
| view `card_flow` | Per card: pull day, Done day, Lead Time under the session's counting convention (default `difference`: Done day minus pull day; `inclusive` adds 1) and Cycle Time (0007). Cycle Time under the default definition `active` leaves out the waiting days: days between the pull and Done on which the card did not move and stayed in a "ready" state since an earlier day (US-19: Analysis on day 1, ready on days 2 and 3, Development on day 4, Test on day 5, Done on day 6 gives Lead Time 5 and Cycle Time 3); under `elapsed` it equals Lead Time. Corrections are respected: the days are those of the latest pull (or direct entry) and the latest arrival in Done, and they count only while the card is out of the backlog or in Done, so a card moved back out of Done has no Done day and earns no money. |
| view `card_daily_state` | One row per card and day from the pull to Done (or the current day of the card's team, since 0017), carrying the last logged position forward. This is the layout of the supervisor's logging table. All days in the logs are team days, so Lead Time and Cycle Time count the days of the card's own team. |
| view `team_results` | Cards done, money earned (only cards in Done), average Lead Time, the rank of the team in its session (window function) and average Cycle Time (0007). |

**Export of the log (US-18).** `GET /api/v1/sessions/{id}/export.xlsx` writes one sheet per
team in the layout of the supervisor's logging table: a row per card (also the cards never
pulled, with empty cells), the day each state was entered since the last pull (Analysis,
Development and "To test", each in progress and ready), the Done day, the income of Done cards,
Lead Time and Cycle Time from `card_flow`, and a total row. `…/export.csv` has one row per
`card_movements` row: team, day, time (UTC), card, from, to, who (player name, the facilitator's
display name for her manual corrections, or `system`), request id, manual correction and its
comment. A cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading
`'`, so a spreadsheet does not run it as a formula. Only the facilitator of the session can
export; the XLSX file is written with the standard library (`core/xlsx.py`).

**Survey (US-25).** A player answers the confidence question (1 to 5) once before the game (lobby
or running game, `pre`) and once after it (`post`) through `POST /participants/me/survey`.
`GET /sessions/{id}/survey` gives the facilitator the answers, the number of pairs and the means;
`…/survey.csv` exports them (display name, pre, post). A stored answer gives the player's team
(or, without a team, the session) a new `state_version` (0018), so the pages reload.

## Roles and access (migration 0003)

| Role | Login | Rights |
| --- | --- | --- |
| `app_read` | no | SELECT on all tables and views, except the personal columns: `facilitators.email`, `facilitators.password_hash`, `facilitators.display_name`, `participants.display_name`, `participants.token_hash` (column-level grants). Sees names and e-mails only masked, through `facilitators_masked` and `participants_masked`. |
| `app_write` | no | Inherits `app_read`. INSERT/UPDATE/DELETE on game state; INSERT only on the three logs (the triggers are a second lock); SELECT/INSERT/UPDATE on `facilitators` and SELECT on `participants` (the API shows names, checks password hashes and join tokens); INSERT only on the five catalogue tables (0016: an administrator's template edit is saved as a new version; UPDATE and DELETE of the catalogue stay with `app_admin`), and UPDATE and DELETE on `scenario_cards` and `scenario_card_work`, limited by the trigger `guard_card_list()` to the private card list of a session in the lobby (0017); INSERT and UPDATE of `day` only on `game_event_teams` (0017); INSERT and UPDATE of `ended_at` only on `team_retrospectives` (0020); INSERT only on `refused_actions` (0021). |
| `app_admin` | no | All privileges on the schema's tables and views, plus CREATE in the schema: catalogue changes and maintenance. |
| `agilesim_app` | yes | The role the API connects with (`AGILESIM_DATABASE_URL`). Member of `app_write`. Not a superuser, owns nothing. Created by `db/init/10-app-role.sh` in Docker Compose and CI; on Render it is created by hand ([deployment.md](deployment.md#setting-it-up-once), step "Limited database role"), and until then the API uses the database owner. |
| migration role (`POSTGRES_USER`) | yes | Runs the migrations only (`AGILESIM_MIGRATION_DATABASE_URL`) and owns the objects they create. In the Docker setup this is the bootstrap superuser of the official PostgreSQL image; the API never uses it. |

In Docker Compose and CI the application never runs under the superuser (CI checks it). On the
free Render database the owner role is not a superuser either, but it owns the schema, so the step
"Limited database role" of the deployment guide matters. No table or view is granted to `PUBLIC` (it keeps
only the PostgreSQL 17 defaults: USAGE, not CREATE, on schema `public`, and EXECUTE on functions).
New tables get **no** automatic grants: add the grant in the migration that creates the table.
The test `test_every_table_and_view_is_readable_by_app_read` fails when a table was forgotten.

Game roles are a different layer: a *facilitator* owns sessions (`game_sessions.facilitator_id`) and
may act on all of its teams; a *participant* is bound to one team of one session
(`participants.team_id`) and acts only on that team. The services enforce this (for example
`GameService._play_context` and `_authorize_view`), and the API tests check the 403 answers.
An *administrator* is a facilitator whose e-mail is in `AGILESIM_ADMIN_EMAILS` (US-28). She can
switch accounts off (`facilitators.is_active`), delete a participant (the survey answers are
deleted by cascade; the logs keep the moves and set the actor to NULL), delete a finished
session with everything in it, and save edited scenario templates as new versions.

## Indexes (and why)

Primary keys and UNIQUE constraints already create indexes (join code, team name per session,
request ids, the roll rule). Additional indexes exist only for queries the game runs constantly
and for removing a participant:

| Index | Query it serves |
| --- | --- |
| `ix_cards_team_id_stage_id` | Board of a team: cards per column; WIP counters |
| `ix_cards_scenario_card_id` | Join to the scenario card; protects the `RESTRICT` check |
| `ix_card_movements_card_id_day` | Card history, `card_flow` and `card_daily_state` |
| `ix_card_movements_team_id_day` | Log of a team per day, CSV/XLSX export |
| `ix_point_spends_card_id`, `ix_point_spends_team_id_day` | Points spent on a card; points of a team per day |
| `ix_game_sessions_facilitator_id` | "My sessions" list of a facilitator |
| `ix_participants_team_id` | Members of a team |
| `ix_teams_captain_id`, `ix_participants_captain_vote_id` | Removing a participant: the `SET NULL` of the captain and of the votes for them (0017) |
| `ix_game_event_teams_team_id_day` | The events that hit a team on its day: dice rules, refactoring (0017) |
| `uq_team_retrospectives_open` (partial, `ended_at IS NULL`) | One open retrospective per team, and the check "is the team in one now" on every roll, spend and move (0020) |
| `ix_refused_actions_team_id` | The refused actions of a session's teams, CSV export (0021) |
| `ix_refused_actions_participant_id`, `ix_refused_actions_card_id` | Removing a participant (`SET NULL`) or a card (cascade) (0021) |
| `ix_game_events_session_id_day` | The event of the current day |
| `ix_scenario_events_scenario_id_day` | Event cards of a scenario by day |
| `ix_ai_drafts_session_id_kind` | Pending drafts of a session |
| `ix_card_movements_actor_participant_id`, `ix_dice_rolls_rolled_by`, `ix_point_spends_actor_participant_id` | Removing a participant: the `SET NULL` of the three logs finds the rows by index instead of scanning each log (0005) |

Foreign keys left without an index of their own reference rows that are never deleted in normal
operation (stages of a used scenario version, facilitators: the API has no DELETE on accounts) or
are already covered by the leading column of a primary key, UNIQUE constraint or index above.

## Versioning and deployment

The structure is created and changed only by Alembic migrations kept in Git; nothing is created by
hand. Each migration has `upgrade()` and `downgrade()`, and the tests run both.

| Revision | Content |
| --- | --- |
| `0001` | Tables, keys, constraints, indexes |
| `0002` | Functions, triggers, views |
| `0003` | Roles and grants |
| `0004` | Reference data: Startup Flow scenario, its five stages and its event cards |
| `0005` | `mask_name`, `participants_masked`, masked names for `app_read`; indexes on the participant columns of the logs; full Argon2/bcrypt format check |
| `0006` | Text of the day-2 event "Marketing push" |
| `0007` | Lead Time default `difference`; `cycle_time_definition`; Cycle Time in `card_flow` and `team_results` (US-19) |
| `0008` | `scenario_events.effect_card_numbers`: Marketing push pulls ID-107, ID-108 and ID-106 if still in the backlog (US-11) |
| `0009` | `game_sessions.help_opened`: counter of help openings (US-32) |
| `0010` | `game_sessions.timer_ends_at`: advisory day timer (Q14; a timer of the whole game since 0018) |
| `0011` | `game_sessions.paused_at`: pause of a running game (US-06) |
| `0012` | `teams.refactored_on_day`: the technical-debt refactoring (US-14) |
| `0013` | Start board (`scenario_cards.start_stage_code`, `start_state`; Q20); session settings `emergency_penalty` (US-13), `dev_bonus_capped` (US-14), `ai_free_text` (US-23), `wip_switched_on_day` (US-15); `state_version` on `game_sessions` and `teams` with the sequence `state_version_seq` and its triggers (live updates within 2 s, US-04/US-21); known card values of the logging table; demo sessions removed from databases that got them with the old catalogue loader |
| `0014` | LegoScrum, simplified phase 2: the `legoscrum` scenario; `game_sessions.sprint_count`, `current_sprint`, `sprint_phase`, `board_url`; `teams.capacity`; tables `backlog_items` and `sprint_items` with version triggers (US-26, US-29 to US-31) |
| `0015` | Extension after the supervisor's feedback (not a BA story): enforceable effects of the facilitator's own events (`game_events.effect`, `effect_stage`, `effect_amount`, `effect_points` with their CHECK constraints), `cards.unblock_points` (points that remove a block), per-team whiteboard links (`teams.board_url` with the trigger `teams_board_url_version`) |
| `0016` | Template management (US-28): `GRANT INSERT` on `scenarios`, `scenario_stages`, `scenario_cards`, `scenario_card_work` and `scenario_events` to `app_write`. An edit of card titles, values or event texts is copied into the next `version`; new sessions take the latest version, existing sessions keep theirs |
| `0017` | Every team at its own pace (supervisor's feedback of 12 December): `game_sessions.total_days`; `teams.current_day`, `finished_at`, `captain_id`, `captain_by_facilitator`, `wip_from_day`; `participants.captain_vote_id`; session-owned card lists (`scenarios.owner_session_id`, partial unique key on code and version, `scenario_cards.added_during_game`, UPDATE/DELETE for `app_write` guarded by `guard_card_list()`); `game_event_teams` instead of the unique key on (session, scenario event); `card_daily_state` up to the team's day; version triggers. Running sessions get their day on every team and their events on every team (backfill) |
| `0018` | Game timer and published feedback (UI round of 13 December): `game_sessions.timer_minutes` (the length of the timer of the whole game, CHECK 1 to 240; set in the lobby it starts with the game); `ai_drafts.team_day` (the team's day when a draft was made, CHECK 0 to 30; earlier drafts keep NULL); version triggers `ai_drafts_feedback_team_version` (an approved team feedback) and `survey_responses_version` with `bump_survey_version()` (a stored survey answer) |
| `0019` | Live notifications (live stress test of 13 December: polling reached team mates after 6.8 s p50): `notify_live_change()` and the triggers `teams_live_notify`, `game_sessions_live_notify`, which announce every committed `state_version` change on the channel `agilesim_live` for the event streams of the API |
| `0020` | Team retrospectives (supervisor's feedback of 22 December, US-22, UC-01 step 8a): `team_retrospectives` with a partial unique index (one open per team), `game_sessions.retro_after_day` and `retro_minutes`, trigger `team_retrospectives_team_version`. Existing sessions keep `retro_after_day` NULL, so a running game does not stop unexpectedly |
| `0021` | Refused actions (UC-02 step 4a, K4): `refused_actions`, INSERT and SELECT only. Live notifications carry the new version and are sent once per commit; a captain vote bumps the team instead of the session, so it no longer reloads every page of the class |
| `0022` | Events planned for a day (feedback of 23 December): `game_events.planned`, `planned_day`, `for_all_teams`; `game_event_teams.skipped_reason`. The new day rule of the same date (a card finished today becomes ready when the day closes) needs no schema change |

```bash
cd backend
AGILESIM_MIGRATION_DATABASE_URL=postgresql://owner:***@localhost/agilesim uv run python -m agilesim.db.migrate        # to head
AGILESIM_MIGRATION_DATABASE_URL=... uv run alembic -c alembic.ini upgrade head --sql > ../docs/schema.sql             # DDL script
AGILESIM_MIGRATION_DATABASE_URL=... uv run alembic -c alembic.ini revision -m "describe the change"                   # new migration
```

With Docker Compose the backend container runs the migrations before the API starts.
A test compares the models with the migrated schema (`test_models_match_the_migrated_schema`:
the `alembic` autogenerate diff with `compare_type` must be empty). It covers tables, columns with
their types and nullability, indexes, unique constraints and foreign keys. It does not compare
CHECK constraints, server defaults, functions, triggers, views or grants, so the models and the
migrations can still differ there. Some of these objects have tests of their own
(`test_every_check_constraint_has_a_test`, `test_every_table_and_view_is_readable_by_app_read`),
but those check the migrated database, not the models.

## Test data

* Reference data (`0004`): the scenario, the stages Backlog, Analysis, Development, Testing, Done
  (WIP defaults 2/3/2) and the five event cards of days 2, 3, 4, 6, 7.
* Backlog (`db/demo/backlog.sql`): the 18 backlog cards with their work squares, the start board
  (ID-101 starts in Testing, ID-102 in Development; Q20) and the emergency card. It is loaded as
  data, not as a migration: after the migrations, `python -m agilesim.db.migrate` runs it once
  when the database has no scenario cards yet (`AGILESIM_LOAD_BACKLOG`, default `true`; the file
  is `AGILESIM_BACKLOG_FILE`, default `db/demo/backlog.sql` relative to the working directory).
  Running it again changes nothing. The all-in-one image (production on Render) contains the
  file, so it loads it on the first start (the `compose` workflow checks this with demo data off).
  Outside development (`AGILESIM_APP_ENV` other than `development`) a missing file while the
  catalogue has no cards stops the start with an error instead of serving a site on which no game
  can start. The backend image of Docker Compose does not contain
  `db/demo/`, so it prints "backlog skipped: … not found"; there the cards come from loading
  `backlog.sql` or `demo_data.sql` with `psql` (as the `e2e` and `compose` workflows do). Without
  Docker, run the migration from `backend/` with `AGILESIM_BACKLOG_FILE=../db/demo/backlog.sql`. The values of
  cards 101, 102, 104, 105, 106, 115, 116 and 118 come from the supervisor's logging table (BA
  1.1.2, A.2, Q13). The other values, all titles and all work squares are illustrative: the table
  does not record them (the physical cards do). Migration 0013 sets the known values and the start
  positions in a database that loaded the older catalogue. Tests create the cards they need.
* Demo data (`db/demo/demo_data.sql`): a finished session of eight days with two teams and a
  second session still in the lobby. It is loaded only when `AGILESIM_LOAD_DEMO_DATA=true`
  (Docker Compose and CI); production keeps it off (`render.yaml`). Migration 0013 deleted the
  demo sessions and the demo facilitator from databases that got them with the old loader. The
  file fills every table: the 19 scenario cards with their work squares (if they are not there
  yet), 9 participants, 48 dice rolls, 91 card movements, 64 point spends (12 of them help at half
  value), the five scenario events, an AI event that was dismissed, AI drafts in each status and
  the survey answers. It covers the edge cases the views must handle: cards never
  pulled, cards still in work, a facilitator's correction that takes a card back out of Done,
  the emergency card that enters the board without a source column, players without a team and
  a player who skipped the second survey. Load it as the schema owner after the migrations:
  `docker compose exec -T db psql -v ON_ERROR_STOP=1 -U agilesim -d agilesim < db/demo/demo_data.sql`.
  Running it again replaces the two demo sessions (join codes `DEMO01`, `DEMO02`) and touches
  nothing else. The file is generated by `backend/scripts/generate_demo_data.py`, which plays
  the scenario rules with a fixed random seed; CI checks that the file matches the generator
  and that it loads into the Compose stack; the same check runs for `backlog.sql`. The demo
  facilitator's password hash is not the hash of any password, so the account cannot sign in.
  Known limit: the logs have no row for the points that remove a block or pay for refactoring
  (they cross out no squares), so on those days the points spent are fewer than the roll.
* Tests build their own rows (`backend/tests/db/factories.py`) inside a transaction that is rolled
  back. They cover the reference set of the analysis (cards 104, 105, 115, 102: Lead Time 4, 2, 7, 1
  under the default convention "difference", 5, 3, 8, 2 under "inclusive"; money 330), unfinished cards, cards never pulled, two teams ranked by money, deleting a session
  with players and logs, and an invalid row for every CHECK constraint
  (`test_every_check_constraint_has_a_test` fails when a new one has no test) and for the UNIQUE
  rules of the game.

## Data dictionary

`PK` primary key, `FK` foreign key, `UK` unique, `NN` not null. Constraint names are
`ck_<table>_<name>`, `uq_<table>_<name>`, `fk_<table>_<column>_<table>`, `ix_<table>_<columns>`.

### `scenarios`
A playable scenario in one version, or the private card list of one Startup Flow session (0017).

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK, generated |
| `code` | varchar(40) | NN, stable key such as `startup-flow`; unique with `version` among the shared template versions (partial unique index `uq_scenarios_code_version` WHERE `owner_session_id IS NULL`, 0017) |
| `version` | smallint | NN, default 1, `>= 1`; a used version is never edited. A private copy keeps the code and version it was copied from |
| `kind` | varchar(6) | NN, `kanban` or `scrum` |
| `name` | varchar(120) | NN |
| `created_at` | timestamptz | NN, default now |
| `owner_session_id` | uuid | FK `game_sessions`, cascade (deleted with its session); unique (`uq_scenarios_owner_session_id`). Set on the private copy every new Startup Flow session gets of the latest template version: the facilitator edits its cards in the lobby without touching the template. NULL: a shared template version (0017) |

### `scenario_stages`
A board column of a scenario.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `scenario_id` | uuid | FK `scenarios`, cascade; UK with `code`, with `position`, with `id` |
| `code` | varchar(32) | NN, `backlog`, `analysis`, `development`, `testing`, `done` |
| `name` | varchar(60) | NN, display name |
| `kind` | varchar(7) | NN, `backlog`, `work` or `done` |
| `position` | smallint | NN, `>= 0`, left to right |
| `default_wip_limit` | smallint | `>= 1`; only for `work` stages (null otherwise) |

### `scenario_cards`
A ticket of the scenario backlog.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `scenario_id` | uuid | FK `scenarios`, cascade; UK with `number` and with `id` |
| `number` | smallint | NN, card id shown to players (for example 104), `>= 0` |
| `title` | varchar(200) | NN |
| `value` | numeric(10,2) | NN, business value in dollars, `>= 0` |
| `is_emergency` | boolean | NN, default false; the emergency card of day 7 (outside the WIP limits) |
| `start_stage_code` | varchar(32) | The column the card starts the game in (Q20, the supervisor's start board: ID-101 `testing`, ID-102 `development`); NULL: the card waits in the backlog. Set together with `start_state` (0013) |
| `start_state` | varchar(11) | `in_progress` or `ready`; NULL exactly when `start_stage_code` is NULL (0013) |
| `added_during_game` | boolean | NN, default false: the facilitator wrote the card while the game ran; it is on the boards of the teams she chose only (0017) |

### `scenario_card_work`
Work squares a scenario card needs on a stage.

| Column | Type | Notes |
| --- | --- | --- |
| `scenario_card_id` | uuid | PK part; composite FK to `scenario_cards (id, scenario_id)` |
| `stage_id` | uuid | PK part; composite FK to `scenario_stages (id, scenario_id)` |
| `scenario_id` | uuid | NN, makes both composite keys check the same scenario |
| `squares` | smallint | NN, `>= 1` |

### `scenario_events`
An event card of a scenario: the library the facilitator triggers events from, on any day and for the teams she chooses (0017).

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `scenario_id` | uuid | FK `scenarios`, cascade; UK with `code` and with `id` |
| `code` | varchar(40) | NN, for example `marketing_push` |
| `day` | smallint | NN, `>= 1`: the day the scenario suggests (shown in the template editor); since 0017 no event is scheduled by it |
| `title` | varchar(120) | NN |
| `description` | text | NN, text shown to the facilitator |
| `effect` | varchar(14) | NN, `none`, `pull_cards`, `block_top_card`, `dev_roll_bonus`, `emergency_card` (`skip_roll` and `roll_modifier` exist only for the facilitator's own events, see `game_events.effect`) |
| `effect_amount` | smallint | `>= 0`, size of the effect (cards to pull, points to unblock, bonus). The rule engine reads `block_top_card` as one card in Development, unblocked by 3 Development points (`agilesim/rules/events.py`, `template_params`) |
| `effect_card_numbers` | smallint[] | Cards a `pull_cards` event pulls, in order, if still in the backlog; NULL: the `effect_amount` most valuable ones (0008; Marketing push: 107, 108, 106) |

### `facilitators`
Accounts of facilitators (Product Owners).

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `email` | varchar(254) | NN, UK, lower case, contains `@`; personal data (masked for `app_read`) |
| `display_name` | varchar(80) | NN; personal data (masked for `app_read`) |
| `password_hash` | varchar(255) | NN, a complete Argon2 (PHC) or bcrypt hash; hidden from `app_read` |
| `is_active` | boolean | NN, default true |
| `created_at` | timestamptz | NN, default now |
| `updated_at` | timestamptz | NN, set by trigger |

### `game_sessions`
One game run by a facilitator for several teams.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `facilitator_id` | uuid | FK `facilitators`, restrict, indexed |
| `scenario_id` | uuid | FK `scenarios`, restrict |
| `name` | varchar(120) | NN |
| `join_code` | varchar(6) | NN, UK, `^[A-Z0-9]{6}$` |
| `status` | varchar(8) | NN, default `lobby`; `lobby`, `running`, `paused`, `finished`. The value `paused` is allowed by the CHECK but never set: a pause is `paused_at`, and the status stays `running` |
| `current_day` | smallint | NN, default 0, `>= 0`: the highest day any team of the session has reached (every team has its own day since 0017, `teams.current_day`) |
| `wip_limits_enabled` | boolean | NN, default false; the facilitator switches the limits on and off on any day (0017) |
| `lead_time_convention` | varchar(10) | NN, default `difference` (Done day minus pull day, since 0007; before: `inclusive`); or `inclusive` (+1) |
| `cycle_time_definition` | varchar(7) | NN, default `active` (without waiting days in "ready"); or `elapsed` (equal to Lead Time) (0007) |
| `help_opened` | integer | NN, default 0, CHECK `>= 0`: help openings of the step bar, a pilot measure (US-32, 0009) |
| `timer_ends_at` | timestamptz | When the advisory game timer runs out (Q14); NULL: no timer runs, also in the lobby (a timer set there gets its end when the game starts, from `timer_minutes`). The end of the game stops it; a team's new day never touches it; a resumed pause moves it on by the pause length (0010, 0017, 0018). A LegoScrum session keeps its phase timer here |
| `timer_minutes` | smallint | CHECK 1 to 240: the length of the game timer the facilitator set, in the lobby or during the game (Startup Flow); NULL: none set, or stopped with 0 minutes. Kept after the end of the game for the record (0018) |
| `retro_after_day` | smallint | CHECK 1 to 30: a team's retrospective starts by itself when the team closes this day; NULL: only by hand (sessions before 0020, LegoScrum). The API gives a new Startup Flow session 4, as in the scenario. The last day of the game starts none (0020) |
| `retro_minutes` | smallint | NN, default 15, CHECK 1 to 120: the length of a retrospective when the facilitator gives none (0020) |
| `paused_at` | timestamptz | When the facilitator paused the game; NULL while it runs. Moves, rolls, spends and closing days are refused while it is set, and the game timer stands still (US-06, 0011) |
| `emergency_penalty` | numeric(10,2) | NN, default 0, CHECK `>= 0`: money taken off a team whose emergency card is still open after the last day ("unresolved emergency", US-13, Q7; 0013) |
| `dev_bonus_capped` | boolean | NN, default false: after refactoring a Development roll gives at most 6 (US-14 "a cap at 6 is a setting"; 0013) |
| `ai_free_text` | boolean | NN, default false: the facilitator's own typed text (chat, event wish) is sent to the AI only when she switches this on (US-23; 0013) |
| `wip_switched_on_day` | smallint | CHECK `>= 1`: the session's day when the WIP limits were first switched on (US-15), for the record; NULL until then, and again after a change of mind on the same day. Round 2 of each team starts on `teams.wip_from_day` (0013, 0017) |
| `state_version` | bigint | NN, default 0: a number from `state_version_seq`, set by a trigger on every update of the session and on new events and participants; clients check it with the teams' versions and reload on change (0013); every committed change is announced on `agilesim_live` (0019) |
| `sprint_count` | smallint | CHECK 1 to 5: number of sprints of a LegoScrum session (the scenario plays 2 or 3); NULL for Startup Flow, which is how the two kinds are told apart (0014) |
| `current_sprint` | smallint | CHECK `>= 1`: the sprint being played (LegoScrum); NULL before the start and for Startup Flow (0014) |
| `sprint_phase` | varchar(13) | `planning`, `sprinting`, `review` or `retrospective` (LegoScrum, US-31); NULL outside a sprint (0014) |
| `board_url` | varchar(500) | Link to the team whiteboards where the LegoScrum teams build (Q9); optional (0014) |
| `total_days` | smallint | NN, default 8, CHECK 1 to 30: the number of days of a Startup Flow game, chosen at creation and changeable in the lobby (0017) |
| `started_at`, `finished_at` | timestamptz | `finished_at` needs `started_at`; the session finishes when every team has finished its last day, or when the facilitator finishes it |
| `created_at`, `updated_at` | timestamptz | NN; `updated_at` set by trigger |

### `session_stage_limits`
WIP limit of one stage in one session (overrides the scenario default).

| Column | Type | Notes |
| --- | --- | --- |
| `session_id` | uuid | PK part; FK `game_sessions`, cascade |
| `stage_id` | uuid | PK part; FK `scenario_stages`, restrict |
| `wip_limit` | smallint | NN, `>= 1` |

### `teams`
| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `session_id` | uuid | FK `game_sessions`, cascade; UK with `name` and with `id` |
| `name` | varchar(60) | NN |
| `created_at` | timestamptz | NN, default now |
| `refactored_on_day` | smallint | CHECK `>= 1`: the day the team spent its whole Development roll on refactoring (technical debt, US-14); later Development rolls give one point more. NULL: no refactoring (0012) |
| `state_version` | bigint | NN, default 0: a number from `state_version_seq`, set by triggers when a card of the team moves, a die is rolled, points are spent, a card is blocked or the team refactors (0013); every committed change is announced on `agilesim_live` (0019) |
| `capacity` | smallint | CHECK `>= 1`: how many items a LegoScrum team commits to in a sprint (US-29); NULL for Startup Flow (0014) |
| `board_url` | varchar(500) | The LegoScrum team's own whiteboard (`https://` only, checked by the API); NULL: the session's `board_url` is used. A change gives the team a new `state_version` (trigger `teams_board_url_version`; 0015) |
| `current_day` | smallint | NN, default 0, CHECK `>= 0`: the team's own day (Startup Flow, 0017). Its rolls, spends and moves are logged on it; its captain (or the facilitator) closes it |
| `finished_at` | timestamptz | When the team closed its last day (`total_days`) or the facilitator finished the game; NULL while the team plays (0017) |
| `captain_id` | uuid | FK `participants`, set null; indexed: the team member who closes the team's day. Kept in step with the vote (most votes; a tie goes to the member who joined first) unless `captain_by_facilitator`; the API always works the captain out from the current members (0017) |
| `captain_by_facilitator` | boolean | NN, default false: the facilitator set `captain_id` herself; false hands the choice back to the vote (0017) |
| `wip_from_day` | smallint | CHECK `>= 1`: the team's day when the WIP limits were first switched on; Round 2 of the team starts there (US-22). NULL: one round (0017) |

### `team_retrospectives`
A retrospective of one team (US-22, 0020). While `ended_at` is NULL the team cannot roll, spend, move or close its day; the other teams play on. Its numbers (cards done and stuck, money, points) are computed from the logs for `first_day` to `after_day` and never stored.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `team_id` | uuid | FK `teams`, cascade; UK with `number`; partial UK while `ended_at` is NULL |
| `number` | smallint | NN, `>= 1`: 1 for the team's first retrospective |
| `first_day` | smallint | NN, `>= 1`: the first day it looks back on (the day after the previous one) |
| `after_day` | smallint | NN, `>= first_day`: the last day it looks back on |
| `minutes` | smallint | NN, 1 to 120: its length; the timer is advisory |
| `automatic` | boolean | NN: it started by itself after `game_sessions.retro_after_day`; false: the facilitator started it |
| `started_at` | timestamptz | NN, default now |
| `ended_at` | timestamptz | CHECK `>= started_at`: when the facilitator ended it, or the end of the game; NULL: it runs |

### `backlog_items`
An item of a LegoScrum product backlog, written by the facilitator as Product Owner (0014).

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `session_id` | uuid | FK `game_sessions`, cascade; indexed |
| `title` | varchar(200) | NN |
| `story_points` | smallint | NN, CHECK 1 to 12 (the scenario's estimation scale) |
| `priority` | integer | NN; lower is more important (the order of the product backlog) |
| `created_at` | timestamptz | NN, default now |

### `sprint_items`
A backlog item a team planned for a sprint, with the review result (US-29, US-30; 0014).

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `team_id` | uuid | FK `teams`, cascade; indexed |
| `item_id` | uuid | FK `backlog_items`, cascade; UK with `sprint` (once per sprint; a rejected item can be planned again in a later sprint) |
| `sprint` | smallint | NN, CHECK `>= 1` |
| `status` | varchar(8) | NN, default `planned`; `accepted` or `rejected` after the review. The velocity of a sprint is the story points of its accepted items |
| `note` | text | The Product Owner's review note, shown for the retrospective |
| `reviewed_at` | timestamptz | Set exactly when the status is not `planned` (CHECK) |
| `created_at` | timestamptz | NN, default now |

### `participants`
A player without an account.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `session_id` | uuid | FK `game_sessions`, cascade; UK with `display_name` |
| `team_id` | uuid | Optional; composite FK to `teams (id, session_id)` (no action: a team with members cannot be deleted on its own), so the team is in the same session; indexed |
| `display_name` | varchar(60) | NN, not blank; the only personal data (masked for `app_read`) |
| `role` | varchar(12) | NN, default `player`; or `scrum_master` |
| `token_hash` | varchar(64) | NN, UK, SHA-256 hex of the join token; hidden from `app_read` |
| `consent_given_at` | timestamptz | NN, moment of consent to take part |
| `joined_at` | timestamptz | NN, default now (the API stores the database clock at the insert, so the join order decides a tied captain vote) |
| `captain_vote_id` | uuid | FK `participants`, set null; indexed: the member of the same team this player votes for as captain (changeable; dropped when the player changes teams) (0017) |

### `cards`
A team's copy of a scenario card and its current position.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK; UK with `team_id` (target of the log's composite keys) |
| `team_id` | uuid | FK `teams`, cascade; UK with `scenario_card_id` |
| `scenario_card_id` | uuid | FK `scenario_cards`, restrict |
| `stage_id` | uuid | FK `scenario_stages`, restrict; current column |
| `stage_state` | varchar(11) | `in_progress` or `ready`; null in Backlog and Done (set by the application, not checked) |
| `is_blocked` | boolean | NN, default false |
| `updated_at` | timestamptz | NN, set by trigger; for a blocked card the moment the block started (points spent since then count towards unblocking) |
| `unblock_points` | smallint | CHECK 1 to 6: points of the card's own stage that remove its block, set by the blocking event; NULL: 3, the scenario's rule (0015) |

### `card_work`
| Column | Type | Notes |
| --- | --- | --- |
| `card_id` | uuid | PK part; FK `cards`, cascade |
| `stage_id` | uuid | PK part; FK `scenario_stages`, restrict |
| `squares_left` | smallint | NN, `>= 0` |

### `game_events`
An event in one session: from the scenario's library, written by the facilitator (by hand or from an AI proposal). Since 0017 an event applies at once to the teams it hits, on each team's own day (`game_event_teams`).

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `session_id` | uuid | FK `game_sessions`, cascade |
| `scenario_event_id` | uuid | FK `scenario_events`, restrict; required when `source = template`. A library event can be triggered more than once (the unique key with `session_id` went in 0017) |
| `day` | smallint | NN, `>= 1`: the earliest day of the teams the event hit (the day of each team is in `game_event_teams`); UK `(id, session_id)` for that table's composite key |
| `title` | varchar(120) | NN |
| `description` | text | NN |
| `source` | varchar(8) | NN, `template`, `ai`, `manual` |
| `status` | varchar(9) | NN, default `proposed`; `confirmed`, `applied`, `dismissed`; confirmed or applied needs `confirmed_at`, applied needs `applied_at` |
| `confirmed_by` | uuid | FK `facilitators`, set null |
| `confirmed_at`, `applied_at` | timestamptz | See `status` |
| `created_at` | timestamptz | NN, default now |
| `effect` | varchar(14) | The enforced effect of an event the facilitator added herself: `none`, `block_top_card`, `skip_roll`, `roll_modifier` or `pull_cards` (CHECK); NULL for scenario events, which take the effect from `scenario_events` (CHECK `source <> 'template' OR effect IS NULL`), and for own events added before 0015 |
| `effect_stage` | varchar(32) | CHECK `analysis`, `development` or `testing`: the stage of a block, a skipped roll or a roll modifier; required for `skip_roll` and `roll_modifier` (CHECK) (0015) |
| `effect_amount` | smallint | CHECK 1 to 5: number of cards to block (the API allows 1 to 3) or to pull (0015) |
| `effect_points` | smallint | CHECK -6 to 6: points that unblock each blocked card (the API allows 1 to 6) or the change of every roll of the stage on the event's day (the API allows -3 to +3, not 0) (0015) |
| `planned` | boolean | NN, default false: the facilitator created the event for later; it hits each of its teams when the team begins `planned_day` (0022). A dropped plan is set back to false |
| `planned_day` | smallint | CHECK 1 to 30, only with `planned` (CHECK); NULL: the day is not decided yet (0022) |
| `for_all_teams` | boolean | NN, default false: a planned event for every team, also one added to the lobby afterwards; otherwise it hits the teams named in `game_event_teams` (0022) |

### `game_event_teams`
A team an event hits, and the team's day when it hit (0017). Rows are only added; only `day` or `skipped_reason` changes, once, when an event that waited is applied or cannot happen.

| Column | Type | Notes |
| --- | --- | --- |
| `event_id` | uuid | PK part; composite FK to `game_events (id, session_id)`, cascade |
| `team_id` | uuid | PK part; composite FK to `teams (id, session_id)`, cascade |
| `session_id` | uuid | NN, makes both composite keys check the same session |
| `day` | smallint | CHECK `>= 1`: the team's day when the event hit it; the dice rules of an own event (`skip_roll`, `roll_modifier`) and the refactoring of the technical-debt event hold on that day of that team. NULL: the event still waits, or was skipped. Indexed with `team_id` |
| `skipped_reason` | varchar(200) | Why a planned event could not happen to the team on its day, for example a second emergency card; never together with `day` (CHECK) (0022) |

### `refused_actions`
One row for every roll, spend, move, refactoring or closed day of a player that the rules refused (UC-02 step 4a, 0021), for the debrief ("which rule stopped us most?") and as evidence for K4. Nothing else changes when an action is refused, and `card_movements` stays a log of real moves. The application may only INSERT and SELECT. Export: `GET /sessions/{id}/refused.csv`.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | bigint | PK, identity |
| `team_id` | uuid | NN, FK `teams`, cascade; indexed |
| `participant_id` | uuid | FK `participants`, set null; indexed. NULL after the player was deleted. Refusals of the facilitator are not logged |
| `card_id` | uuid | FK `cards`, cascade; indexed. NULL for a roll and for closing a day |
| `day` | smallint | NN, `>= 0`; the team's day |
| `action` | varchar(9) | NN, CHECK `roll`, `spend`, `move`, `refactor`, `close_day` |
| `target` | varchar(32) | What the action aimed at, e.g. the stage of the die or the column of the move |
| `code` | varchar(32) | NN, the error code of the API (`rule_violation`, `conflict`) |
| `reason` | varchar(500) | NN, the message the player read |
| `occurred_at` | timestamptz | NN, default now |

### `survey_responses`
The confidence survey before and after the game (US-25; written by `POST /participants/me/survey`).

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `participant_id` | uuid | FK `participants`, cascade; UK with `phase` |
| `phase` | varchar(4) | NN, `pre` or `post` |
| `confidence` | smallint | NN, 1 to 5 |
| `submitted_at` | timestamptz | NN, default now |

### `ai_drafts`
Text drafted by the AI assistant; shown to players only after approval.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid | PK |
| `session_id` | uuid | FK `game_sessions`, cascade |
| `team_id` | uuid | FK `teams`, set null |
| `kind` | varchar(14) | NN, `event` or `retro_feedback` |
| `prompt` | text | NN, the prompt sent (kept for quality evaluation) |
| `content` | text | NN, the generated text |
| `model` | varchar(64) | NN, model identifier |
| `status` | varchar(8) | NN, default `draft`; `approved`, `rejected` need `reviewed_by` and `reviewed_at` |
| `reviewed_by` | uuid | FK `facilitators`, set null |
| `reviewed_at` | timestamptz | See `status`; the approval time numbers a team's published feedback (1 = the first approved) |
| `created_at` | timestamptz | NN, default now |
| `team_day` | smallint | CHECK 0 to 30: the team's day when the retrospective draft was made, shown on the published feedback ("Feedback 2 · day 8"); NULL for drafts without a team (event proposals) and drafts made before 0018 |

### `card_movements` (append-only)
| Column | Type | Notes |
| --- | --- | --- |
| `id` | bigint | PK, identity (log order) |
| `team_id` | uuid | FK `teams`, cascade; UK with `request_id` |
| `card_id` | uuid | Composite FK to `cards (id, team_id)`, cascade |
| `day` | smallint | NN, `>= 1` |
| `from_stage_id` | uuid | FK `scenario_stages`, restrict; null when a card enters the board directly |
| `from_state` | varchar(11) | `in_progress` or `ready` |
| `to_stage_id` | uuid | NN, FK `scenario_stages`, restrict |
| `to_state` | varchar(11) | `in_progress` or `ready` |
| `actor_participant_id` | uuid | FK `participants`, set null; indexed |
| `actor_facilitator_id` | uuid | FK `facilitators`, set null; at most one actor |
| `request_id` | uuid | NN, idempotency key of the API request |
| `is_manual` | boolean | NN, default false; a manual row needs a comment and a facilitator |
| `comment` | text | Reason of a manual correction |
| `occurred_at` | timestamptz | NN, default now |

### `dice_rolls` (append-only)
| Column | Type | Notes |
| --- | --- | --- |
| `id` | bigint | PK, identity |
| `team_id` | uuid | FK `teams`, cascade; UK with `stage_id` and `day` (one roll per stage and day) and with `request_id` |
| `stage_id` | uuid | NN, FK `scenario_stages`, restrict |
| `day` | smallint | NN, `>= 1` |
| `value` | smallint | NN, 1 to 6 |
| `rolled_by` | uuid | FK `participants`, set null; indexed |
| `request_id` | uuid | NN |
| `occurred_at` | timestamptz | NN, default now |

### `point_spends` (append-only)
| Column | Type | Notes |
| --- | --- | --- |
| `id` | bigint | PK, identity |
| `team_id` | uuid | FK `teams`, cascade; UK with `request_id` |
| `card_id` | uuid | Composite FK to `cards (id, team_id)`, cascade |
| `day` | smallint | NN, `>= 1` |
| `source_stage_id` | uuid | NN, FK `scenario_stages`, restrict; stage of the die |
| `target_stage_id` | uuid | NN, FK `scenario_stages`, restrict; stage of the card |
| `points_spent` | smallint | NN, `>= 1` |
| `squares_crossed` | smallint | NN; equals the points for the same stage, half rounded down for help |
| `actor_participant_id` | uuid | FK `participants`, set null; indexed |
| `request_id` | uuid | NN |
| `occurred_at` | timestamptz | NN, default now |
