"""Session-owned card lists and team days in the database (0017): the guard trigger, the grants,
the cascade of a deleted session with its private copy, and the live-update versions."""

import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from agilesim.db.enums import EventSource
from agilesim.db.models import (
    GameEvent,
    GameEventTeam,
    GameSession,
    Scenario,
    ScenarioCard,
    ScenarioCardWork,
    Team,
)
from agilesim.services.templates import copy_scenario
from tests.db import factories as f
from tests.db.conftest import as_role, failing

pytestmark = pytest.mark.db

GUARD = "allowed only on the card list of a session in the lobby"


def session_with_copy(db: Session) -> tuple[GameSession, Scenario]:
    """A session in the lobby with its private copy of the template and one card in it."""
    template = f.startup_flow(db)
    card = ScenarioCard(scenario_id=template.id, number=104, title="Pitch", value=Decimal(100))
    db.add(card)
    db.flush()
    # A work row too, so that the guard on scenario_card_work has a row to refuse.
    analysis = f.stages(db, template)["analysis"]
    db.add(
        ScenarioCardWork(
            scenario_id=template.id, scenario_card_id=card.id, stage_id=analysis.id, squares=2
        )
    )
    db.flush()
    game = f.make_session(db)
    own = copy_scenario(db, template, owner_session_id=game.id)
    game.scenario_id = own.id
    db.flush()
    return game, own


def version(db: Session, table: str, row_id: uuid.UUID) -> int:
    db.flush()
    query = sa.text(f"SELECT state_version FROM {table} WHERE id = :id")  # noqa: S608
    return int(db.scalar(query, {"id": row_id}))


def test_shared_template_cards_are_unchangeable_for_the_application(db: Session) -> None:
    session_with_copy(db)
    template = f.startup_flow(db).id

    with as_role(db, "app_write"):
        with failing(db, DBAPIError, match=GUARD):
            db.execute(
                sa.text("UPDATE scenario_cards SET title = 'x' WHERE scenario_id = :s"),
                {"s": template},
            )
        with failing(db, DBAPIError, match=GUARD):
            db.execute(
                sa.text("DELETE FROM scenario_cards WHERE scenario_id = :s"), {"s": template}
            )
        with failing(db, DBAPIError, match=GUARD):
            db.execute(
                sa.text("UPDATE scenario_card_work SET squares = 9 WHERE scenario_id = :s"),
                {"s": template},
            )


def test_the_private_copy_is_editable_only_while_its_session_is_in_the_lobby(
    db: Session,
) -> None:
    game, own = session_with_copy(db)
    edit = sa.text("UPDATE scenario_cards SET title = 'Edited' WHERE scenario_id = :s")

    with as_role(db, "app_write"):
        db.execute(edit, {"s": own.id})
    db.execute(
        sa.text("UPDATE game_sessions SET status = 'running', started_at = now() WHERE id = :id"),
        {"id": game.id},
    )
    with as_role(db, "app_write"):
        with failing(db, DBAPIError, match=GUARD):
            db.execute(edit, {"s": own.id})
        with failing(db, DBAPIError, match=GUARD):
            db.execute(sa.text("DELETE FROM scenario_cards WHERE scenario_id = :s"), {"s": own.id})
        # A card written during the game is an INSERT: still allowed.
        db.execute(
            sa.text(
                "INSERT INTO scenario_cards (scenario_id, number, title, value, added_during_game) "
                "VALUES (:s, 120, 'Late card', 30, true)"
            ),
            {"s": own.id},
        )

    titles = db.scalars(
        sa.select(ScenarioCard.title).where(ScenarioCard.scenario_id == own.id)
    ).all()
    assert sorted(titles) == ["Edited", "Late card"]


def test_deleting_a_session_deletes_its_private_copy_but_not_the_template(db: Session) -> None:
    game, own = session_with_copy(db)
    team = f.make_team(db, game)
    participant = f.make_participant(db, team)
    team.captain_id = participant.id
    participant.captain_vote_id = participant.id
    card = f.make_card(db, team, 104, 100)  # a card of the template
    own_card = db.scalars(sa.select(ScenarioCard).where(ScenarioCard.scenario_id == own.id)).one()
    card.scenario_card_id = own_card.id
    event = GameEvent(session_id=game.id, day=1, title="Drill", description="d", source="manual")
    db.add(event)
    db.flush()
    db.add(GameEventTeam(event_id=event.id, team_id=team.id, session_id=game.id, day=1))
    db.execute(
        sa.text(
            "UPDATE game_sessions SET status = 'finished', started_at = now(), "
            "finished_at = now() WHERE id = :id"
        ),
        {"id": game.id},
    )

    with as_role(db, "app_write"):
        db.execute(sa.delete(GameSession).where(GameSession.id == game.id))

    count = "SELECT count(*) FROM {} WHERE {} = :id"
    assert db.scalar(sa.text(count.format("scenarios", "id")), {"id": own.id}) == 0
    assert db.scalar(sa.text(count.format("scenario_cards", "scenario_id")), {"id": own.id}) == 0
    assert (
        db.scalar(
            sa.text(count.format("scenario_cards", "scenario_id")), {"id": f.startup_flow(db).id}
        )
        == 1
    )


def test_a_change_of_the_card_list_gives_the_session_a_new_version(db: Session) -> None:
    game, own = session_with_copy(db)
    before = version(db, "game_sessions", game.id)

    with as_role(db, "app_write"):
        db.execute(
            sa.text("UPDATE scenario_cards SET value = 120 WHERE scenario_id = :s"),
            {"s": own.id},
        )

    assert version(db, "game_sessions", game.id) > before


def test_a_new_day_captain_or_card_gives_the_team_a_new_version(db: Session) -> None:
    team = f.make_team(db)
    participant = f.make_participant(db, team)
    seen = [version(db, "teams", team.id)]

    db.execute(sa.update(Team).where(Team.id == team.id).values(current_day=2))
    seen.append(version(db, "teams", team.id))
    db.execute(sa.update(Team).where(Team.id == team.id).values(captain_id=participant.id))
    seen.append(version(db, "teams", team.id))
    db.execute(sa.update(Team).where(Team.id == team.id).values(wip_from_day=2))
    seen.append(version(db, "teams", team.id))
    f.make_card(db, team, 104, 100)  # a new card on the board
    seen.append(version(db, "teams", team.id))
    event = GameEvent(
        session_id=team.session_id, day=2, title="Drill", description="d", source=EventSource.MANUAL
    )
    db.add(event)
    db.flush()
    db.add(GameEventTeam(event_id=event.id, team_id=team.id, session_id=team.session_id, day=2))
    seen.append(version(db, "teams", team.id))  # an event hit the team

    assert len(set(seen)) == len(seen)


def test_the_application_records_an_event_day_once_and_never_deletes_it(db: Session) -> None:
    team = f.make_team(db)
    event = GameEvent(
        session_id=team.session_id, day=1, title="Drill", description="d", source=EventSource.AI
    )
    db.add(event)
    db.flush()

    with as_role(db, "app_write"):
        db.add(GameEventTeam(event_id=event.id, team_id=team.id, session_id=team.session_id))
        db.flush()
        db.execute(sa.text("UPDATE game_event_teams SET day = 3"))
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.text("UPDATE game_event_teams SET team_id = team_id"))
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.text("DELETE FROM game_event_teams"))
