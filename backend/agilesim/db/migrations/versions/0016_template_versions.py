"""Template management by the administrator (US-28): a change makes a new template version.

The administrator edits card titles and values and the texts of the event cards. The API never
changes a stored template: it copies the latest version with the edits into version + 1, and new
sessions take the latest version (``SessionRepository.latest_scenario``). Running and finished
sessions keep the version they started with, so their money and logs stay as they were.

So ``app_write`` gets INSERT, and only INSERT, on the five catalogue tables; UPDATE and DELETE
stay with ``app_admin`` (``test_app_write_cannot_change_the_scenario_catalogue``).

Revision ID: 0016
Revises: 0015
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CATALOGUE_TABLES = "scenarios, scenario_stages, scenario_cards, scenario_card_work, scenario_events"


def upgrade() -> None:
    op.execute(f"GRANT INSERT ON {CATALOGUE_TABLES} TO app_write")


def downgrade() -> None:
    op.execute(f"REVOKE INSERT ON {CATALOGUE_TABLES} FROM app_write")
