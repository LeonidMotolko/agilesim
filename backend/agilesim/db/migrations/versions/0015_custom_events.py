"""Enforceable events of the facilitator's own and per-team whiteboards (after the supervisor's
feedback of 7 December; an extension beyond the final BA, where Q22 let the scenario fix events).

* ``game_events``: ``effect`` (``none``, ``block_top_card``, ``skip_roll``, ``roll_modifier``,
  ``pull_cards``), ``effect_stage`` (a work stage), ``effect_amount`` (cards, 1 to 5) and
  ``effect_points`` (points to unblock or the change of a roll, -6 to 6). Only events the
  facilitator adds carry them; a scenario event keeps taking its effect from the catalogue.
* ``cards.unblock_points``: the points of the card's own stage that remove its block (1 to 6);
  NULL means 3, the scenario's rule.
* ``teams.board_url``: the LegoScrum team's own whiteboard; the session's link stays the shared
  fallback. A change gives the team a new version, so the players see it at once.

Revision ID: 0015
Revises: 0014
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADD_COLUMNS = (
    "ALTER TABLE game_events ADD COLUMN effect VARCHAR(14)",
    "ALTER TABLE game_events ADD CONSTRAINT ck_game_events_effect_valid "
    "CHECK (effect IN ('none', 'block_top_card', 'skip_roll', 'roll_modifier', 'pull_cards'))",
    "ALTER TABLE game_events ADD COLUMN effect_stage VARCHAR(32)",
    "ALTER TABLE game_events ADD CONSTRAINT ck_game_events_effect_stage_valid "
    "CHECK (effect_stage IN ('analysis', 'development', 'testing'))",
    "ALTER TABLE game_events ADD COLUMN effect_amount SMALLINT",
    "ALTER TABLE game_events ADD CONSTRAINT ck_game_events_effect_amount_range "
    "CHECK (effect_amount BETWEEN 1 AND 5)",
    "ALTER TABLE game_events ADD COLUMN effect_points SMALLINT",
    "ALTER TABLE game_events ADD CONSTRAINT ck_game_events_effect_points_range "
    "CHECK (effect_points BETWEEN -6 AND 6)",
    "ALTER TABLE game_events ADD CONSTRAINT ck_game_events_effect_stage_given "
    "CHECK (effect IS NULL OR effect NOT IN ('skip_roll', 'roll_modifier') "
    "OR effect_stage IS NOT NULL)",
    "ALTER TABLE game_events ADD CONSTRAINT ck_game_events_template_has_no_effect "
    "CHECK (source <> 'template' OR effect IS NULL)",
    "ALTER TABLE cards ADD COLUMN unblock_points SMALLINT",
    "ALTER TABLE cards ADD CONSTRAINT ck_cards_unblock_points_range "
    "CHECK (unblock_points BETWEEN 1 AND 6)",
    "ALTER TABLE teams ADD COLUMN board_url VARCHAR(500)",
)

TRIGGERS = (
    "CREATE TRIGGER teams_board_url_version BEFORE UPDATE OF board_url ON teams "
    "FOR EACH ROW EXECUTE FUNCTION set_state_version()",
)

DOWNGRADE = (
    "DROP TRIGGER teams_board_url_version ON teams",
    "ALTER TABLE teams DROP COLUMN board_url",
    "ALTER TABLE cards DROP COLUMN unblock_points",
    # Constraints that span two columns go first; the others go with their column.
    "ALTER TABLE game_events DROP CONSTRAINT ck_game_events_template_has_no_effect",
    "ALTER TABLE game_events DROP CONSTRAINT ck_game_events_effect_stage_given",
    "ALTER TABLE game_events DROP COLUMN effect_points",
    "ALTER TABLE game_events DROP COLUMN effect_amount",
    "ALTER TABLE game_events DROP COLUMN effect_stage",
    "ALTER TABLE game_events DROP COLUMN effect",
)


def upgrade() -> None:
    for statement in (*ADD_COLUMNS, *TRIGGERS):
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
