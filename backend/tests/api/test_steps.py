"""The step bar and the help counter over the API (US-32)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import register_facilitator
from tests.api.test_game import Game, new_game, two_teams

pytestmark = pytest.mark.db


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)


def step(client: TestClient, game: Game) -> dict:
    response = client.get(f"/v1/sessions/{game.session_id}/step", headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_step_follows_each_team(client: TestClient, db: Session, dice: list[int]):
    alpha, _ = two_teams(client, db)

    first = step(client, alpha)
    dice.extend([3, 4, 5])
    for stage in ("analysis", "development", "testing"):
        alpha.roll(stage)
    alpha.spend(6, "analysis", 1)
    alpha_ready = step(client, alpha)
    alpha.close_day()  # Anna, the captain of Alpha
    moved_on = step(client, alpha)

    assert (first["code"], first["day"], first["close_allowed"]) == ("play", 1, True)
    assert first["title"] == "Teams play at their own pace"
    assert first["detail"].startswith("Alpha: day 1; Beta: day 1.")
    assert "three dice" in first["help"]
    assert alpha_ready["detail"].startswith("Alpha: day 1, ready to close; Beta: day 1.")
    assert moved_on["day"] == 2
    assert moved_on["detail"].startswith("Alpha: day 2; Beta: day 1.")


def test_the_step_is_to_close_when_every_team_can(client: TestClient, game: Game, dice: list[int]):
    dice.extend([3, 4, 5])
    for stage in ("analysis", "development", "testing"):
        game.roll(stage)
    game.spend(6, "analysis", 1)

    ready = step(client, game)

    assert (ready["code"], ready["title"]) == ("close", "Captains can close their days")


def test_a_paused_game_says_so_first(client: TestClient, game: Game):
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


def test_the_step_no_longer_asks_for_the_wip_limits(client: TestClient, game: Game):
    for _ in range(4):
        game.next_day()  # day 5: the limits are switched on whenever the facilitator wants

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
