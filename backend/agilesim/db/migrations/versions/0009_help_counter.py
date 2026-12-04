"""Counter of help openings per session (US-32), a pilot measure of the business analysis.

The facilitator opens the help of the current game step; every opening adds 1.

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADD_HELP_OPENED = "ALTER TABLE game_sessions ADD COLUMN help_opened INTEGER DEFAULT 0 NOT NULL"
ADD_HELP_CHECK = (
    "ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_help_opened_non_negative "
    "CHECK (help_opened >= 0)"
)
DROP_HELP_OPENED = "ALTER TABLE game_sessions DROP COLUMN help_opened"


def upgrade() -> None:
    op.execute(ADD_HELP_OPENED)
    op.execute(ADD_HELP_CHECK)


def downgrade() -> None:
    op.execute(DROP_HELP_OPENED)
