"""Kanban feedback of the supervisor (12 December): every team plays at its own pace.

* ``game_sessions.total_days``: the number of days, chosen at creation (1 to 30, default 8).
  ``current_day`` stays and holds the highest day any team has reached.
* ``teams``: ``current_day`` (the team's own day), ``finished_at`` (the team closed its last
  day), ``captain_id`` (who closes the team's day), ``captain_by_facilitator`` (the facilitator
  set the captain instead of the vote), ``wip_from_day`` (the team's day when the WIP limits were
  first switched on: Round 2 of the team starts there).
* ``participants.captain_vote_id``: the team member a player votes for as captain.
* Session-owned card lists: every new Startup Flow session gets a private copy of the latest
  template (``scenarios.owner_session_id``; deleted with the session). The unique key on
  (code, version) holds only for the shared template versions. ``scenario_cards.added_during_game``
  marks a card the facilitator wrote while the game ran.
* ``app_write`` may change and delete card list rows, but a trigger allows it only on the private
  copy of a session that is still in the lobby: shared template versions stay unchangeable.
* Events are a library the facilitator triggers on any day for chosen teams:
  ``game_event_teams`` records which team an event hit and on which day of that team. The unique
  key on (session, scenario event) goes, so a library event can be triggered again.
* ``card_daily_state`` counts the days of a card up to its team's day.
* Version triggers: a change of a team's day, captain or round, a new card on a board, an event
  hitting a team and a change of a session's card list give a new number (as in 0013).

Revision ID: 0017
Revises: 0016
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADD_COLUMNS = (
    "ALTER TABLE game_sessions ADD COLUMN total_days SMALLINT DEFAULT 8 NOT NULL",
    "ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_total_days_range "
    "CHECK (total_days BETWEEN 1 AND 30)",
    "ALTER TABLE teams ADD COLUMN current_day SMALLINT DEFAULT 0 NOT NULL",
    "ALTER TABLE teams ADD CONSTRAINT ck_teams_current_day_non_negative CHECK (current_day >= 0)",
    "ALTER TABLE teams ADD COLUMN finished_at TIMESTAMP WITH TIME ZONE",
    "ALTER TABLE teams ADD COLUMN captain_id UUID",
    "ALTER TABLE teams ADD CONSTRAINT fk_teams_captain_id_participants FOREIGN KEY(captain_id) "
    "REFERENCES participants (id) ON DELETE SET NULL",
    "ALTER TABLE teams ADD COLUMN captain_by_facilitator BOOLEAN DEFAULT false NOT NULL",
    "ALTER TABLE teams ADD COLUMN wip_from_day SMALLINT",
    "ALTER TABLE teams ADD CONSTRAINT ck_teams_wip_from_day_positive CHECK (wip_from_day >= 1)",
    "CREATE INDEX ix_teams_captain_id ON teams (captain_id)",
    "ALTER TABLE participants ADD COLUMN captain_vote_id UUID",
    "ALTER TABLE participants ADD CONSTRAINT fk_participants_captain_vote_id_participants "
    "FOREIGN KEY(captain_vote_id) REFERENCES participants (id) ON DELETE SET NULL",
    "CREATE INDEX ix_participants_captain_vote_id ON participants (captain_vote_id)",
    "ALTER TABLE scenarios ADD COLUMN owner_session_id UUID",
    "ALTER TABLE scenarios ADD CONSTRAINT fk_scenarios_owner_session_id_game_sessions "
    "FOREIGN KEY(owner_session_id) REFERENCES game_sessions (id) ON DELETE CASCADE",
    "ALTER TABLE scenarios DROP CONSTRAINT uq_scenarios_code_version",
    "CREATE UNIQUE INDEX uq_scenarios_code_version ON scenarios (code, version) "
    "WHERE owner_session_id IS NULL",
    "CREATE UNIQUE INDEX uq_scenarios_owner_session_id ON scenarios (owner_session_id)",
    "ALTER TABLE scenario_cards ADD COLUMN added_during_game BOOLEAN DEFAULT false NOT NULL",
    "ALTER TABLE game_events DROP CONSTRAINT uq_game_events_session_scenario_event",
    "ALTER TABLE game_events ADD CONSTRAINT uq_game_events_id_session UNIQUE (id, session_id)",
)

EVENT_TEAMS = """
CREATE TABLE game_event_teams (
    event_id UUID NOT NULL,
    team_id UUID NOT NULL,
    session_id UUID NOT NULL,
    day SMALLINT,
    CONSTRAINT pk_game_event_teams PRIMARY KEY (event_id, team_id),
    CONSTRAINT fk_game_event_teams_event FOREIGN KEY(event_id, session_id)
        REFERENCES game_events (id, session_id) ON DELETE CASCADE,
    CONSTRAINT fk_game_event_teams_team FOREIGN KEY(team_id, session_id)
        REFERENCES teams (id, session_id) ON DELETE CASCADE,
    CONSTRAINT ck_game_event_teams_day_positive CHECK (day >= 1)
)
"""

EVENT_TEAMS_INDEX = (
    "CREATE INDEX ix_game_event_teams_team_id_day ON game_event_teams (team_id, day)"
)

# Sessions that run or ran before 0017 keep their day on every team, and their events keep
# hitting every team of the session on the event's day.
BACKFILL = (
    "UPDATE teams t SET current_day = g.current_day, wip_from_day = g.wip_switched_on_day, "
    "finished_at = CASE WHEN g.status = 'finished' THEN g.finished_at END "
    "FROM game_sessions g WHERE g.id = t.session_id",
    "INSERT INTO game_event_teams (event_id, team_id, session_id, day) "
    "SELECT e.id, t.id, e.session_id, CASE WHEN e.status = 'applied' THEN e.day END "
    "FROM game_events e JOIN teams t ON t.session_id = e.session_id",
)

CARD_DAILY_STATE = """
CREATE OR REPLACE VIEW card_daily_state AS
SELECT f.card_id,
       f.team_id,
       d.day,
       st.code AS stage_code,
       latest.to_state AS stage_state
  FROM card_flow f
 CROSS JOIN LATERAL generate_series(
           CAST(f.pulled_day AS integer),
           CAST(COALESCE(f.done_day,
                         (SELECT t.current_day FROM teams t WHERE t.id = f.team_id)) AS integer)
       ) AS d(day)
 CROSS JOIN LATERAL (
       SELECT m.to_stage_id, m.to_state
         FROM card_movements m
        WHERE m.card_id = f.card_id AND m.day <= d.day
        ORDER BY m.id DESC
        LIMIT 1
       ) AS latest
  JOIN scenario_stages st ON st.id = latest.to_stage_id
