"""Lead Time and Cycle Time as the final business analysis defines them (US-19).

* New sessions count Lead Time as "Done day minus pull day" (``difference``); a session can
  still choose ``inclusive`` (+1). Existing sessions keep the convention they were played with.
* ``game_sessions.cycle_time_definition``: ``active`` (default, Q17) leaves out the days a card
  waited in a "ready" state; ``elapsed`` makes Cycle Time equal to Lead Time.
* ``card_flow`` gains ``cycle_time_days`` and ``team_results`` gains ``avg_cycle_time_days``.
  ``CREATE OR REPLACE VIEW`` keeps the existing columns and the grants of the views.

A waiting day is a day between the pull and Done on which the card did not move and stayed in
a "ready" state since an earlier day. Example of US-19: Analysis in progress on day 1 (ready
the same day), ready on days 2 and 3, Development on day 4, Test on day 5, Done on day 6:
Lead Time 5, Cycle Time 3.

Revision ID: 0007
Revises: 0006
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SET_DIFFERENCE_DEFAULT = (
    "ALTER TABLE game_sessions ALTER COLUMN lead_time_convention SET DEFAULT 'difference'"
)
SET_INCLUSIVE_DEFAULT = (
    "ALTER TABLE game_sessions ALTER COLUMN lead_time_convention SET DEFAULT 'inclusive'"
)
ADD_CYCLE_TIME_DEFINITION = (
    "ALTER TABLE game_sessions ADD COLUMN cycle_time_definition VARCHAR(7) "
    "DEFAULT 'active' NOT NULL"
)
ADD_CYCLE_TIME_CHECK = (
    "ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_cycle_time_definition_valid "
    "CHECK (cycle_time_definition IN ('active', 'elapsed'))"
)
DROP_CYCLE_TIME_DEFINITION = "ALTER TABLE game_sessions DROP COLUMN cycle_time_definition"

CARD_FLOW = """
CREATE OR REPLACE VIEW card_flow AS
WITH moves AS (
    SELECT m.card_id,
           (array_agg(m.day ORDER BY m.id DESC) FILTER (
               WHERE (m.from_stage_id IS NULL OR fs.kind = 'backlog') AND ts.kind <> 'backlog'
           ))[1] AS last_pull_day,
           (array_agg(m.day ORDER BY m.id DESC) FILTER (
               WHERE ts.kind = 'done' AND fs.kind IS DISTINCT FROM 'done'
           ))[1] AS last_done_day
      FROM card_movements m
      LEFT JOIN scenario_stages fs ON fs.id = m.from_stage_id
      JOIN scenario_stages ts ON ts.id = m.to_stage_id
     GROUP BY m.card_id
),
flow AS (
    SELECT c.id AS card_id,
           c.team_id,
           c.scenario_card_id,
           CASE WHEN cs.kind <> 'backlog' THEN mv.last_pull_day END AS pulled_day,
           CASE WHEN cs.kind = 'done' THEN mv.last_done_day END AS done_day
      FROM cards c
      JOIN scenario_stages cs ON cs.id = c.stage_id
      LEFT JOIN moves mv ON mv.card_id = c.id
)
SELECT f.card_id,
       f.team_id,
       t.session_id,
       sc.number AS card_number,
       sc.title,
       sc.value,
       sc.is_emergency,
       f.pulled_day,
       f.done_day,
       CASE
           WHEN f.pulled_day IS NOT NULL AND f.done_day IS NOT NULL
           THEN f.done_day - f.pulled_day
                + CASE gs.lead_time_convention WHEN 'inclusive' THEN 1 ELSE 0 END
       END AS lead_time_days,
       CASE
           WHEN f.pulled_day IS NOT NULL AND f.done_day IS NOT NULL
           THEN CAST(f.done_day - f.pulled_day
                     + CASE gs.lead_time_convention WHEN 'inclusive' THEN 1 ELSE 0 END
                     - CASE gs.cycle_time_definition WHEN 'active' THEN waiting.days ELSE 0 END
                     AS integer)
       END AS cycle_time_days
  FROM flow f
  JOIN teams t ON t.id = f.team_id
  JOIN game_sessions gs ON gs.id = t.session_id
  JOIN scenario_cards sc ON sc.id = f.scenario_card_id
  LEFT JOIN LATERAL (
       SELECT count(*) AS days
         FROM generate_series(CAST(f.pulled_day AS integer) + 1,
                              CAST(f.done_day AS integer) - 1) AS d(day)
        WHERE EXISTS (
              SELECT 1
                FROM (SELECT m.day, m.to_state
                        FROM card_movements m
                       WHERE m.card_id = f.card_id AND m.day <= d.day
                       ORDER BY m.id DESC
                       LIMIT 1) AS latest
               WHERE latest.day < d.day AND latest.to_state = 'ready')
       ) AS waiting ON true
"""

TEAM_RESULTS = """
CREATE OR REPLACE VIEW team_results AS
SELECT t.id AS team_id,
       t.session_id,
       t.name AS team_name,
       count(f.card_id) FILTER (WHERE f.done_day IS NOT NULL) AS done_cards,
       COALESCE(sum(f.value) FILTER (WHERE f.done_day IS NOT NULL), 0) AS money_earned,
       round(avg(f.lead_time_days) FILTER (WHERE f.done_day IS NOT NULL), 2) AS avg_lead_time_days,
       rank() OVER (
           PARTITION BY t.session_id
           ORDER BY COALESCE(sum(f.value) FILTER (WHERE f.done_day IS NOT NULL), 0) DESC
       ) AS money_rank,
       round(avg(f.cycle_time_days) FILTER (WHERE f.done_day IS NOT NULL), 2)
           AS avg_cycle_time_days
  FROM teams t
  LEFT JOIN card_flow f ON f.team_id = t.id
 GROUP BY t.id, t.session_id, t.name
"""

VIEWS = ("card_flow", "card_daily_state", "team_results")


def _views_of_0002() -> ModuleType:
    """The view definitions of migration 0002, to restore them on downgrade."""
    path = Path(__file__).with_name("0002_database_logic.py")
    spec = importlib.util.spec_from_file_location("migration_0002", path)
    if spec is None or spec.loader is None:
        msg = f"Cannot load {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def upgrade() -> None:
    op.execute(SET_DIFFERENCE_DEFAULT)
    op.execute(ADD_CYCLE_TIME_DEFINITION)
    op.execute(ADD_CYCLE_TIME_CHECK)
    op.execute(CARD_FLOW)
    op.execute(TEAM_RESULTS)


def downgrade() -> None:
    # A view cannot lose columns with CREATE OR REPLACE: drop and recreate the 0002 views.
    old = _views_of_0002()
    for view in reversed(VIEWS):
        op.execute(f"DROP VIEW {view}")
    for statement in (old.CARD_FLOW, old.CARD_DAILY_STATE, old.TEAM_RESULTS):
        op.execute(statement)
    op.execute(f"GRANT SELECT ON {', '.join(VIEWS)} TO app_read")
    op.execute(f"GRANT ALL PRIVILEGES ON {', '.join(VIEWS)} TO app_admin")
    op.execute(DROP_CYCLE_TIME_DEFINITION)
    op.execute(SET_INCLUSIVE_DEFAULT)
