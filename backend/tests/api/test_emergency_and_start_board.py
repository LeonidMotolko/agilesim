"""The start board (Q20) and the emergency card of day 7 with its penalty (US-13)."""

import csv
import io

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.test_events import BIG_BACKLOG, apply, event_with, go_to_day
from tests.api.test_game import EMERGENCY_NUMBER, Game, new_game, two_teams

pytestmark = pytest.mark.db

# Cards 7, 8 and 9 begin the game on the board, like ID-101 (Testing) and ID-102 (Development).
START_BOARD = {
    7: ("testing", "in_progress"),
    8: ("development", "in_progress"),
    9: ("analysis", "ready"),
}
NO_DEVELOPMENT_WORK = {8: {"analysis": 2, "testing": 2}}


@pytest.fixture
def start_game(client: TestClient, db: Session) -> Game:
    return new_game(client, db, cards=9, start_board=START_BOARD, squares=NO_DEVELOPMENT_WORK)


# --------------------------------------------------------------------------- the start board


def test_cards_of_the_start_board_begin_in_their_column(start_game: Game):
    cards = {c["number"]: c for c in start_game.board()["cards"]}

    testing = cards[7]
    assert (testing["stage"], testing["state"]) == ("testing", "in_progress")
    # No work is left in the columns before the start column.
    assert testing["squares_left"] == {"analysis": 0, "development": 0, "testing": 2}
    # Card 8 has no Development work, so it starts as ready.
    assert (cards[8]["stage"], cards[8]["state"]) == ("development", "ready")
    assert (cards[9]["stage"], cards[9]["state"]) == ("analysis", "ready")
    assert cards[9]["squares_left"]["analysis"] == 2  # the start column keeps its work


def test_the_day_one_pull_takes_the_five_best_cards_of_the_backlog_only(start_game: Game):
    stages = {c["number"]: c["stage"] for c in start_game.board()["cards"]}

    # 7, 8 and 9 are the most valuable cards, but they are already on the board.
    assert [stages[n] for n in (2, 3, 4, 5, 6)] == ["analysis"] * 5
    assert stages[1] == "backlog"


def test_the_start_board_is_logged_as_moves_of_the_game_on_day_one(db: Session, start_game: Game):
    assert db.scalar(sa.text("SELECT count(*) FROM card_movements")) == 8  # 3 placed, 5 pulled

    export = start_game.client.get(
        f"/v1/sessions/{start_game.session_id}/export.csv", headers=start_game.facilitator
    )

    rows = list(csv.DictReader(io.StringIO(export.content.decode("utf-8-sig"))))
    [placed] = [row for row in rows if row["card"] == "ID-7"]
    assert (placed["from"], placed["to"], placed["by"]) == (
        "Backlog",
        "Testing in progress",
        "system",
    )
    assert placed["day"] == "1"


def test_lead_time_of_a_start_card_counts_from_day_one(start_game: Game, dice: list[int]):
    start_game.next_day()
    start_game.dismiss_events()  # day 2
    dice.append(6)
    start_game.roll("testing")
    start_game.spend(7, "testing", 2)

    done = start_game.move(7, "done")

    assert done.status_code == 200, done.text
    flow = start_game.client.get(
        f"/v1/teams/{start_game.team_id}/flow", headers=start_game.player
    ).json()
    card = next(c for c in flow if c["card_number"] == 7)
    assert (card["pulled_day"], card["done_day"], card["lead_time_days"]) == (1, 2, 1)


def test_the_start_needs_five_cards_in_the_backlog(client: TestClient, db: Session):
    on_board = {5: ("testing", "in_progress"), 6: ("development", "in_progress")}
    game = new_game(client, db, start=False, cards=6, start_board=on_board)  # 4 wait

    refused = client.post(f"/v1/sessions/{game.session_id}/start", headers=game.facilitator)

    assert refused.status_code == 422
    assert "at least 5 backlog cards" in refused.json()["error"]["message"]


# --------------------------------------------------------------------------- the emergency card


@pytest.fixture
def day_seven(client: TestClient, db: Session) -> Game:
    game = new_game(client, db, cards=BIG_BACKLOG, emergency=True)
    go_to_day(game, 7)
    return game


def test_the_critical_bug_is_decided_before_the_dice_are_rolled(
    client: TestClient, day_seven: Game
):
    assert day_seven.board()["event_waiting"] is True
    assert day_seven.roll("analysis").status_code == 409

    applied = apply(client, day_seven, event_with(client, day_seven, "emergency_card"))
    assert applied.status_code == 200, applied.text
    board = day_seven.board()

    assert (board["event_waiting"], board["emergency_open"]) == (False, True)