"""

OLD_CARD_DAILY_STATE = """
CREATE OR REPLACE VIEW card_daily_state AS
SELECT f.card_id,
       f.team_id,
       d.day,
       st.code AS stage_code,
       latest.to_state AS stage_state
  FROM card_flow f
 CROSS JOIN LATERAL generate_series(
           CAST(f.pulled_day AS integer),
           CAST(COALESCE(f.done_day,
                         (SELECT gs.current_day FROM game_sessions gs
                           WHERE gs.id = f.session_id)) AS integer)
       ) AS d(day)
 CROSS JOIN LATERAL (
       SELECT m.to_stage_id, m.to_state
         FROM card_movements m
        WHERE m.card_id = f.card_id AND m.day <= d.day
        ORDER BY m.id DESC
        LIMIT 1
       ) AS latest
  JOIN scenario_stages st ON st.id = latest.to_stage_id
"""

# The application may change a card list only while its session waits in the lobby: once the
# cards are dealt, the boards and the money of the teams depend on them. The schema owner and
# app_admin are not limited (migrations and data repairs), and a cascade from a deleted card or
# session (a nested trigger) passes.
GUARD_CARD_LIST = """
CREATE FUNCTION guard_card_list() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    row_scenario UUID;
BEGIN
    IF TG_OP = 'DELETE' THEN
        row_scenario := OLD.scenario_id;
    ELSE
        row_scenario := OLD.scenario_id;
        IF NEW.scenario_id IS DISTINCT FROM OLD.scenario_id THEN
            RAISE EXCEPTION 'a row of % cannot move to another scenario', TG_TABLE_NAME
                USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    IF pg_trigger_depth() > 1
       OR pg_has_role(current_user, 'app_admin', 'MEMBER')
       OR EXISTS (SELECT FROM pg_class c
                   WHERE c.oid = TG_RELID AND pg_has_role(current_user, c.relowner, 'MEMBER'))
       OR EXISTS (SELECT FROM scenarios s JOIN game_sessions g ON g.id = s.owner_session_id
                   WHERE s.id = row_scenario AND g.status = 'lobby') THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION '% on % is allowed only on the card list of a session in the lobby',
        TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END
$$
"""

BUMP_CARD_LIST_VERSION = """
CREATE FUNCTION bump_card_list_version() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    row_scenario UUID;
BEGIN
    IF TG_OP = 'DELETE' THEN
        row_scenario := OLD.scenario_id;
    ELSE
        row_scenario := NEW.scenario_id;
    END IF;
    UPDATE game_sessions SET state_version = nextval('state_version_seq')
     WHERE id = (SELECT owner_session_id FROM scenarios WHERE id = row_scenario);
    RETURN NULL;
