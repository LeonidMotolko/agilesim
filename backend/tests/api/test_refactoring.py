"""The technical-debt event: a team refactors, later Development rolls get +1 (US-14)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.test_events import go_to_day
from tests.api.test_game import Game, new_game, two_teams

pytestmark = pytest.mark.db


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)


def refactor(game: Game):
    return game.post(f"/v1/teams/{game.team_id}/refactor", {})


def development_die(game: Game) -> dict:
    return next(d for d in game.board()["dice"] if d["stage"] == "development")


def test_refactoring_takes_the_whole_roll_and_adds_one_to_later_rolls(
    client: TestClient, game: Game, dice: list[int]
):
    go_to_day(game, 6)
    early = refactor(game)
    assert early.status_code == 422  # the facilitator has not triggered the event yet
    assert "technical-debt event" in early.json()["error"]["message"]

    assert game.trigger("technical_debt").status_code == 201
    assert game.board()["refactoring_available"] is True
    assert refactor(game).json()["error"]["message"] == "Roll the Development die first"
    dice.append(3)
    game.roll("development")

    done = refactor(game)
    assert done.status_code == 200, done.text
    assert (done.json()["value"], done.json()["points"], done.json()["points_left"]) == (3, 0, 0)
    board = game.board()
    assert (board["refactored_on_day"], board["refactoring_available"]) == (6, False)
    assert development_die(game)["points_left"] == 0  # no card gets those points
    assert game.spend(6, "development", 1, help=True).status_code == 422
    assert refactor(game).status_code == 409  # once per team

    game.next_day()  # day 7
    dice.extend([3, 6])
    rolled = game.roll("development")
    assert (rolled.json()["value"], rolled.json()["points"]) == (3, 4)  # a 3 counts as 4
    assert development_die(game)["points_left"] == 4
    assert game.roll("analysis").json()["points"] == 6  # other dice are not changed


def test_refactoring_needs_the_whole_roll(client: TestClient, game: Game, dice: list[int]):
    go_to_day(game, 6)
    game.trigger("technical_debt")
    dice.append(6)
    game.roll("development")
    assert game.spend(6, "development", 2, help=True).status_code == 200  # help to Analysis

    refused = refactor(game)

    assert refused.status_code == 422
    assert "whole Development roll" in refused.json()["error"]["message"]


def test_a_team_that_did_not_refactor_keeps_its_rolls(
    client: TestClient, game: Game, dice: list[int]
):
    go_to_day(game, 6)
    game.trigger("technical_debt")
    game.next_day()
    dice.append(5)

    assert game.roll("development").json()["points"] == 5
    assert game.board()["refactoring_available"] is False  # the event belonged to day 6


def test_refactoring_is_refused_without_the_event(game: Game, dice: list[int]):
    go_to_day(game, 6)
    dice.append(4)
    game.roll("development")

    refused = refactor(game)

    assert refused.status_code == 422
    assert "technical-debt event" in refused.json()["error"]["message"]


def refactor_on_day_six(client: TestClient, game: Game, dice: list[int]) -> None:
    go_to_day(game, 6)
    game.trigger("technical_debt")
    dice.append(2)
    game.roll("development")
    assert refactor(game).status_code == 200
    game.next_day()  # day 7


def test_a_six_counts_as_seven_and_seven_points_can_be_spent(
    client: TestClient, game: Game, dice: list[int]
):
    refactor_on_day_six(client, game, dice)
    dice.append(6)

    rolled = game.roll("development")
    spent = game.spend(6, "development", 7, help=True)  # card 6 waits in Analysis: 7 // 2 = 3

    assert (rolled.json()["value"], rolled.json()["points"]) == (6, 7)
    assert spent.status_code == 422  # Analysis has only 2 squares left: the schema took 7
    assert spent.json()["error"]["message"] == "Analysis has only 2 squares left on this card"


def test_the_session_can_cap_the_bonus_at_six(client: TestClient, db: Session, dice: list[int]):
    game = new_game(client, db, settings={"dev_bonus_capped": True})
    refactor_on_day_six(client, game, dice)
    dice.append(6)

    rolled = game.roll("development")

    assert (rolled.json()["value"], rolled.json()["points"]) == (6, 6)
    assert development_die(game)["points_left"] == 6
    assert game.spend(6, "development", 4, help=True).json()["points_left"] == 2


def test_only_the_teams_the_event_hit_may_refactor(
    client: TestClient, db: Session, dice: list[int]
):
    alpha, beta = two_teams(client, db)
    assert alpha.trigger("technical_debt", team_ids=[beta.team_id]).status_code == 201
    dice.extend([3, 3])
    alpha.roll("development")
    beta.roll("development")

    refused = refactor(alpha)
    allowed = refactor(beta)

    assert (alpha.board()["refactoring_available"], refused.status_code) == (False, 422)
    assert allowed.status_code == 200, allowed.text
