"""Cards by the facilitator (0017): every new Startup Flow session plays on its own copy of the
template; she edits its cards in the lobby and adds cards to chosen boards during the game."""

import uuid

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agilesim.db.models import GameSession, Scenario, ScenarioCard
from tests.api.conftest import register_facilitator
from tests.api.test_game import EMERGENCY_NUMBER, SQUARES, Game, new_game, two_teams

pytestmark = pytest.mark.db

CARD = {"title": "Payment page", "value": 75, "work": {"analysis": 1, "development": 2}}


def cards_url(game: Game, suffix: str = "") -> str:
    return f"/v1/sessions/{game.session_id}/cards{suffix}"


def card_list(game: Game) -> list[dict]:
    response = game.client.get(cards_url(game), headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def add(game: Game, body: dict | None = None, headers: dict[str, str] | None = None):
    return game.client.post(cards_url(game), json=body or CARD, headers=headers or game.facilitator)


@pytest.fixture
def lobby(client: TestClient, db: Session) -> Game:
    return new_game(client, db, start=False)


# --------------------------------------------------------------------------- the private copy


def test_a_new_session_plays_on_its_own_copy_of_the_template(db: Session, lobby: Game):
    game = db.get(GameSession, uuid.UUID(lobby.session_id))
    assert game is not None
    own = db.get(Scenario, game.scenario_id)
    template = db.scalars(
        sa.select(Scenario).where(
            Scenario.code == "startup-flow", Scenario.owner_session_id.is_(None)
        )
    ).one()

    assert own is not None
    assert own.owner_session_id == game.id
    assert (own.code, own.version) == (template.code, template.version)
    numbers = [card["number"] for card in card_list(lobby)]
    assert numbers == [1, 2, 3, 4, 5, 6]
    events = db.scalar(
        sa.text("SELECT count(*) FROM scenario_events WHERE scenario_id = :id"), {"id": own.id}
    )
    assert events == 5  # the event library comes with the copy


def test_the_copy_holds_the_emergency_card(client: TestClient, db: Session):
    game = new_game(client, db, start=False, emergency=True)

    emergency = next(card for card in card_list(game) if card["is_emergency"])

    assert emergency["number"] == EMERGENCY_NUMBER
    assert emergency["work"] == {"analysis": 0, "development": 3, "testing": 2}


def test_editing_the_cards_of_one_session_changes_neither_the_template_nor_another_session(
    client: TestClient, db: Session, lobby: Game
):
    other = client.post("/v1/sessions", json={"name": "Group 2"}, headers=lobby.facilitator)
    six = next(card for card in card_list(lobby) if card["number"] == 6)

    edited = client.put(cards_url(lobby, f"/{six['id']}"), json=CARD, headers=lobby.facilitator)

    assert edited.status_code == 200, edited.text
    other_six = client.get(
        f"/v1/sessions/{other.json()['id']}/cards", headers=lobby.facilitator
    ).json()[5]
    assert (other_six["title"], other_six["value"]) == ("Card 6", 60.0)
    template_titles = db.scalars(
        sa.select(ScenarioCard.title)
        .join(Scenario, Scenario.id == ScenarioCard.scenario_id)
        .where(Scenario.owner_session_id.is_(None), ScenarioCard.number == 6)
    ).all()
    assert template_titles == ["Card 6"]


# --------------------------------------------------------------------------- the lobby


def test_the_facilitator_adds_edits_and_removes_cards_in_the_lobby(lobby: Game):
    added = add(lobby)
    card_id = added.json()["id"]
    edited = lobby.client.put(
        cards_url(lobby, f"/{card_id}"),
        json={"title": "Checkout", "value": 90.5, "work": {"testing": 4}},
        headers=lobby.facilitator,
    )
    listed = card_list(lobby)
    removed = lobby.client.delete(cards_url(lobby, f"/{card_id}"), headers=lobby.facilitator)

    assert added.status_code == 201, added.text
    assert added.json() == {
        "id": card_id,
        "number": 101,
        "title": "Payment page",
        "value": 75.0,
        "work": {"analysis": 1, "development": 2, "testing": 0},
        "is_emergency": False,
        "added_during_game": False,
    }
    assert edited.status_code == 200, edited.text
    assert (edited.json()["title"], edited.json()["value"]) == ("Checkout", 90.5)
    assert edited.json()["work"] == {"analysis": 0, "development": 0, "testing": 4}
    assert [card["number"] for card in listed] == [1, 2, 3, 4, 5, 6, 101]
    assert removed.status_code == 204
    assert [card["number"] for card in card_list(lobby)] == [1, 2, 3, 4, 5, 6]


def test_numbers_continue_after_the_highest_card_and_skip_the_emergency_card(
    client: TestClient, db: Session
):
    game = new_game(client, db, start=False, emergency=True)  # cards 1..6 and the emergency 99

    first = add(game).json()["number"]
    second = add(game).json()["number"]

    assert (first, second) == (101, 102)


def test_accepted_ai_cards_are_saved_together_in_the_lobby(lobby: Game):
    body = {"cards": [CARD, {**CARD, "title": "Refunds", "value": 40}]}

    saved = lobby.client.post(cards_url(lobby, "/bulk"), json=body, headers=lobby.facilitator)
    too_many = lobby.client.post(
        cards_url(lobby, "/bulk"), json={"cards": [CARD] * 51}, headers=lobby.facilitator
    )

    assert saved.status_code == 201, saved.text
    assert [(c["number"], c["title"]) for c in saved.json()] == [
        (101, "Payment page"),
        (102, "Refunds"),
    ]
    assert too_many.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {**CARD, "title": ""},
        {**CARD, "title": "   "},
        {**CARD, "title": "x" * 121},
        {**CARD, "title": "Bad\x00"},
        {**CARD, "value": -1},
        {**CARD, "value": 1001},
        {**CARD, "work": {"analysis": 13}},
        {**CARD, "work": {"analysis": -1}},
        {**CARD, "work": {"analysis": 0, "development": 0, "testing": 0}},
    ],
    ids=[
        "empty-title",
        "blank-title",
        "long-title",
        "nul-title",
        "negative-value",
        "too-much",
        "too-much-work",
        "negative-work",
        "no-work",
    ],
)
def test_an_invalid_card_is_refused(lobby: Game, body: dict):
    response = add(lobby, body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_only_the_facilitator_of_the_session_sees_and_writes_the_cards(
    client: TestClient, lobby: Game
):
    other = register_facilitator(client, "cards@x.com")

    assert client.get(cards_url(lobby), headers=other).status_code == 403
    assert client.get(cards_url(lobby), headers=lobby.player).status_code == 403
    assert add(lobby, headers=other).status_code == 403
    assert add(lobby, headers=lobby.player).status_code == 403


def test_the_emergency_card_cannot_be_removed(client: TestClient, db: Session):
    game = new_game(client, db, start=False, emergency=True)
    emergency = next(card for card in card_list(game) if card["is_emergency"])

    refused = client.delete(cards_url(game, f"/{emergency['id']}"), headers=game.facilitator)

    assert refused.status_code == 409


def test_all_cards_are_removed_at_once_and_the_game_waits_for_new_ones(
    client: TestClient, db: Session
):
    game = new_game(client, db, start=False, emergency=True)
    template_cards = db.scalar(sa.select(sa.func.count()).select_from(ScenarioCard)) or 0

    removed = client.delete(cards_url(game), headers=game.facilitator)
    start = f"/v1/sessions/{game.session_id}/start"
    refused = client.post(start, headers=game.facilitator)

    assert removed.status_code == 204, removed.text
    # Only the emergency card of the Critical bug event stays, and the template keeps its cards.
    assert [card["is_emergency"] for card in card_list(game)] == [True]
    db.expire_all()
    left = db.scalar(sa.select(sa.func.count()).select_from(ScenarioCard))
    assert left == template_cards - 6
    assert refused.status_code == 422
    assert "at least 5 backlog cards" in refused.json()["error"]["message"]
    cards = [{**CARD, "title": f"New {number}"} for number in range(5)]
    added = client.post(cards_url(game, "/bulk"), json={"cards": cards}, headers=game.facilitator)
    assert [card["number"] for card in added.json()] == [101, 102, 103, 104, 105]
    assert client.post(start, headers=game.facilitator).status_code == 200


def test_all_cards_are_removed_only_in_the_lobby_and_by_the_facilitator(
    client: TestClient, db: Session
):
    game = new_game(client, db)
    other = register_facilitator(client, "other@x.com")

    assert client.delete(cards_url(game), headers=game.facilitator).status_code == 409
    assert client.delete(cards_url(game), headers=other).status_code == 403
    assert len(card_list(game)) == 6


def test_a_card_of_another_session_is_not_found(client: TestClient, lobby: Game):
    created = client.post("/v1/sessions", json={"name": "Group 2"}, headers=lobby.facilitator)
    foreign = client.get(
        f"/v1/sessions/{created.json()['id']}/cards", headers=lobby.facilitator
    ).json()[0]

    response = client.put(
        cards_url(lobby, f"/{foreign['id']}"), json=CARD, headers=lobby.facilitator
    )

    assert response.status_code == 404


def test_cards_added_in_the_lobby_are_dealt_at_the_start(client: TestClient, lobby: Game):
    add(lobby, {**CARD, "value": 500})  # the most valuable card: pulled on day 1

    client.post(f"/v1/sessions/{lobby.session_id}/start", headers=lobby.facilitator)

    card = lobby.card(101)
    assert (card["stage"], card["state"], card["entered_today"]) == (
        "analysis",
        "in_progress",
        False,
    )
    assert card["squares_left"] == {"analysis": 1, "development": 2}


# --------------------------------------------------------------------------- during the game


def test_during_the_game_cards_can_only_be_added(client: TestClient, db: Session):
    game = new_game(client, db)
    six = next(card for card in card_list(game) if card["number"] == 6)

    edited = client.put(cards_url(game, f"/{six['id']}"), json=CARD, headers=game.facilitator)
    removed = client.delete(cards_url(game, f"/{six['id']}"), headers=game.facilitator)
    bulk = client.post(cards_url(game, "/bulk"), json={"cards": [CARD]}, headers=game.facilitator)

    assert edited.status_code == 409
    assert edited.json()["error"]["message"] == "Cards can be changed or removed only in the lobby"
    assert removed.status_code == 409
    assert bulk.status_code == 409


def test_a_card_added_during_the_game_appears_on_every_board_in_the_backlog(
    client: TestClient, db: Session
):
    alpha, beta = two_teams(client, db)

    added = add(alpha)

    assert added.status_code == 201, added.text
    assert added.json()["added_during_game"] is True
    for team in (alpha, beta):
        card = team.card(101)
        assert (card["stage"], card["state"], card["entered_today"]) == ("backlog", None, False)
    assert alpha.move(101, "analysis").status_code == 200  # it can be pulled at once


def test_a_card_added_into_analysis_can_be_worked_on_at_once_on_the_chosen_board(
    client: TestClient, db: Session, dice: list[int]
):
    alpha, beta = two_teams(client, db)

    added = add(alpha, {**CARD, "team_ids": [beta.team_id], "column": "analysis"})
    dice.append(6)
    beta.roll("analysis")
    worked = beta.spend(101, "analysis", 1)

    assert added.status_code == 201, added.text
    assert all(card["number"] != 101 for card in alpha.board()["cards"])
    assert worked.status_code == 200, worked.text
    assert worked.json()["card"]["entered_today"] is True
    assert worked.json()["card"]["finished_today"] is True


def test_a_card_for_a_finished_team_or_an_unknown_team_is_refused(client: TestClient, db: Session):
    alpha, beta = two_teams(client, db, settings={"total_days": 1})
    alpha.close_day(expected_day=1, force=True, headers=alpha.facilitator)  # Alpha finished

    finished = add(alpha, {**CARD, "team_ids": [alpha.team_id]})
    unknown = add(alpha, {**CARD, "team_ids": [str(uuid.uuid4())]})
    default = add(alpha)

    assert finished.status_code == 409
    assert unknown.status_code == 404
    assert default.status_code == 201
    assert any(card["number"] == 101 for card in beta.board()["cards"])
    assert all(card["number"] != 101 for card in alpha.board()["cards"])


def test_a_session_from_before_card_editing_shows_its_cards_but_cannot_change_them(
    client: TestClient, db: Session, lobby: Game
):
    template = db.scalars(
        sa.select(Scenario.id).where(
            Scenario.code == "startup-flow",
            Scenario.version == 1,
            Scenario.owner_session_id.is_(None),
        )
    ).one()
    db.execute(
        sa.update(GameSession)
        .where(GameSession.id == uuid.UUID(lobby.session_id))
        .values(scenario_id=template)
        .execution_options(synchronize_session="fetch")
    )
    db.expire_all()

    listed = card_list(lobby)
    refused = add(lobby)

    assert [card["number"] for card in listed] == [1, 2, 3, 4, 5, 6]
    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == (
        "This session was created before card editing; create a new session"
    )


def test_squares_of_the_seeded_test_cards_are_listed(lobby: Game):
    first = card_list(lobby)[0]

    assert first["work"] == SQUARES
