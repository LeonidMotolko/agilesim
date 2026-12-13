"""The facilitator assigns participants to teams (US-03) and runs the day timer (Q14)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import (
    auth_header,
    create_session,
    create_team,
    join,
    register_facilitator,
)
from tests.api.test_game import Game, new_game

pytestmark = pytest.mark.db


def join_code(client: TestClient, game: Game) -> str:
    url = f"/v1/sessions/{game.session_id}"
    return client.get(url, headers=game.facilitator).json()["join_code"]


def assign(client: TestClient, game: Game, participant_id: str, team_id: str | None):
    url = f"/v1/sessions/{game.session_id}/participants/{participant_id}/team"
    return client.put(url, json={"team_id": team_id}, headers=game.facilitator)


def test_the_start_waits_until_every_participant_has_a_team(client: TestClient, db: Session):
    game = new_game(client, db, start=False)
    code = join_code(client, game)
    boris = join(client, code, "Boris")
    clara = join(client, code, "Clara")
    start_url = f"/v1/sessions/{game.session_id}/start"

    refused = client.post(start_url, headers=game.facilitator)
    assert refused.status_code == 422
    assert refused.json()["error"]["message"] == "2 participants have no team"

    listed = client.get(f"/v1/sessions/{game.session_id}/participants", headers=game.facilitator)
    assert {p["display_name"]: p["team_id"] for p in listed.json()} == {
        "Anna": game.team_id,
        "Boris": None,
        "Clara": None,
    }
    assert assign(client, game, boris["participant"]["id"], game.team_id).status_code == 200
    assert client.post(start_url, headers=game.facilitator).json()["error"]["message"] == (
        "1 participant has no team"
    )
    assert assign(client, game, clara["participant"]["id"], game.team_id).status_code == 200

    assert client.post(start_url, headers=game.facilitator).status_code == 200


def test_a_player_learns_the_team_the_facilitator_chose(client: TestClient, db: Session):
    game = new_game(client, db, start=False)
    beta = create_team(client, game.facilitator, game.session_id, "Beta")
    boris = join(client, join_code(client, game), "Boris")
    headers = auth_header(boris["access_token"])

    assert client.get("/v1/participants/me", headers=headers).json()["team_id"] is None
    assign(client, game, boris["participant"]["id"], beta["id"])
    assert client.get("/v1/participants/me", headers=headers).json()["team_id"] == beta["id"]
    moved = assign(client, game, boris["participant"]["id"], game.team_id)  # a change of mind
    assert moved.json()["team_id"] == game.team_id


def test_only_the_facilitator_assigns_and_only_teams_of_the_session(
    client: TestClient, db: Session
):
    game = new_game(client, db, start=False)
    boris = join(client, join_code(client, game), "Boris")
    other = register_facilitator(client, "assign@x.com")
    foreign_session = create_session(client, other, "Foreign")
    foreign_team = create_team(client, other, foreign_session["id"], "Gamma")
    url = f"/v1/sessions/{game.session_id}/participants/{boris['participant']['id']}/team"

    assert client.put(url, json={"team_id": game.team_id}, headers=other).status_code == 403
    assert client.put(url, json={"team_id": game.team_id}, headers=game.player).status_code == 403
    assert assign(client, game, boris["participant"]["id"], foreign_team["id"]).status_code == 404
    assert client.get("/v1/participants/me", headers=game.facilitator).status_code == 403


def test_while_the_game_runs_only_a_player_without_a_team_gets_one(client: TestClient, db: Session):
    game = new_game(client, db, start=False)
    beta = create_team(client, game.facilitator, game.session_id, "Beta")
    started = client.post(f"/v1/sessions/{game.session_id}/start", headers=game.facilitator)
    assert started.status_code == 200, started.text
    late = join(client, join_code(client, game), "Boris")  # joins during the game
    anna = client.get("/v1/participants/me", headers=game.player).json()

    placed = assign(client, game, late["participant"]["id"], beta["id"])
    moved = assign(client, game, anna["id"], beta["id"])
    taken_out = assign(client, game, anna["id"], None)
    same_team = assign(client, game, anna["id"], game.team_id)

    assert placed.status_code == 200, placed.text
    assert placed.json()["team_id"] == beta["id"]
    for refused in (moved, taken_out):
        assert refused.status_code == 409
        assert refused.json()["error"]["message"] == "Players change teams only in the lobby"
    assert same_team.status_code == 200  # nothing changes
    me = client.get("/v1/participants/me", headers=game.player).json()
    assert me["team_id"] == game.team_id


def test_the_day_timer_counts_down_for_everybody_and_stops_with_the_game(game: Game):
    url = f"/v1/sessions/{game.session_id}/timer"

    started = game.client.post(url, json={"minutes": 5}, headers=game.facilitator)
    assert started.status_code == 200
    assert 295 <= started.json()["timer_seconds_left"] <= 300
    assert 295 <= game.board()["timer_seconds_left"] <= 300  # the players see it too

    stopped = game.client.post(url, json={"minutes": 0}, headers=game.facilitator)
    assert stopped.json()["timer_seconds_left"] is None
    game.client.post(url, json={"minutes": 10}, headers=game.facilitator)
    # Every team has its own day (0017): a team's new day does not stop the session's timer.
    assert game.next_day().json()["timer_seconds_left"] > 0
    finish = f"/v1/sessions/{game.session_id}/finish"
    ended = game.client.post(finish, headers=game.facilitator)
    assert ended.json()["timer_seconds_left"] is None
    too_long = game.client.post(url, json={"minutes": 61}, headers=game.facilitator)
    assert too_long.status_code == 422  # the schema refuses it before the game state
    assert game.client.post(url, json={"minutes": 5}, headers=game.player).status_code == 403


def test_the_timer_runs_only_in_a_running_game(client: TestClient, db: Session):
    game = new_game(client, db, start=False)

    response = client.post(
        f"/v1/sessions/{game.session_id}/timer", json={"minutes": 5}, headers=game.facilitator
    )

    assert response.status_code == 409


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)
