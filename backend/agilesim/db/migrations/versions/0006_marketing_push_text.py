"""Make the text of the day-2 event "Marketing push" say what its effect does.

The seed (0004) said "Pull three more cards (ID-106, ID-107, ID-108)", but the effect pulls the
three most valuable backlog cards of each team, and ID-106 is already pulled on day 1 (the five
most valuable cards). Events proposed before this migration keep their copied text.

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = (
    "UPDATE scenario_events SET description = 'Pull the three most valuable cards from the "
    "backlog into Analysis, regardless of the load.' WHERE code = 'marketing_push' AND "
    "scenario_id IN (SELECT id FROM scenarios WHERE code = 'startup-flow' AND version = 1)"
)
DOWNGRADE = (
    "UPDATE scenario_events SET description = 'Pull three more cards (ID-106, ID-107, ID-108) "
    "into work regardless of the load.' WHERE code = 'marketing_push' AND "
    "scenario_id IN (SELECT id FROM scenarios WHERE code = 'startup-flow' AND version = 1)"
)


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
