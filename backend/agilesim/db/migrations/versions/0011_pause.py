"""Pause of a running game (US-06): moves, rolls and spends are refused while it is paused.

``game_sessions.paused_at`` is when the facilitator paused the game; NULL while it runs.

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADD_PAUSED_AT = "ALTER TABLE game_sessions ADD COLUMN paused_at TIMESTAMP WITH TIME ZONE"
DROP_PAUSED_AT = "ALTER TABLE game_sessions DROP COLUMN paused_at"


def upgrade() -> None:
    op.execute(ADD_PAUSED_AT)


def downgrade() -> None:
    op.execute(DROP_PAUSED_AT)
