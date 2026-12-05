"""The step bar and the help counter over the API (US-32)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import register_facilitator
from tests.api.test_game import Game, new_game

pytestmark = pytest.mark.db


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)


def step(client: TestClient, game: Game) -> dict:
    response = client.get(f"/v1/sessions/{game.session_id}/step", headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_step_follows_the_day(client: TestClient, game: Game, dice: list[int]):
    first = step(client, game)
    assert (first["code"], first["day"], first["close_allowed"]) == ("play", 1, True)
    assert first["title"] == "Day 1: pull cards, then roll the dice"
    assert first["detail"].startswith("0 of 1 teams have rolled all three dice today.")
    assert "three dice" in first["help"]

    dice.extend([3, 4, 5])
    game.roll("analysis")
    assert step(client, game)["code"] == "play"  # one die is not "rolled" (m10)
    game.roll("development")
    game.roll("testing")
    assert step(client, game)["title"] == "Close day 1"

    game.next_day()  # day 2: Marketing push waits
    waiting = step(client, game)
    assert waiting["code"] == "decide_event"
    assert waiting["title"] == "Day 2: confirm the event"
    assert waiting["close_allowed"] is False
    assert "Marketing push" in waiting["detail"]


def test_a_paused_game_says_so_first(client: TestClient, game: Game):
    game.next_day()  # an event waits too, but the pause comes first
    game.client.post(
        f"/v1/sessions/{game.session_id}/pause", json={"paused": True}, headers=game.facilitator
    )

    paused = step(client, game)

    assert (paused["code"], paused["title"], paused["close_allowed"]) == (
        "paused",
        "Game paused",
        False,
    )
    assert "stands still" in paused["help"]


def test_the_step_asks_for_the_wip_limits_in_round_two(client: TestClient, game: Game):
    for _ in range(4):
        game.next_day()

    wip = step(client, game)
    assert (wip["code"], wip["title"]) == ("switch_on_wip", "Day 5: switch on the WIP limits")
    assert wip["close_allowed"] is False  # m7: Round 2 is not played without the limits
    game.wip_limits()
    assert step(client, game)["code"] == "play"


def test_every_help_opening_is_counted(client: TestClient, game: Game):
    url = f"/v1/sessions/{game.session_id}/help"

    assert client.post(url, headers=game.facilitator).json() == {"help_opened": 1}
    assert client.post(url, headers=game.facilitator).json() == {"help_opened": 2}
    assert step(client, game)["help_opened"] == 2


def test_the_step_belongs_to_the_facilitator_of_the_session(client: TestClient, game: Game):
    other = register_facilitator(client, "steps@x.com")
    for method, path in (("GET", "step"), ("POST", "help")):
        url = f"/v1/sessions/{game.session_id}/{path}"
        assert client.request(method, url, headers=other).status_code == 403
        assert client.request(method, url, headers=game.player).status_code == 403
