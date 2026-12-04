"""Refactoring of the technical-debt event (US-14).

``teams.refactored_on_day`` is the day the team spent its whole Development roll on refactoring
(day 6 in Startup Flow): no card gets those points, and every later Development roll counts one
more point (a roll of 3 counts as 4, a 6 as 7). NULL: the team did not refactor.

Revision ID: 0012
Revises: 0011
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADD_REFACTORED_ON_DAY = "ALTER TABLE teams ADD COLUMN refactored_on_day SMALLINT"
ADD_DAY_CHECK = (
    "ALTER TABLE teams ADD CONSTRAINT ck_teams_refactored_on_day_positive "
    "CHECK (refactored_on_day >= 1)"
)
DROP_REFACTORED_ON_DAY = "ALTER TABLE teams DROP COLUMN refactored_on_day"


def upgrade() -> None:
    op.execute(ADD_REFACTORED_ON_DAY)
    op.execute(ADD_DAY_CHECK)


def downgrade() -> None:
    op.execute(DROP_REFACTORED_ON_DAY)
