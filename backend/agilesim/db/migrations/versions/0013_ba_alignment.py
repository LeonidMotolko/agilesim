"""Alignment with the final BA: start board, session settings, live-update versions.

* ``scenario_cards.start_stage_code`` / ``start_state``: the column a card starts the game in
  (Q20: ID-101 in Testing, ID-102 in Development, as on the supervisor's start board). NULL: the
  card waits in the backlog.
* ``game_sessions``: ``emergency_penalty`` (US-13: money lost when the emergency card is still
  open after the last day, default 0), ``dev_bonus_capped`` (US-14: the +1 of refactoring stops at
  6 when switched on), ``ai_free_text`` (US-23: the facilitator's own text goes to the AI only
  when she switches it on), ``wip_switched_on_day`` (the day the WIP limits were switched on).
* ``state_version`` on ``game_sessions`` and ``teams`` with triggers: every change that a board
  or the facilitator's page shows takes a new number from ``state_version_seq``, so a client only
  has to poll one small value to know when to reload (US-04, US-21: updates within 2 s).
* Catalogue rows that a database already holds get the values known from the supervisor's
  logging table and the start positions; the demo sessions that came with the old catalogue
  loader are removed (production plays only real sessions).

Revision ID: 0013
Revises: 0012
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADD_COLUMNS = (
    "ALTER TABLE scenario_cards ADD COLUMN start_stage_code VARCHAR(32)",
    "ALTER TABLE scenario_cards ADD COLUMN start_state VARCHAR(11)",
    "ALTER TABLE scenario_cards ADD CONSTRAINT ck_scenario_cards_start_state_valid "
    "CHECK (start_state IN ('in_progress', 'ready'))",
    "ALTER TABLE scenario_cards ADD CONSTRAINT ck_scenario_cards_start_position_complete "
    "CHECK ((start_stage_code IS NULL) = (start_state IS NULL))",
    "ALTER TABLE game_sessions ADD COLUMN emergency_penalty NUMERIC(10, 2) DEFAULT 0 NOT NULL",
    "ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_emergency_penalty_non_negative "
    "CHECK (emergency_penalty >= 0)",
    "ALTER TABLE game_sessions ADD COLUMN dev_bonus_capped BOOLEAN DEFAULT false NOT NULL",
    "ALTER TABLE game_sessions ADD COLUMN ai_free_text BOOLEAN DEFAULT false NOT NULL",
    "ALTER TABLE game_sessions ADD COLUMN wip_switched_on_day SMALLINT",
    "ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_wip_switched_on_day_positive "
    "CHECK (wip_switched_on_day >= 1)",
    "ALTER TABLE game_sessions ADD COLUMN state_version BIGINT DEFAULT 0 NOT NULL",
    "ALTER TABLE teams ADD COLUMN state_version BIGINT DEFAULT 0 NOT NULL",
)

CREATE_SEQUENCE = "CREATE SEQUENCE state_version_seq"

SET_STATE_VERSION = """
CREATE FUNCTION set_state_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.state_version := nextval('state_version_seq');
    RETURN NEW;
END
$$
"""

BUMP_TEAM_VERSION = """
CREATE FUNCTION bump_team_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE teams SET state_version = nextval('state_version_seq') WHERE id = NEW.team_id;
    RETURN NULL;
END
$$
"""

BUMP_SESSION_VERSION = """
CREATE FUNCTION bump_session_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE game_sessions SET state_version = nextval('state_version_seq')
     WHERE id = NEW.session_id;
    RETURN NULL;
END
$$
"""

BUMP_SESSION_VERSION_GONE = """
CREATE FUNCTION bump_session_version_gone() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE game_sessions SET state_version = nextval('state_version_seq')
     WHERE id = OLD.session_id;
    RETURN NULL;