def test_all_dice_go_to_the_emergency_card_until_it_is_done(
    client: TestClient, day_seven: Game, dice: list[int]
):
    apply(client, day_seven, event_with(client, day_seven, "emergency_card"))
    dice.extend([6, 6, 6])
    for stage in ("analysis", "development", "testing"):
        day_seven.roll(stage)

    refused = day_seven.spend(9, "analysis", 2)
    assert refused.status_code == 422
    assert refused.json()["error"]["message"] == "All dice go to the emergency card"

    # The card entered Analysis as ready (no Analysis work): it moves on at once.
    assert day_seven.move(EMERGENCY_NUMBER, "development").status_code == 200
    helped = day_seven.spend(EMERGENCY_NUMBER, "analysis", 2, help=True)
    assert helped.status_code == 200, helped.text
    assert helped.json()["card"]["squares_left"]["development"] == 2
    assert day_seven.spend(EMERGENCY_NUMBER, "development", 2).status_code == 200
    assert day_seven.move(EMERGENCY_NUMBER, "testing").status_code == 200
    assert day_seven.spend(EMERGENCY_NUMBER, "testing", 2).status_code == 200
    assert day_seven.move(EMERGENCY_NUMBER, "done").status_code == 200

    assert day_seven.board()["emergency_open"] is False
    freed = day_seven.spend(9, "analysis", 2)  # 4 Analysis points were left
    assert freed.status_code == 200, freed.text


def finish_card_six_on_day_one(game: Game, dice: list[int]) -> None:
    dice.extend([6, 6, 6])
    for stage in ("analysis", "development", "testing"):
        game.roll(stage)
    game.spend(6, "analysis", 2)
    game.move(6, "development")
    game.spend(6, "development", 3)
    game.move(6, "testing")
    game.spend(6, "testing", 2)
    assert game.move(6, "done").status_code == 200


def fix_the_emergency(game: Game, dice: list[int]) -> None:
    dice.extend([6, 6])
    game.roll("development")
    game.roll("testing")
    game.move(EMERGENCY_NUMBER, "development")
    game.spend(EMERGENCY_NUMBER, "development", 3)
    game.move(EMERGENCY_NUMBER, "testing")
    game.spend(EMERGENCY_NUMBER, "testing", 2)
    assert game.move(EMERGENCY_NUMBER, "done").status_code == 200


def results(client: TestClient, game: Game) -> list[dict]:
    response = client.get(f"/v1/sessions/{game.session_id}/results", headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def test_an_emergency_left_open_after_the_game_costs_the_penalty(
    client: TestClient, db: Session, dice: list[int]
):
    alpha, beta = two_teams(client, db, emergency=True, settings={"emergency_penalty": 100})
    finish_card_six_on_day_one(alpha, dice)  # Alpha earns 60
    go_to_day(alpha, 7)
    apply(client, alpha, event_with(client, alpha, "emergency_card"))
    fix_the_emergency(beta, dice)  # Beta fixes the bug, Alpha leaves it open

    during = {row["team_name"]: row for row in results(client, alpha)}
    assert during["Alpha"]["emergency_unresolved"] is False  # only after the last day
    assert (during["Alpha"]["money_earned"], during["Alpha"]["money_rank"]) == (60, 1)

    alpha.next_day()  # day 8
    assert alpha.next_day().json()["status"] == "finished"
    first, second = results(client, alpha)

    assert first["team_name"] == "Beta"  # ranked again by the money after the penalty
    assert (first["money_earned"], first["money_rank"], first["penalty"]) == (0, 1, 0)
    assert first["emergency_unresolved"] is False
    assert second["team_name"] == "Alpha"
    assert second["emergency_unresolved"] is True
    assert (second["money_earned"], second["penalty"], second["money_rank"]) == (-40, 100, 2)


def test_without_a_penalty_an_open_emergency_is_only_reported(client: TestClient, db: Session):
    game = new_game(client, db, cards=BIG_BACKLOG, emergency=True)
    go_to_day(game, 7)
    apply(client, game, event_with(client, game, "emergency_card"))
    game.next_day()
    game.next_day()  # the game is over

    [row] = results(client, game)

    assert (row["emergency_unresolved"], row["penalty"], row["money_earned"]) == (True, 0, 0)
