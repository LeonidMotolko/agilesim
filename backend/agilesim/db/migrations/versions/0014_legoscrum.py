"""LegoScrum, simplified phase 2 (US-26, US-29, US-30, US-31; UC-03).

* ``scenarios``: the LegoScrum template (kind ``scrum``; no stages, cards or events).
* ``game_sessions``: ``sprint_count`` (2 or 3 in the scenario, 1 to 5 allowed), ``current_sprint``
  and ``sprint_phase`` (planning, sprinting, review, retrospective), ``board_url`` (the team
  whiteboards where the teams build; the platform does not draw LEGO, Q9).
* ``teams.capacity``: how many items the team commits to in a sprint (US-29).
* ``backlog_items``: the product backlog the facilitator (Product Owner) fills, with story points
  1 to 12 and a priority.
* ``sprint_items``: an item planned by a team in a sprint and the review result (US-29, US-30).
* Version triggers like 0013 (also on delete), so every client sees changes within 2 s.

Revision ID: 0014
Revises: 0013
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCENARIO = (
    "INSERT INTO scenarios (code, version, kind, name) "
    "VALUES ('legoscrum', 1, 'scrum', 'LegoScrum (Scrum)')"
)

ADD_COLUMNS = (
    "ALTER TABLE game_sessions ADD COLUMN sprint_count SMALLINT",
    "ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_sprint_count_range "
    "CHECK (sprint_count BETWEEN 1 AND 5)",
    "ALTER TABLE game_sessions ADD COLUMN current_sprint SMALLINT",
    "ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_current_sprint_positive "
    "CHECK (current_sprint >= 1)",
    "ALTER TABLE game_sessions ADD COLUMN sprint_phase VARCHAR(13)",
    "ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_sprint_phase_valid "
    "CHECK (sprint_phase IN ('planning', 'sprinting', 'review', 'retrospective'))",
    "ALTER TABLE game_sessions ADD COLUMN board_url VARCHAR(500)",
    "ALTER TABLE teams ADD COLUMN capacity SMALLINT",
    "ALTER TABLE teams ADD CONSTRAINT ck_teams_capacity_positive CHECK (capacity >= 1)",
)

BACKLOG_ITEMS = """
CREATE TABLE backlog_items (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    session_id UUID NOT NULL,
    title VARCHAR(200) NOT NULL,
    story_points SMALLINT NOT NULL,
    priority INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_backlog_items PRIMARY KEY (id),
    CONSTRAINT fk_backlog_items_session_id_game_sessions FOREIGN KEY(session_id)
        REFERENCES game_sessions (id) ON DELETE CASCADE,
    CONSTRAINT ck_backlog_items_story_points_range CHECK (story_points BETWEEN 1 AND 12)
)
"""

SPRINT_ITEMS = """
CREATE TABLE sprint_items (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    team_id UUID NOT NULL,
    item_id UUID NOT NULL,
    sprint SMALLINT NOT NULL,
    status VARCHAR(8) DEFAULT 'planned' NOT NULL,
    note TEXT,
    reviewed_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_sprint_items PRIMARY KEY (id),
    CONSTRAINT fk_sprint_items_team_id_teams FOREIGN KEY(team_id)
        REFERENCES teams (id) ON DELETE CASCADE,
    CONSTRAINT fk_sprint_items_item_id_backlog_items FOREIGN KEY(item_id)
        REFERENCES backlog_items (id) ON DELETE CASCADE,
    CONSTRAINT uq_sprint_items_item_sprint UNIQUE (item_id, sprint),
    CONSTRAINT ck_sprint_items_sprint_positive CHECK (sprint >= 1),
    CONSTRAINT ck_sprint_items_status_valid CHECK (status IN ('planned', 'accepted', 'rejected')),
    CONSTRAINT ck_sprint_items_review_complete CHECK ((status = 'planned') = (reviewed_at IS NULL))
)
"""

INDEXES = (
    "CREATE INDEX ix_backlog_items_session_id ON backlog_items (session_id)",
    "CREATE INDEX ix_sprint_items_team_id ON sprint_items (team_id)",
)

GRANTS = (
    "GRANT SELECT ON backlog_items, sprint_items TO app_read",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON backlog_items, sprint_items TO app_write",
    "GRANT ALL PRIVILEGES ON backlog_items, sprint_items TO app_admin",
)

# Every LegoScrum change bumps the session's version: the players of all teams see the plan,
# the review and the velocities of the other teams too (team versions include it).
BUMP_BACKLOG = """
CREATE FUNCTION bump_backlog_session_version() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    target UUID;
BEGIN
    IF TG_OP = 'DELETE' THEN
        target := OLD.session_id;
    ELSE
        target := NEW.session_id;
    END IF;
    UPDATE game_sessions SET state_version = nextval('state_version_seq') WHERE id = target;
    RETURN NULL;
END
$$
"""

BUMP_SPRINT = """
CREATE FUNCTION bump_sprint_session_version() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    target UUID;
BEGIN
    IF TG_OP = 'DELETE' THEN
        target := OLD.team_id;
    ELSE
        target := NEW.team_id;
    END IF;
    UPDATE game_sessions SET state_version = nextval('state_version_seq')
     WHERE id = (SELECT session_id FROM teams WHERE id = target);
    RETURN NULL;
END
$$
"""

TRIGGERS = (
    "CREATE TRIGGER backlog_items_session_version AFTER INSERT OR UPDATE OR DELETE "
    "ON backlog_items FOR EACH ROW EXECUTE FUNCTION bump_backlog_session_version()",
    "CREATE TRIGGER sprint_items_session_version AFTER INSERT OR UPDATE OR DELETE "
    "ON sprint_items FOR EACH ROW EXECUTE FUNCTION bump_sprint_session_version()",
    "CREATE TRIGGER teams_capacity_version BEFORE UPDATE OF capacity ON teams "
    "FOR EACH ROW EXECUTE FUNCTION set_state_version()",
)

DOWNGRADE = (
    "DROP TRIGGER teams_capacity_version ON teams",
    "DROP TABLE sprint_items",
    "DROP TABLE backlog_items",
    "DROP FUNCTION bump_sprint_session_version()",
    "DROP FUNCTION bump_backlog_session_version()",
    "ALTER TABLE teams DROP COLUMN capacity",
    "ALTER TABLE game_sessions DROP COLUMN board_url",
    "ALTER TABLE game_sessions DROP COLUMN sprint_phase",
    "ALTER TABLE game_sessions DROP COLUMN current_sprint",
    "ALTER TABLE game_sessions DROP COLUMN sprint_count",
    "DELETE FROM game_sessions WHERE scenario_id IN "
    "(SELECT id FROM scenarios WHERE code = 'legoscrum' AND version = 1)",
    "DELETE FROM scenarios WHERE code = 'legoscrum' AND version = 1",
)


def upgrade() -> None:
    for statement in (
        SCENARIO,
        *ADD_COLUMNS,
        BACKLOG_ITEMS,
        SPRINT_ITEMS,
        *INDEXES,
        *GRANTS,
        BUMP_BACKLOG,
        BUMP_SPRINT,
        *TRIGGERS,
    ):
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
