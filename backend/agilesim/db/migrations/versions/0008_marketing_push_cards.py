"""The day-2 event "Marketing push" pulls the cards the scenario names (US-11).

``scenario_events.effect_card_numbers`` lists the cards a ``pull_cards`` event pulls, in order;
a card that is no longer in the backlog is skipped. Without the list the event pulls the
``effect_amount`` most valuable backlog cards, as before. Marketing push names ID-107, ID-108
and ID-106: ID-106 is normally pulled on day 1 already, so usually two cards enter Analysis.

Revision ID: 0008
Revises: 0007
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADD_CARD_NUMBERS = "ALTER TABLE scenario_events ADD COLUMN effect_card_numbers SMALLINT[]"
SET_CARD_NUMBERS = (
    "UPDATE scenario_events SET effect_card_numbers = '{107,108,106}', description = 'Pull "
    "the cards ID-107 and ID-108 into Analysis, and ID-106 if it is still in the backlog, "
    "regardless of the load.' WHERE code = 'marketing_push' AND scenario_id IN (SELECT id "
    "FROM scenarios WHERE code = 'startup-flow' AND version = 1)"
)
RESTORE_TEXT = (
    "UPDATE scenario_events SET description = 'Pull the three most valuable cards from the "
    "backlog into Analysis, regardless of the load.' WHERE code = 'marketing_push' AND "
    "scenario_id IN (SELECT id FROM scenarios WHERE code = 'startup-flow' AND version = 1)"
)
DROP_CARD_NUMBERS = "ALTER TABLE scenario_events DROP COLUMN effect_card_numbers"


def upgrade() -> None:
    op.execute(ADD_CARD_NUMBERS)
    op.execute(SET_CARD_NUMBERS)


def downgrade() -> None:
    op.execute(RESTORE_TEXT)
    op.execute(DROP_CARD_NUMBERS)
