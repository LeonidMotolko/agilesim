"""Round metrics for Retrospective 1 and the final screen (US-22), money per point (US-20)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import register_facilitator
from tests.api.test_game import Game, new_game

pytestmark = pytest.mark.db


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)


def rounds(client: TestClient, game: Game) -> list[dict]:
    response = client.get(f"/v1/sessions/{game.session_id}/rounds", headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def play_day_one(game: Game, dice: list[int]) -> None:
    """Card 6 reaches Done (value 60); card 5 is left in Development: 14 points spent."""
    dice.extend([6, 6, 6])
    for stage in ("analysis", "development", "testing"):
        game.roll(stage)
    for number in (6, 5, 4):
        game.spend(number, "analysis", 2)
    for number in (6, 5):
        game.move(number, "development")
        game.spend(number, "development", 3)
    game.move(6, "testing")
    game.spend(6, "testing", 2)
    game.move(6, "done")


def test_retrospective_one_shows_done_stuck_money_and_points(
    client: TestClient, game: Game, dice: list[int]
):
    play_day_one(game, dice)

    [round_one] = rounds(client, game)  # day 1: Round 1 is still being played
    assert (round_one["number"], round_one["complete"]) == (1, False)
    for _ in range(4):
        game.next_day()  # day 5: Round 1 is over, Round 2 begins

    first, second = rounds(client, game)
    assert (first["first_day"], first["last_day"], first["complete"]) == (1, 4, True)
    [alpha] = first["teams"]
    assert alpha["team_name"] == "Alpha"
    assert (alpha["done_cards"], alpha["money_earned"], alpha["stuck_cards"]) == (1, 60, 1)
    assert alpha["points_spent"] == 14
    assert alpha["roi"] == round(60 / 14, 2)
    assert (second["number"], second["complete"]) == (2, False)
    assert second["teams"][0]["done_cards"] == 0
    assert second["teams"][0]["roi"] is None  # no point spent yet


def test_the_final_screen_shows_both_rounds_side_by_side(
    client: TestClient, game: Game, dice: list[int]
):
    play_day_one(game, dice)
    for _ in range(4):
        game.next_day()
    dice.append(2)
    game.roll("testing")
    game.move(5, "testing")
    game.spend(5, "testing", 2)
    game.move(5, "done")  # card 5 is finished in Round 2
    for _ in range(4):
        game.next_day()  # day 8 closed: the game is over

    first, second = rounds(client, game)

    assert (first["complete"], second["complete"]) == (True, True)
    one, two = first["teams"][0], second["teams"][0]
    # Round 1 keeps its figures: card 5 was still stuck in Development at the end of day 4.
    assert (one["done_cards"], one["money_earned"], one["stuck_cards"]) == (1, 60, 1)
    assert (two["done_cards"], two["money_earned"], two["stuck_cards"]) == (1, 50, 0)
    assert (two["points_spent"], two["roi"]) == (2, 25.0)


def test_results_show_money_per_point(client: TestClient, game: Game, dice: list[int]):
    play_day_one(game, dice)

    response = client.get(f"/v1/sessions/{game.session_id}/results", headers=game.facilitator)

    [alpha] = response.json()
    assert (alpha["money_earned"], alpha["points_spent"], alpha["roi"]) == (60, 14, 4.29)


def test_rounds_are_for_the_facilitator_of_the_session(client: TestClient, game: Game):
    url = f"/v1/sessions/{game.session_id}/rounds"
    other = register_facilitator(client, "rounds@x.com")

    assert client.get(url, headers=other).status_code == 403
    assert client.get(url, headers=game.player).status_code == 403
