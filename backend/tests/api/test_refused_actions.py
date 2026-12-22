"""Refused actions are logged with their reason (UC-02 step 4a, used for K4 in the pilot; 0021)."""

import csv
import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import register_facilitator
from tests.api.test_game import Game, new_game, two_teams

pytestmark = pytest.mark.db


def refused(game: Game) -> list[dict[str, str]]:
    url = f"/v1/sessions/{game.session_id}/refused.csv"
    response = game.client.get(url, headers=game.facilitator)
    assert response.status_code == 200, response.text
    return list(csv.DictReader(io.StringIO(response.text.removeprefix("\ufeff"))))


def moves(game: Game) -> str:
    url = f"/v1/sessions/{game.session_id}/export.csv"
    return game.client.get(url, headers=game.facilitator).text


def test_every_refused_action_is_logged_with_its_reason(
    client: TestClient, db: Session, dice: list[int]
):
    game = new_game(client, db)
    log = moves(game)
    dice.append(6)
    game.roll("analysis")

    answers = [
        game.roll("analysis"),  # the die is rolled once a day
        game.spend(6, "analysis", 3),  # the card needs 2
        game.move(6, "development"),  # its Analysis is not complete
        game.post(f"/v1/teams/{game.team_id}/refactor"),
        game.close_day(expected_day=1),
    ]
    rows = refused(game)

    assert [answer.status_code for answer in answers] == [409, 422, 422, 422, 422]
    assert [row["reason"] for row in rows] == [
        answer.json()["error"]["message"] for answer in answers
    ]
    assert [(row["action"], row["card"], row["target"]) for row in rows] == [
        ("roll", "", "analysis"),
        ("spend", "ID-6", "analysis"),
        ("move", "ID-6", "development"),
        ("refactor", "", ""),
        ("close_day", "", ""),
    ]
    assert {(row["team"], row["day"], row["by"]) for row in rows} == {("Alpha", "1", "Anna")}
    assert moves(game) == log  # the movement log holds real moves only
    assert game.card(6)["squares_left"]["analysis"] == 2


def test_an_allowed_action_and_a_player_of_another_team_are_not_logged(
    client: TestClient, db: Session, dice: list[int]
):
    alpha, beta = two_teams(client, db)
    dice.append(2)
    assert alpha.roll("analysis").status_code == 200

    intruder = client.post(
        f"/v1/teams/{alpha.team_id}/dice", json={"stage": "testing"}, headers=beta.player
    )

    assert intruder.status_code == 403
    assert refused(alpha) == []


def test_only_the_facilitator_of_the_session_reads_them(client: TestClient, db: Session):
    game = new_game(client, db)
    url = f"/v1/sessions/{game.session_id}/refused.csv"

    assert client.get(url, headers=game.player).status_code == 403
    assert client.get(url, headers=register_facilitator(client, "o@x.com")).status_code == 403
