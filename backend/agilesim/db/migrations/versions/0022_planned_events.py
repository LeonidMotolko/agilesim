"""Events planned for a day (feedback of 23 December).

The facilitator can create an event for later, before or during the game, and set the day on which
it hits its teams, at once or afterwards. Every team plays at its own pace, so the event hits each
team when *that team's* day begins.

* ``game_events``: ``planned`` (created for later), ``planned_day`` (NULL: not decided yet) and
  ``for_all_teams`` (every team, also one added to the lobby afterwards; otherwise the teams named
  in ``game_event_teams``).
* ``game_event_teams.skipped_reason``: why a planned event could not happen to the team on its day
  (for example a second emergency card). A plan never stops a team from closing its day.

Existing events keep their meaning: they are not planned.

Revision ID: 0022
Revises: 0021
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = (
    "ALTER TABLE game_events ADD COLUMN planned BOOLEAN DEFAULT false NOT NULL",
    "ALTER TABLE game_events ADD COLUMN planned_day SMALLINT",
    "ALTER TABLE game_events ADD COLUMN for_all_teams BOOLEAN DEFAULT false NOT NULL",
    "ALTER TABLE game_events ADD CONSTRAINT ck_game_events_planned_day_range "
    "CHECK (planned_day BETWEEN 1 AND 30)",
    "ALTER TABLE game_events ADD CONSTRAINT ck_game_events_planned_day_of_planned "
    "CHECK (planned OR planned_day IS NULL)",
    "ALTER TABLE game_event_teams ADD COLUMN skipped_reason VARCHAR(200)",
    "ALTER TABLE game_event_teams ADD CONSTRAINT ck_game_event_teams_hit_or_skipped "
    "CHECK (day IS NULL OR skipped_reason IS NULL)",
    "GRANT UPDATE (skipped_reason) ON game_event_teams TO app_write",
)

DOWNGRADE = (
    "REVOKE UPDATE (skipped_reason) ON game_event_teams FROM app_write",
    "ALTER TABLE game_event_teams DROP CONSTRAINT ck_game_event_teams_hit_or_skipped",
    "ALTER TABLE game_event_teams DROP COLUMN skipped_reason",
    "ALTER TABLE game_events DROP CONSTRAINT ck_game_events_planned_day_of_planned",
    "ALTER TABLE game_events DROP CONSTRAINT ck_game_events_planned_day_range",
    "ALTER TABLE game_events DROP COLUMN for_all_teams",
    "ALTER TABLE game_events DROP COLUMN planned_day",
    "ALTER TABLE game_events DROP COLUMN planned",
)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
