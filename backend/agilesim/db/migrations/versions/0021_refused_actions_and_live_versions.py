"""Refused actions, and live notifications that carry the version (22 December).

* ``refused_actions`` (UC-02 step 4a, K4 in the pilot): one row for every roll, spend, move,
  refactoring or closed day the rules refused, with the reason the player read. A log of its own:
  a refused action changes nothing else, and ``card_movements`` stays a log of real moves. The
  application may only INSERT and SELECT.
* ``notify_live_change()`` now also sends ``version``, the new ``state_version`` of the team or the
  session, so a page knows what changed without asking for the version again. The triggers become
  DEFERRED constraint triggers and the function reads the version at the commit: a request that
  bumps a team several times still sends one notification (PostgreSQL drops identical ones).
* A captain vote gives the *team* a new version, not the session: before, one vote made every
  player of every team reload.

Revision ID: 0021
Revises: 0020
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CREATE_TABLE = """
CREATE TABLE refused_actions (
    id BIGINT GENERATED ALWAYS AS IDENTITY,
    team_id UUID NOT NULL,
    participant_id UUID,
    card_id UUID,
    day SMALLINT NOT NULL,
    action VARCHAR(9) NOT NULL,
    target VARCHAR(32),
    code VARCHAR(32) NOT NULL,
    reason VARCHAR(500) NOT NULL,
    occurred_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_refused_actions PRIMARY KEY (id),
    CONSTRAINT fk_refused_actions_team_id_teams FOREIGN KEY(team_id)
        REFERENCES teams (id) ON DELETE CASCADE,
    CONSTRAINT fk_refused_actions_participant_id_participants FOREIGN KEY(participant_id)
        REFERENCES participants (id) ON DELETE SET NULL,
    CONSTRAINT fk_refused_actions_card_id_cards FOREIGN KEY(card_id)
        REFERENCES cards (id) ON DELETE CASCADE,
    CONSTRAINT ck_refused_actions_day_non_negative CHECK (day >= 0),
    CONSTRAINT ck_refused_actions_action_valid
        CHECK (action IN ('roll', 'spend', 'move', 'refactor', 'close_day'))
)
"""

INDEXES = (
    "CREATE INDEX ix_refused_actions_team_id ON refused_actions (team_id)",
    "CREATE INDEX ix_refused_actions_participant_id ON refused_actions (participant_id)",
    "CREATE INDEX ix_refused_actions_card_id ON refused_actions (card_id)",
)

GRANTS = (
    "GRANT SELECT ON refused_actions TO app_read",
    "GRANT INSERT ON refused_actions TO app_write",
    "GRANT ALL PRIVILEGES ON refused_actions TO app_admin",
)

NOTIFY_WITH_VERSION = """
CREATE OR REPLACE FUNCTION notify_live_change() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    latest bigint;
BEGIN
    IF TG_TABLE_NAME = 'teams' THEN
        SELECT state_version INTO latest FROM teams WHERE id = NEW.id;
        IF FOUND THEN
            PERFORM pg_notify('agilesim_live', CAST(json_build_object(
                'scope', 'team', 'id', NEW.id, 'session_id', NEW.session_id,
                'version', latest) AS text));
        END IF;
    ELSE
        SELECT state_version INTO latest FROM game_sessions WHERE id = NEW.id;
        IF FOUND THEN
            PERFORM pg_notify('agilesim_live', CAST(json_build_object(
                'scope', 'session', 'id', NEW.id, 'session_id', NEW.id,
                'version', latest) AS text));
        END IF;
    END IF;
    RETURN NULL;
END
$$
"""

NOTIFY_WITHOUT_VERSION = """
CREATE OR REPLACE FUNCTION notify_live_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_TABLE_NAME = 'teams' THEN
        PERFORM pg_notify('agilesim_live', CAST(json_build_object(
            'scope', 'team', 'id', NEW.id, 'session_id', NEW.session_id) AS text));
    ELSE
        PERFORM pg_notify('agilesim_live', CAST(json_build_object(
            'scope', 'session', 'id', NEW.id, 'session_id', NEW.id) AS text));
    END IF;
    RETURN NULL;
END
$$
"""

DROP_LIVE_TRIGGERS = (
    "DROP TRIGGER game_sessions_live_notify ON game_sessions",
    "DROP TRIGGER teams_live_notify ON teams",
)

DEFERRED_LIVE_TRIGGERS = (
    "CREATE CONSTRAINT TRIGGER teams_live_notify AFTER UPDATE ON teams "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
    "WHEN (OLD.state_version IS DISTINCT FROM NEW.state_version) "
    "EXECUTE FUNCTION notify_live_change()",
    "CREATE CONSTRAINT TRIGGER game_sessions_live_notify AFTER UPDATE ON game_sessions "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
    "WHEN (OLD.state_version IS DISTINCT FROM NEW.state_version) "
    "EXECUTE FUNCTION notify_live_change()",
)

IMMEDIATE_LIVE_TRIGGERS = (
    "CREATE TRIGGER teams_live_notify AFTER UPDATE ON teams FOR EACH ROW "
    "WHEN (OLD.state_version IS DISTINCT FROM NEW.state_version) "
    "EXECUTE FUNCTION notify_live_change()",
    "CREATE TRIGGER game_sessions_live_notify AFTER UPDATE ON game_sessions FOR EACH ROW "
    "WHEN (OLD.state_version IS DISTINCT FROM NEW.state_version) "
    "EXECUTE FUNCTION notify_live_change()",
)

VOTE_TRIGGERS = (
    "DROP TRIGGER participants_session_version ON participants",
    "CREATE TRIGGER participants_session_version AFTER INSERT OR UPDATE OF session_id, team_id, "
    "display_name, role ON participants FOR EACH ROW EXECUTE FUNCTION bump_session_version()",
    "CREATE TRIGGER participants_vote_team_version AFTER UPDATE OF captain_vote_id "
    "ON participants FOR EACH ROW WHEN (NEW.team_id IS NOT NULL AND "
    "OLD.captain_vote_id IS DISTINCT FROM NEW.captain_vote_id) "
    "EXECUTE FUNCTION bump_team_version()",
)

OLD_VOTE_TRIGGERS = (
    "DROP TRIGGER participants_vote_team_version ON participants",
    "DROP TRIGGER participants_session_version ON participants",
    "CREATE TRIGGER participants_session_version AFTER INSERT OR UPDATE ON participants "
    "FOR EACH ROW EXECUTE FUNCTION bump_session_version()",
)


def upgrade() -> None:
    for statement in (
        CREATE_TABLE,
        *INDEXES,
        *GRANTS,
        *DROP_LIVE_TRIGGERS,
        NOTIFY_WITH_VERSION,
        *DEFERRED_LIVE_TRIGGERS,
        *VOTE_TRIGGERS,
    ):
        op.execute(statement)


def downgrade() -> None:
    for statement in (
        *OLD_VOTE_TRIGGERS,
        *DROP_LIVE_TRIGGERS,
        NOTIFY_WITHOUT_VERSION,
        *IMMEDIATE_LIVE_TRIGGERS,
        "DROP TABLE refused_actions",
    ):
        op.execute(statement)
