"""Live notifications: a committed version change is pushed to the API (Server-Sent Events).

The live stress test of 13 December showed that 36 browsers polling the version once a second
need more requests than the free instance serves, so a change reached the team mates after
6.8 s (p50). Instead, the database announces every new ``state_version`` of a team or a session
on the channel ``agilesim_live``; one listener per API process fans it out to the open event
streams (``agilesim.live``), and the browsers check the version only when told to.

* ``notify_live_change()``: ``pg_notify('agilesim_live', ...)`` with
  ``{"scope": "team", "id": <team>, "session_id": <session>}`` or
  ``{"scope": "session", "id": <session>, "session_id": <session>}``. PostgreSQL delivers a
  notification only when the transaction commits (a rolled-back change announces nothing) and
  drops duplicates within one transaction, so a request that moves several cards sends one.
* Triggers ``teams_live_notify`` and ``game_sessions_live_notify``: AFTER UPDATE, FOR EACH ROW,
  WHEN the ``state_version`` changed. Not ``AFTER UPDATE OF state_version``: a column list only
  sees the columns in the statement's SET list, and most bumps are made by the BEFORE triggers of
  0013/0017 (``set_state_version()`` on a new day, a captain, a pause, any session update), which
  a column trigger would miss. Every bump is an UPDATE of one of the two tables (a new team or
  participant bumps its session), so no INSERT needs a trigger.

Revision ID: 0019
Revises: 0018
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The payload is built in SQL, so the API needs no query to know what changed. CAST instead of
# ``::text``: the statement goes through SQLAlchemy's text(), which reads ``:name`` as a
# parameter.
NOTIFY_LIVE_CHANGE = """
CREATE FUNCTION notify_live_change() RETURNS trigger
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

TRIGGERS = (
    "CREATE TRIGGER teams_live_notify AFTER UPDATE ON teams FOR EACH ROW "
    "WHEN (OLD.state_version IS DISTINCT FROM NEW.state_version) "
    "EXECUTE FUNCTION notify_live_change()",
    "CREATE TRIGGER game_sessions_live_notify AFTER UPDATE ON game_sessions FOR EACH ROW "
    "WHEN (OLD.state_version IS DISTINCT FROM NEW.state_version) "
    "EXECUTE FUNCTION notify_live_change()",
)

DOWNGRADE = (
    "DROP TRIGGER game_sessions_live_notify ON game_sessions",
    "DROP TRIGGER teams_live_notify ON teams",
    "DROP FUNCTION notify_live_change()",
)


def upgrade() -> None:
    for statement in (NOTIFY_LIVE_CHANGE, *TRIGGERS):
        op.execute(statement)


def downgrade() -> None:
    # The clients fall back to polling the version when no change arrives.
    for statement in DOWNGRADE:
        op.execute(statement)
