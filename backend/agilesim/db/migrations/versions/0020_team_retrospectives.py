"""Team retrospectives (supervisor's feedback of 22 December; US-22, UC-01 step 8a).

The scenario stops the game after day 4 for a retrospective. Every team plays at its own pace, so
every team has its own: it starts by itself when the team closes the day the facilitator chose, or
at any moment when she presses the button, and the team waits until she ends it.

* ``game_sessions.retro_after_day``: the day after which a team's retrospective starts by itself
  (1 to 30); NULL: only by hand. The API gives new sessions 4, as in the scenario; sessions
  created before 0020 keep NULL, so a running game does not stop unexpectedly.
* ``game_sessions.retro_minutes``: the length of a retrospective when none is given (15 minutes
  in the scenario).
* ``team_retrospectives``: one row per retrospective of a team. ``first_day`` and ``after_day``
  are the days it looks back on; its metrics are computed from the logs, never stored. A partial
  unique index allows one open retrospective per team.
* Trigger ``team_retrospectives_team_version``: a retrospective that starts or ends gives the
  team a new ``state_version``, so the boards and the facilitator's page reload (0013, 0019).

Revision ID: 0020
Revises: 0019
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADD_COLUMNS = (
    "ALTER TABLE game_sessions ADD COLUMN retro_after_day SMALLINT",
    "ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_retro_after_day_range "
    "CHECK (retro_after_day BETWEEN 1 AND 30)",
    "ALTER TABLE game_sessions ADD COLUMN retro_minutes SMALLINT DEFAULT 15 NOT NULL",
    "ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_retro_minutes_range "
    "CHECK (retro_minutes BETWEEN 1 AND 120)",
)

CREATE_TABLE = """
CREATE TABLE team_retrospectives (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    team_id UUID NOT NULL,
    number SMALLINT NOT NULL,
    first_day SMALLINT NOT NULL,
    after_day SMALLINT NOT NULL,
    minutes SMALLINT NOT NULL,
    automatic BOOLEAN NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    ended_at TIMESTAMP WITH TIME ZONE,
    CONSTRAINT pk_team_retrospectives PRIMARY KEY (id),
    CONSTRAINT uq_team_retrospectives_team_number UNIQUE (team_id, number),
    CONSTRAINT fk_team_retrospectives_team_id_teams FOREIGN KEY(team_id)
        REFERENCES teams (id) ON DELETE CASCADE,
    CONSTRAINT ck_team_retrospectives_number_positive CHECK (number >= 1),
    CONSTRAINT ck_team_retrospectives_days_ordered
        CHECK (first_day >= 1 AND after_day >= first_day),
    CONSTRAINT ck_team_retrospectives_minutes_range CHECK (minutes BETWEEN 1 AND 120),
    CONSTRAINT ck_team_retrospectives_ended_after_started CHECK (ended_at >= started_at)
)
"""

OPEN_INDEX = (
    "CREATE UNIQUE INDEX uq_team_retrospectives_open ON team_retrospectives (team_id) "
    "WHERE ended_at IS NULL"
)

TRIGGER = (
    "CREATE TRIGGER team_retrospectives_team_version AFTER INSERT OR UPDATE "
    "ON team_retrospectives FOR EACH ROW EXECUTE FUNCTION bump_team_version()"
)

GRANTS = (
    "GRANT SELECT ON team_retrospectives TO app_read",
    "GRANT INSERT ON team_retrospectives TO app_write",
    # A retrospective is only ended; what it was stays for the record.
    "GRANT UPDATE (ended_at) ON team_retrospectives TO app_write",
    "GRANT ALL PRIVILEGES ON team_retrospectives TO app_admin",
)

DOWNGRADE = (
    "DROP TABLE team_retrospectives",
    "ALTER TABLE game_sessions DROP COLUMN retro_minutes",
    "ALTER TABLE game_sessions DROP COLUMN retro_after_day",
)


def upgrade() -> None:
    for statement in (*ADD_COLUMNS, CREATE_TABLE, OPEN_INDEX, TRIGGER, *GRANTS):
        op.execute(statement)


def downgrade() -> None:
    # A team that was in a retrospective simply plays on.
    for statement in DOWNGRADE:
        op.execute(statement)