END
$$
"""

TRIGGERS = (
    "CREATE TRIGGER teams_play_version BEFORE UPDATE OF current_day, finished_at, captain_id, "
    "captain_by_facilitator, wip_from_day ON teams "
    "FOR EACH ROW EXECUTE FUNCTION set_state_version()",
    "CREATE TRIGGER cards_new_team_version AFTER INSERT ON cards "
    "FOR EACH ROW EXECUTE FUNCTION bump_team_version()",
    "CREATE TRIGGER game_event_teams_team_version AFTER INSERT OR UPDATE ON game_event_teams "
    "FOR EACH ROW EXECUTE FUNCTION bump_team_version()",
    "CREATE TRIGGER scenario_cards_guard BEFORE UPDATE OR DELETE ON scenario_cards "
    "FOR EACH ROW EXECUTE FUNCTION guard_card_list()",
    "CREATE TRIGGER scenario_card_work_guard BEFORE UPDATE OR DELETE ON scenario_card_work "
    "FOR EACH ROW EXECUTE FUNCTION guard_card_list()",
    "CREATE TRIGGER scenario_cards_session_version AFTER INSERT OR UPDATE OR DELETE "
    "ON scenario_cards FOR EACH ROW EXECUTE FUNCTION bump_card_list_version()",
    "CREATE TRIGGER scenario_card_work_session_version AFTER INSERT OR UPDATE OR DELETE "
    "ON scenario_card_work FOR EACH ROW EXECUTE FUNCTION bump_card_list_version()",
)

GRANTS = (
    "GRANT UPDATE, DELETE ON scenario_cards, scenario_card_work TO app_write",
    "GRANT SELECT ON game_event_teams TO app_read",
    "GRANT INSERT ON game_event_teams TO app_write",
    # A proposed event gets the team's day only when the facilitator applies it.
    "GRANT UPDATE (day) ON game_event_teams TO app_write",
    "GRANT ALL PRIVILEGES ON game_event_teams TO app_admin",
)

DOWNGRADE = (
    "REVOKE UPDATE, DELETE ON scenario_cards, scenario_card_work FROM app_write",
    "DROP TRIGGER scenario_card_work_session_version ON scenario_card_work",
    "DROP TRIGGER scenario_cards_session_version ON scenario_cards",
    "DROP TRIGGER scenario_card_work_guard ON scenario_card_work",
    "DROP TRIGGER scenario_cards_guard ON scenario_cards",
    "DROP TRIGGER cards_new_team_version ON cards",
    "DROP TRIGGER teams_play_version ON teams",
    "DROP FUNCTION bump_card_list_version()",
    "DROP FUNCTION guard_card_list()",
    OLD_CARD_DAILY_STATE,
    "DROP TABLE game_event_teams",
    # A library event triggered more than once stays in the log as an own event without effect,
    # so the old unique key can come back.
    "UPDATE game_events e SET source = 'manual', scenario_event_id = NULL "
    "WHERE e.scenario_event_id IS NOT NULL AND EXISTS (SELECT FROM game_events o "
    "WHERE o.session_id = e.session_id AND o.scenario_event_id = e.scenario_event_id "
    "AND (o.created_at, o.id) < (e.created_at, e.id))",
    "ALTER TABLE game_events DROP CONSTRAINT uq_game_events_id_session",
    "ALTER TABLE game_events ADD CONSTRAINT uq_game_events_session_scenario_event "
    "UNIQUE (session_id, scenario_event_id)",
    "ALTER TABLE scenario_cards DROP COLUMN added_during_game",
    # Private copies keep their sessions' cards, renamed so that the old key holds again.
    "UPDATE scenarios s SET code = left(s.code, 33) || '@' || g.join_code "
    "FROM game_sessions g WHERE g.id = s.owner_session_id",
    "DROP INDEX uq_scenarios_owner_session_id",
    "DROP INDEX uq_scenarios_code_version",
    "ALTER TABLE scenarios ADD CONSTRAINT uq_scenarios_code_version UNIQUE (code, version)",
    "ALTER TABLE scenarios DROP COLUMN owner_session_id",
    "ALTER TABLE participants DROP COLUMN captain_vote_id",
    "ALTER TABLE teams DROP COLUMN wip_from_day",
    "ALTER TABLE teams DROP COLUMN captain_by_facilitator",
    "ALTER TABLE teams DROP COLUMN captain_id",
    "ALTER TABLE teams DROP COLUMN finished_at",
    "ALTER TABLE teams DROP COLUMN current_day",
    "ALTER TABLE game_sessions DROP COLUMN total_days",
)


def upgrade() -> None:
    for statement in (
        *ADD_COLUMNS,
        EVENT_TEAMS,
        EVENT_TEAMS_INDEX,
        *BACKFILL,
        CARD_DAILY_STATE,
        GUARD_CARD_LIST,
        BUMP_CARD_LIST_VERSION,
        *TRIGGERS,
        *GRANTS,
    ):
        op.execute(statement)


def downgrade() -> None:
    # Team days, captains, votes and the record of which team an event hit are not restored
    # (0016 had one day for the whole session).
    for statement in DOWNGRADE:
        op.execute(statement)