END
$$
"""

TRIGGERS = (
    "CREATE TRIGGER game_sessions_state_version BEFORE UPDATE ON game_sessions "
    "FOR EACH ROW EXECUTE FUNCTION set_state_version()",
    "CREATE TRIGGER teams_refactoring_version BEFORE UPDATE OF refactored_on_day ON teams "
    "FOR EACH ROW EXECUTE FUNCTION set_state_version()",
    "CREATE TRIGGER cards_team_version AFTER UPDATE ON cards "
    "FOR EACH ROW EXECUTE FUNCTION bump_team_version()",
    "CREATE TRIGGER card_movements_team_version AFTER INSERT ON card_movements "
    "FOR EACH ROW EXECUTE FUNCTION bump_team_version()",
    "CREATE TRIGGER dice_rolls_team_version AFTER INSERT ON dice_rolls "
    "FOR EACH ROW EXECUTE FUNCTION bump_team_version()",
    "CREATE TRIGGER point_spends_team_version AFTER INSERT ON point_spends "
    "FOR EACH ROW EXECUTE FUNCTION bump_team_version()",
    "CREATE TRIGGER game_events_session_version AFTER INSERT OR UPDATE ON game_events "
    "FOR EACH ROW EXECUTE FUNCTION bump_session_version()",
    "CREATE TRIGGER participants_session_version AFTER INSERT OR UPDATE ON participants "
    "FOR EACH ROW EXECUTE FUNCTION bump_session_version()",
    "CREATE TRIGGER participants_gone_session_version AFTER DELETE ON participants "
    "FOR EACH ROW EXECUTE FUNCTION bump_session_version_gone()",
    "CREATE TRIGGER teams_session_version AFTER INSERT ON teams "
    "FOR EACH ROW EXECUTE FUNCTION bump_session_version()",
)

GRANTS = (
    "GRANT USAGE ON SEQUENCE state_version_seq TO app_write",
    "GRANT ALL PRIVILEGES ON SEQUENCE state_version_seq TO app_admin",
)

# Values known from the supervisor's logging table (BA 1.1.2, A.2, Q13); a fresh database gets
# them from db/demo/backlog.sql, this updates a database that loaded the older catalogue.
KNOWN_VALUES = """
UPDATE scenario_cards sc
   SET value = v.value
  FROM scenarios s,
       (VALUES (101, 20), (102, 40), (104, 100), (105, 80), (106, 90), (115, 110), (116, 85),
               (118, 20)) AS v(number, value)
 WHERE s.id = sc.scenario_id AND s.code = 'startup-flow' AND sc.number = v.number
"""

START_POSITIONS = """
UPDATE scenario_cards sc
   SET start_stage_code = v.stage, start_state = 'in_progress'
  FROM scenarios s,
       (VALUES (101, 'testing'), (102, 'development')) AS v(number, stage)
 WHERE s.id = sc.scenario_id AND s.code = 'startup-flow' AND sc.number = v.number
"""

# A card on the start board has no work left in the stages before its start column.
START_WORK = """
DELETE FROM scenario_card_work w
 USING scenario_cards sc, scenario_stages st, scenario_stages start
 WHERE sc.id = w.scenario_card_id AND st.id = w.stage_id
   AND sc.start_stage_code IS NOT NULL
   AND start.scenario_id = sc.scenario_id AND start.code = sc.start_stage_code
   AND st.position < start.position
"""

DELETE_DEMO_SESSIONS = (
    "DELETE FROM game_sessions WHERE join_code IN ('DEMO01', 'DEMO02')",
    "DELETE FROM facilitators WHERE email = 'demo.facilitator@example.com' "
    "AND NOT EXISTS (SELECT 1 FROM game_sessions g WHERE g.facilitator_id = facilitators.id)",
)

DOWNGRADE = (
    "DROP TRIGGER teams_session_version ON teams",
    "DROP TRIGGER participants_gone_session_version ON participants",
    "DROP TRIGGER participants_session_version ON participants",
    "DROP TRIGGER game_events_session_version ON game_events",
    "DROP TRIGGER point_spends_team_version ON point_spends",
    "DROP TRIGGER dice_rolls_team_version ON dice_rolls",
    "DROP TRIGGER card_movements_team_version ON card_movements",
    "DROP TRIGGER cards_team_version ON cards",
    "DROP TRIGGER teams_refactoring_version ON teams",
    "DROP TRIGGER game_sessions_state_version ON game_sessions",
    "DROP FUNCTION bump_session_version_gone()",
    "DROP FUNCTION bump_session_version()",
    "DROP FUNCTION bump_team_version()",
    "DROP FUNCTION set_state_version()",
    "DROP SEQUENCE state_version_seq",
    "ALTER TABLE teams DROP COLUMN state_version",
    "ALTER TABLE game_sessions DROP COLUMN state_version",
    "ALTER TABLE game_sessions DROP COLUMN wip_switched_on_day",
    "ALTER TABLE game_sessions DROP COLUMN ai_free_text",
    "ALTER TABLE game_sessions DROP COLUMN dev_bonus_capped",
    "ALTER TABLE game_sessions DROP COLUMN emergency_penalty",
    "ALTER TABLE scenario_cards DROP COLUMN start_state",
    "ALTER TABLE scenario_cards DROP COLUMN start_stage_code",
)


def upgrade() -> None:
    for statement in (
        *ADD_COLUMNS,
        CREATE_SEQUENCE,
        SET_STATE_VERSION,
        BUMP_TEAM_VERSION,
        BUMP_SESSION_VERSION,
        BUMP_SESSION_VERSION_GONE,
        *TRIGGERS,
        *GRANTS,
        KNOWN_VALUES,
        START_POSITIONS,
        START_WORK,
        *DELETE_DEMO_SESSIONS,
    ):
        op.execute(statement)


def downgrade() -> None:
    # The catalogue values, the removed work squares and the demo sessions are data: they are
    # not restored (load db/demo/demo_data.sql again for the demo sessions).
    for statement in DOWNGRADE:
        op.execute(statement)
