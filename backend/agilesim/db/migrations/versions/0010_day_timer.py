"""Advisory timer of the game day (Q14 of the business analysis: shown, not blocking).

``game_sessions.timer_ends_at`` is when the timer the facilitator started runs out; NULL when no
timer runs. Closing the day stops it.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADD_TIMER = "ALTER TABLE game_sessions ADD COLUMN timer_ends_at TIMESTAMP WITH TIME ZONE"
DROP_TIMER = "ALTER TABLE game_sessions DROP COLUMN timer_ends_at"


def upgrade() -> None:
    op.execute(ADD_TIMER)


def downgrade() -> None:
    op.execute(DROP_TIMER)
