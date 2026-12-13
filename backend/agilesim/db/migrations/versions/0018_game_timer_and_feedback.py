"""Game timer and published feedback (UI round after the Kanban feedback, 13 December).

* ``game_sessions.timer_minutes``: the length of the game timer the facilitator set (1 to 240
  minutes). The timer runs for the whole game: set in the lobby it starts with the game
  (``timer_ends_at`` is set at the start); set while the game runs it starts at once. NULL: no
  timer was set (or it was stopped).
* ``ai_drafts.team_day``: the team's day when the draft was made (0 to 30), shown on the
  feedback blocks of the players ("Feedback 2 · day 8"). Drafts made before 0018 keep NULL.
* Version triggers: an approved (possibly edited) retrospective feedback gives its team a new
  ``state_version``, so the players see it within the 1-2 s of polling; a stored survey answer
  gives the player's team a new number (the session's own number while the player has no team).

Revision ID: 0018
Revises: 0017
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADD_COLUMNS = (
    "ALTER TABLE game_sessions ADD COLUMN timer_minutes SMALLINT",
    "ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_timer_minutes_range "
    "CHECK (timer_minutes BETWEEN 1 AND 240)",
    "ALTER TABLE ai_drafts ADD COLUMN team_day SMALLINT",
    "ALTER TABLE ai_drafts ADD CONSTRAINT ck_ai_drafts_team_day_range "
    "CHECK (team_day BETWEEN 0 AND 30)",
)

# A survey answer belongs to a player; the player's page polls the team's version (which
# carries the session's number too), and the facilitator's page sums the teams' versions. A
# player who has no team yet is reached through the session's own number.
BUMP_SURVEY_VERSION = """
CREATE FUNCTION bump_survey_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE teams SET state_version = nextval('state_version_seq')
     WHERE id = (SELECT team_id FROM participants WHERE id = NEW.participant_id);
    IF NOT FOUND THEN
        UPDATE game_sessions SET state_version = nextval('state_version_seq')
         WHERE id = (SELECT session_id FROM participants WHERE id = NEW.participant_id);
    END IF;
    RETURN NULL;
END
$$
"""

TRIGGERS = (
    # Only an approved retrospective of a team is shown to its players; a new draft, a rejection
    # or an event proposal changes nothing they see.
    "CREATE TRIGGER ai_drafts_feedback_team_version AFTER INSERT OR UPDATE OF status, content "
    "ON ai_drafts FOR EACH ROW WHEN (NEW.kind = 'retro_feedback' AND NEW.status = 'approved' "
    "AND NEW.team_id IS NOT NULL) EXECUTE FUNCTION bump_team_version()",
    "CREATE TRIGGER survey_responses_version AFTER INSERT OR UPDATE ON survey_responses "
    "FOR EACH ROW EXECUTE FUNCTION bump_survey_version()",
)

DOWNGRADE = (
    "DROP TRIGGER survey_responses_version ON survey_responses",
    "DROP TRIGGER ai_drafts_feedback_team_version ON ai_drafts",
    "DROP FUNCTION bump_survey_version()",
    "ALTER TABLE ai_drafts DROP COLUMN team_day",
    "ALTER TABLE game_sessions DROP COLUMN timer_minutes",
)


def upgrade() -> None:
    for statement in (*ADD_COLUMNS, BUMP_SURVEY_VERSION, *TRIGGERS):
        op.execute(statement)


def downgrade() -> None:
    # A timer that runs keeps running (timer_ends_at stays); only its length is forgotten.
    for statement in DOWNGRADE:
        op.execute(statement)
