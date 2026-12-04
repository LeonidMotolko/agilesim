"""Pause of the game and manual corrections by the facilitator (US-06)."""

import csv
import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import register_facilitator
from tests.api.test_game import Game, new_game

pytestmark = pytest.mark.db


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)


def pause(game: Game, paused: bool = True):
    return game.client.post(
        f"/v1/sessions/{game.session_id}/pause", json={"paused": paused}, headers=game.facilitator
    )


def correct(game: Game, number: int, body: dict, headers: dict[str, str] | None = None):
    url = f"/v1/teams/{game.team_id}/cards/{game.card(number)['id']}/correct"
    return game.client.post(url, json=body, headers=headers or game.facilitator)


def test_a_paused_game_refuses_moves_rolls_and_spends(game: Game, dice: list[int]):
    paused = pause(game)
    assert paused.status_code == 200
    assert paused.json()["paused"] is True
    assert game.board()["paused"] is True  # the players see it

    for response in (
        game.roll("analysis"),
        game.spend(6, "analysis", 1),
        game.move(6, "development"),
    ):
        assert response.status_code == 409
        assert response.json()["error"]["message"] == "Game paused"

    assert pause(game, paused=False).json()["paused"] is False
    dice.append(4)
    assert game.roll("analysis").status_code == 200


def test_only_the_facilitator_pauses_a_running_game(client: TestClient, db: Session):
    lobby = new_game(client, db, start=False)
    url = f"/v1/sessions/{lobby.session_id}/pause"

    assert client.post(url, json={"paused": True}, headers=lobby.facilitator).status_code == 409
    assert client.post(url, json={"paused": True}, headers=lobby.player).status_code == 403


def test_a_correction_is_logged_as_manual_with_the_comment(game: Game):
    pause(game)  # corrections are allowed while the players wait

    corrected = correct(
        game, 6, {"to_stage": "testing", "to_state": "in_progress", "comment": "wrong drop"}
    )

    assert corrected.status_code == 200, corrected.text
    assert (corrected.json()["stage"], corrected.json()["state"]) == ("testing", "in_progress")
    assert game.card(6)["stage"] == "testing"
    export = game.client.get(f"/v1/sessions/{game.session_id}/export.csv", headers=game.facilitator)
    rows = list(csv.DictReader(io.StringIO(export.content.decode("utf-8-sig"))))
    last = [row for row in rows if row["card"] == "ID-6"][-1]
    assert (last["from"], last["to"]) == ("Analysis in progress", "Testing in progress")
    assert (last["by"], last["manual"], last["comment"]) == ("facilitator", "yes", "wrong drop")


def test_a_correction_needs_a_state_a_change_and_a_comment(game: Game):
    no_state = correct(game, 6, {"to_stage": "development", "comment": "fix"})
    same = correct(game, 6, {"to_stage": "analysis", "to_state": "in_progress", "comment": "x"})
    blank = correct(game, 6, {"to_stage": "backlog", "comment": "   "})
    done = correct(game, 6, {"to_stage": "done", "comment": "finished at the table"})

    assert no_state.status_code == 422
    assert "in progress or ready" in no_state.json()["error"]["message"]
    assert same.status_code == 422
    assert blank.status_code == 422
    assert done.status_code == 200
    assert (done.json()["stage"], done.json()["state"]) == ("done", None)


def test_only_the_facilitator_of_the_session_corrects(client: TestClient, game: Game):
    other = register_facilitator(client, "correct@x.com")
    body = {"to_stage": "backlog", "comment": "wrong drop"}

    assert correct(game, 6, body, headers=other).status_code == 403
    assert correct(game, 6, body, headers=game.player).status_code == 403
