"""The live-update versions (0013): triggers give a team or a session a new number on change."""

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from agilesim.db.enums import CardColumnState, EventSource
from agilesim.db.models import DiceRoll, GameEvent, GameSession, PointSpend, Team
from agilesim.repositories.game import GameRepository
from tests.db import factories as f
from tests.db.conftest import as_role

pytestmark = pytest.mark.db


def team_version(db: Session, team: Team) -> int:
    db.flush()
    query = sa.text("SELECT state_version FROM teams WHERE id = :id")
    return int(db.scalar(query, {"id": team.id}))


def session_version(db: Session, session_id: uuid.UUID) -> int:
    db.flush()
    query = sa.text("SELECT state_version FROM game_sessions WHERE id = :id")
    return int(db.scalar(query, {"id": session_id}))


def test_every_change_of_a_board_gives_the_team_a_new_version(db: Session) -> None:
    team = f.make_team(db)
    card = f.make_card(db, team, 104, 100)
    development = f.stages(db)["development"]
    seen = [team_version(db, team)]

    f.move(db, card, "analysis", day=1, state=CardColumnState.IN_PROGRESS)  # a movement
    seen.append(team_version(db, team))
    db.add(
        DiceRoll(team_id=team.id, stage_id=development.id, day=1, value=4, request_id=uuid.uuid4())
    )
    seen.append(team_version(db, team))
    db.add(
        PointSpend(
            team_id=team.id,
            card_id=card.id,
            day=1,
            source_stage_id=card.stage_id,
            target_stage_id=card.stage_id,
            points_spent=1,
            squares_crossed=1,
            request_id=uuid.uuid4(),
        )
    )
    seen.append(team_version(db, team))
    db.execute(sa.text("UPDATE cards SET is_blocked = true WHERE id = :id"), {"id": card.id})
    seen.append(team_version(db, team))
    db.execute(sa.text("UPDATE teams SET refactored_on_day = 6 WHERE id = :id"), {"id": team.id})
    seen.append(team_version(db, team))

    assert seen == sorted(seen)  # one sequence: the numbers only grow
    assert len(set(seen)) == len(seen)


def test_a_new_team_board_link_gives_the_team_a_new_version(db: Session) -> None:
    team = f.make_team(db)
    before = team_version(db, team)

    db.execute(
        sa.text("UPDATE teams SET board_url = 'https://miro.com/x' WHERE id = :id"),
        {"id": team.id},
    )

    assert team_version(db, team) > before


def test_renaming_a_team_does_not_reload_the_boards(db: Session) -> None:
    team = f.make_team(db)
    before = team_version(db, team)

    db.execute(sa.text("UPDATE teams SET name = 'Omega' WHERE id = :id"), {"id": team.id})

    assert team_version(db, team) == before


def test_the_session_gets_a_new_version_with_its_teams_players_and_events(db: Session) -> None:
    game = f.make_session(db)
    seen = [session_version(db, game.id)]

    team = f.make_team(db, game)  # a new team
    seen.append(session_version(db, game.id))
    participant = f.make_participant(db, team)  # a new player
    seen.append(session_version(db, game.id))
    db.execute(
        sa.text("UPDATE participants SET team_id = NULL WHERE id = :id"), {"id": participant.id}
    )
    seen.append(session_version(db, game.id))
    event = GameEvent(
        session_id=game.id, day=1, title="Fire drill", description="d", source=EventSource.MANUAL
    )
    db.add(event)  # a new event
    seen.append(session_version(db, game.id))
    db.execute(
        sa.text("UPDATE game_events SET title = 'Fire alarm' WHERE id = :id"), {"id": event.id}
    )
    seen.append(session_version(db, game.id))
    db.execute(sa.update(GameSession).where(GameSession.id == game.id).values(current_day=2))
    seen.append(session_version(db, game.id))

    assert len(set(seen)) == len(seen)


def test_the_application_role_may_take_new_versions(db: Session) -> None:
    team = f.make_team(db)
    card = f.make_card(db, team, 104, 100)
    before = team_version(db, team)

    with as_role(db, "app_write"):
        f.move(db, card, "analysis", day=1, state=CardColumnState.READY)
        db.execute(
            sa.text("UPDATE game_sessions SET help_opened = 1 WHERE id = :id"),
            {"id": team.session_id},
        )

    assert team_version(db, team) > before


def test_the_version_strings_combine_the_session_and_its_teams(db: Session) -> None:
    game = f.make_session(db)
    team = f.make_team(db, game)
    other = f.make_team(db, game, "Beta")
    card = f.make_card(db, other, 104, 100)
    repo = GameRepository(db)

    f.move(db, card, "analysis", day=1, state=CardColumnState.READY)
    db.flush()

    # The sum, not the newest: a team whose change took a lower number but committed later
    # still changes it (a max would miss that change until the next one).
    total = team_version(db, team) + team_version(db, other)
    assert repo.session_version(game.id) == f"{session_version(db, game.id)}.{total}"
    assert repo.team_version(team.id) == f"{session_version(db, game.id)}.{team_version(db, team)}"


def test_a_session_without_teams_has_a_version_too(db: Session) -> None:
    game = f.make_session(db)

    assert GameRepository(db).session_version(game.id) == f"{session_version(db, game.id)}.0"
