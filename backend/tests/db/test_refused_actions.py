"""The log of refused actions (0021): the application adds rows and never changes them."""

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from tests.db import factories as f
from tests.db.conftest import as_role, failing

pytestmark = pytest.mark.db

INSERT = sa.text(
    "INSERT INTO refused_actions (team_id, participant_id, day, action, code, reason) "
    "VALUES (:team, :player, 1, 'roll', 'conflict', 'already rolled')"
)


def test_the_application_adds_refusals_but_cannot_change_them(db: Session) -> None:
    team = f.make_team(db)
    player = f.make_participant(db, team)

    with as_role(db, "app_write"):
        db.execute(INSERT, {"team": team.id, "player": player.id})
        for statement in ("UPDATE refused_actions SET day = 2", "DELETE FROM refused_actions"):
            with failing(db, ProgrammingError, match="permission denied"):
                db.execute(sa.text(statement))

    assert db.scalar(sa.text("SELECT count(*) FROM refused_actions")) == 1


def test_a_removed_player_leaves_the_log_without_a_name(db: Session) -> None:
    team = f.make_team(db)
    player = f.make_participant(db, team)
    db.execute(INSERT, {"team": team.id, "player": player.id})

    db.execute(sa.text("DELETE FROM participants WHERE id = :id"), {"id": player.id})

    assert db.execute(sa.text("SELECT participant_id, reason FROM refused_actions")).all() == [
        (None, "already rolled")
    ]
