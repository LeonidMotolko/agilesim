"""The start board (Q20) and the emergency card of the Critical bug with its penalty (US-13)."""

import csv
import io

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.test_events import BIG_BACKLOG, go_to_day
from tests.api.test_game import (
    EMERGENCY_NUMBER,
    Game,
    new_game,
    play_card_six_to_done,
    roll_all,
    two_teams,
)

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
    # Placed before day 1 began: the one-step rule does not hold them back on day 1.
    assert not any(card["entered_today"] for card in cards.values())


def test_a_start_card_takes_points_of_its_column_on_day_one(start_game: Game, dice: list[int]):
    dice.append(6)
    start_game.roll("testing")

    spent = start_game.spend(7, "testing", 2)

    assert spent.status_code == 200, spent.text
    assert spent.json()["card"]["state"] == "ready"
    assert start_game.move(7, "done").status_code == 200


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


def close_days(game: Game, days: int) -> None:
    """The facilitator closes ``days`` days of this team only."""
    for _ in range(days):
        response = game.close_day(force=True, headers=game.facilitator)
        assert response.status_code == 200, response.text


def test_the_critical_bug_comes_when_the_facilitator_triggers_it(
    client: TestClient, db: Session, dice: list[int]
):
    game = new_game(client, db, cards=BIG_BACKLOG, emergency=True)
    go_to_day(game, 3)
    dice.append(4)
    assert game.roll("analysis").status_code == 200  # nothing waits on any day

    applied = game.trigger("critical_bug")

    assert applied.status_code == 201, applied.text
    assert game.board()["emergency_open"] is True
    assert game.card(EMERGENCY_NUMBER)["entered_today"] is True


def test_all_dice_go_to_the_emergency_card_once_it_can_take_points(
    client: TestClient, db: Session, dice: list[int]
):
    game = new_game(client, db, cards=BIG_BACKLOG, emergency=True, settings={"total_days": 10})
    go_to_day(game, 7)
    game.trigger("critical_bug")
    roll_all(game, dice)

    # Day 7: the card entered Analysis today (as ready, it has no Analysis work), so it waits
    # for the next day, and the team works on its other cards meanwhile.
    on_arrival = game.spend(9, "analysis", 2)
    moving_today = game.move(EMERGENCY_NUMBER, "development")
    game.next_day()  # day 8: it moves on, and entered Development today
    roll_all(game, dice)
    moved = game.move(EMERGENCY_NUMBER, "development")
    still_free = game.spend(8, "analysis", 2)
    game.next_day()  # day 9: now it can take Development points, so every die goes to it
    roll_all(game, dice)
    refused = game.spend(7, "analysis", 2)
    helped = game.spend(EMERGENCY_NUMBER, "analysis", 2, help=True)
    worked = game.spend(EMERGENCY_NUMBER, "development", 2)
    to_testing = game.move(EMERGENCY_NUMBER, "testing")
    freed = game.spend(7, "analysis", 2)  # it entered Testing today: 4 Analysis points left

    assert on_arrival.status_code == 200, on_arrival.text
    assert moving_today.status_code == 422
    assert moving_today.json()["error"]["message"] == (
        f"ID-{EMERGENCY_NUMBER} entered Analysis today: it can move on from day 8"
    )
    assert moved.status_code == 200, moved.text
    assert still_free.status_code == 200, still_free.text
    assert refused.status_code == 422
    assert refused.json()["error"]["message"] == "All dice go to the emergency card"
    assert helped.status_code == 200, helped.text
    assert helped.json()["card"]["squares_left"]["development"] == 2
    assert worked.json()["card"]["state"] == "ready"
    assert to_testing.status_code == 200, to_testing.text
    assert freed.status_code == 200, freed.text
    game.next_day()  # day 10
    dice.append(6)
    game.roll("testing")
    assert game.spend(EMERGENCY_NUMBER, "testing", 2).status_code == 200
    assert game.move(EMERGENCY_NUMBER, "done").status_code == 200
    assert game.board()["emergency_open"] is False


def fix_the_emergency(game: Game, dice: list[int]) -> None:
    """From the day the bug arrived: Development the next day, Testing the day after, then
    Done (one step a day)."""
    close_days(game, 1)
    assert game.move(EMERGENCY_NUMBER, "development").status_code == 200
    close_days(game, 1)
    dice.append(6)
    game.roll("development")
    game.spend(EMERGENCY_NUMBER, "development", 3)
    assert game.move(EMERGENCY_NUMBER, "testing").status_code == 200
    close_days(game, 1)
    dice.append(6)
    game.roll("testing")
    game.spend(EMERGENCY_NUMBER, "testing", 2)
    assert game.move(EMERGENCY_NUMBER, "done").status_code == 200


def results(client: TestClient, game: Game) -> list[dict]:
    response = client.get(f"/v1/sessions/{game.session_id}/results", headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def test_an_emergency_left_open_after_the_last_day_costs_the_penalty(
    client: TestClient, db: Session, dice: list[int]
):
    alpha, beta = two_teams(
        client, db, emergency=True, settings={"emergency_penalty": 100, "total_days": 10}
    )
    play_card_six_to_done(alpha, dice)  # Alpha earns 60 and is on day 3
    close_days(alpha, 4)  # Alpha: day 7
    close_days(beta, 6)  # Beta: day 7
    assert alpha.trigger("critical_bug").status_code == 201  # both teams
    fix_the_emergency(beta, dice)  # Beta fixes the bug by day 10, Alpha leaves it open

    during = {row["team_name"]: row for row in results(client, alpha)}
    assert during["Alpha"]["emergency_unresolved"] is False  # only after the team's last day
    assert (during["Alpha"]["money_earned"], during["Alpha"]["money_rank"]) == (60, 1)

    close_days(alpha, 4)  # days 7 to 10: Alpha has finished
    close_days(beta, 1)  # Beta too: the game is over
    assert alpha.session()["status"] == "finished"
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
    game.trigger("critical_bug")
    game.next_day()
    game.next_day()  # the game is over

    [row] = results(client, game)

    assert (row["emergency_unresolved"], row["penalty"], row["money_earned"]) == (True, 0, 0)
