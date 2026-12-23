"""Round metrics for Retrospective 1 and the final screen (US-22), money per point (US-20)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import register_facilitator
from tests.api.test_game import Game, new_game, roll_all, two_teams

pytestmark = pytest.mark.db


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)


def rounds(client: TestClient, game: Game) -> list[dict]:
    response = client.get(f"/v1/sessions/{game.session_id}/rounds", headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def play_first_days(game: Game, dice: list[int]) -> None:
    """One stage a day: card 6 reaches Done on day 4 (value 60), card 5 waits ready in
    Development, card 4 ready in Analysis: 14 points spent. The team is on day 4."""
    roll_all(game, dice)
    for number in (6, 5, 4):
        game.spend(number, "analysis", 2)
    assert game.close_day().status_code == 200
    for number in (6, 5):
        game.move(number, "development")
    roll_all(game, dice)
    for number in (6, 5):
        game.spend(number, "development", 3)
    assert game.close_day().status_code == 200
    game.move(6, "testing")
    roll_all(game, dice)
    game.spend(6, "testing", 2)
    assert game.close_day().status_code == 200
    assert game.move(6, "done").status_code == 200


def test_without_wip_limits_the_game_is_one_round(client: TestClient, game: Game, dice: list[int]):
    play_first_days(game, dice)

    [round_one] = rounds(client, game)

    assert (round_one["number"], round_one["first_day"], round_one["last_day"]) == (1, 1, 8)
    assert round_one["complete"] is False
    [alpha] = round_one["teams"]
    assert (alpha["done_cards"], alpha["money_earned"], alpha["points_spent"]) == (1, 60, 14)


def test_retrospective_one_shows_done_stuck_money_and_points(
    client: TestClient, game: Game, dice: list[int]
):
    play_first_days(game, dice)
    game.next_day()  # day 5
    assert game.wip_limits().status_code == 200  # Round 2 of the team starts on day 5

    first, second = rounds(client, game)
    assert (first["first_day"], first["last_day"], first["complete"]) == (1, 4, True)
    [alpha] = first["teams"]
    assert alpha["team_name"] == "Alpha"
    assert (alpha["done_cards"], alpha["money_earned"], alpha["stuck_cards"]) == (1, 60, 1)
    assert alpha["points_spent"] == 14
    assert alpha["roi"] == round(60 / 14, 2)
    assert (alpha["first_day"], alpha["last_day"], alpha["complete"]) == (1, 4, True)
    assert (second["number"], second["first_day"], second["complete"]) == (2, 5, False)
    assert second["teams"][0]["done_cards"] == 0
    assert second["teams"][0]["roi"] is None  # no point spent yet


def test_the_final_screen_shows_both_rounds_side_by_side(
    client: TestClient, game: Game, dice: list[int]
):
    play_first_days(game, dice)
    game.next_day()  # day 5
    game.wip_limits()
    assert game.move(5, "testing").status_code == 200
    dice.append(2)
    game.roll("testing")
    game.spend(5, "testing", 2)
    game.next_day()  # day 6
    assert game.move(5, "done").status_code == 200  # card 5 is finished in Round 2
    for _ in range(3):
        game.next_day()  # day 8 closed: the game is over

    first, second = rounds(client, game)

    assert (first["complete"], second["complete"]) == (True, True)
    one, two = first["teams"][0], second["teams"][0]
    # Round 1 keeps its figures: card 5 was still stuck in Development at the end of day 4.
    assert (one["done_cards"], one["money_earned"], one["stuck_cards"]) == (1, 60, 1)
    assert (two["done_cards"], two["money_earned"], two["stuck_cards"]) == (1, 50, 0)
    assert (two["points_spent"], two["roi"]) == (2, 25.0)


def test_each_team_starts_round_two_on_its_own_day(
    client: TestClient, db: Session, dice: list[int]
):
    alpha, _ = two_teams(client, db)
    for _ in range(2):
        alpha.close_day(force=True, headers=alpha.facilitator)  # Alpha: day 3, Beta: day 1
    assert alpha.wip_limits().status_code == 200

    first, second = rounds(client, alpha)

    assert [t["team_name"] for t in first["teams"]] == ["Alpha"]  # Beta had no day without
    assert (first["first_day"], first["last_day"], first["complete"]) == (1, 2, True)
    spans = {t["team_name"]: (t["first_day"], t["last_day"]) for t in second["teams"]}
    assert spans == {"Alpha": (3, 8), "Beta": (1, 8)}
    assert (second["first_day"], second["last_day"]) == (1, 8)
    teams = {t["name"]: t for t in alpha.teams()}
    assert teams["Alpha"]["current_day"] == 3


def test_results_show_money_per_point(client: TestClient, game: Game, dice: list[int]):
    play_first_days(game, dice)

    response = client.get(f"/v1/sessions/{game.session_id}/results", headers=game.facilitator)

    [alpha] = response.json()
    assert (alpha["money_earned"], alpha["points_spent"], alpha["roi"]) == (60, 14, 4.29)


def test_rounds_are_for_the_facilitator_of_the_session(client: TestClient, game: Game):
    url = f"/v1/sessions/{game.session_id}/rounds"
    other = register_facilitator(client, "rounds@x.com")

    assert client.get(url, headers=other).status_code == 403
    assert client.get(url, headers=game.player).status_code == 403
