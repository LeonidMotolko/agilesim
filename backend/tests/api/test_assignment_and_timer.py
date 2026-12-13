"""The facilitator assigns participants to teams (US-03) and runs the game timer (Q14, 0018)."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agilesim.db.models import GameSession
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


def set_timer(game: Game, minutes: int, headers: dict[str, str] | None = None):
    url = f"/v1/sessions/{game.session_id}/timer"
    return game.client.post(url, json={"minutes": minutes}, headers=headers or game.facilitator)


def test_the_game_timer_counts_down_for_everybody_and_stops_with_the_game(game: Game):
    started = set_timer(game, 5)
    assert started.status_code == 200
    assert 295 <= started.json()["timer_seconds_left"] <= 300
    assert started.json()["timer_minutes"] == 5
    assert 295 <= game.board()["timer_seconds_left"] <= 300  # the players see it too

    stopped = set_timer(game, 0)
    assert (stopped.json()["timer_seconds_left"], stopped.json()["timer_minutes"]) == (None, None)
    set_timer(game, 10)
    # Every team has its own day (0017): a team's new day does not stop the game timer.
    assert game.next_day().json()["timer_seconds_left"] > 0
    finish = f"/v1/sessions/{game.session_id}/finish"
    ended = game.client.post(finish, headers=game.facilitator)
    assert ended.json()["timer_seconds_left"] is None
    assert ended.json()["timer_minutes"] == 10  # the length stays for the record
    too_long = set_timer(game, 241)
    assert too_long.status_code == 422  # the schema refuses it before the game state
    assert set_timer(game, 5, headers=game.player).status_code == 403


def test_a_game_timer_set_in_the_lobby_starts_with_the_game(client: TestClient, db: Session):
    game = new_game(client, db, start=False)

    waiting = set_timer(game, 90)

    assert waiting.status_code == 200, waiting.text
    # Only the length is kept in the lobby: nothing counts down before the start.
    assert (waiting.json()["timer_seconds_left"], waiting.json()["timer_minutes"]) == (None, 90)
    started = client.post(f"/v1/sessions/{game.session_id}/start", headers=game.facilitator)
    assert started.status_code == 200, started.text
    assert 90 * 60 - 5 <= started.json()["timer_seconds_left"] <= 90 * 60
    assert started.json()["timer_minutes"] == 90
    assert 90 * 60 - 5 <= game.board()["timer_seconds_left"] <= 90 * 60


def test_a_game_timer_stopped_in_the_lobby_does_not_start(client: TestClient, db: Session):
    game = new_game(client, db, start=False)
    set_timer(game, 30)

    stopped = set_timer(game, 0)
    started = client.post(f"/v1/sessions/{game.session_id}/start", headers=game.facilitator)

    assert stopped.json()["timer_minutes"] is None
    assert started.json()["timer_seconds_left"] is None
    assert game.board()["timer_seconds_left"] is None


def test_a_game_timer_set_during_the_game_starts_now_and_may_last_four_hours(game: Game):
    response = set_timer(game, 240)

    assert response.status_code == 200, response.text
    assert 240 * 60 - 5 <= response.json()["timer_seconds_left"] <= 240 * 60
    assert response.json()["timer_minutes"] == 240


def test_closing_a_team_day_never_touches_the_game_timer(db: Session, game: Game):
    set_timer(game, 20)
    session = db.get(GameSession, uuid.UUID(game.session_id))
    assert session is not None
    ends_at = session.timer_ends_at

    assert game.close_day(force=True, headers=game.facilitator).status_code == 200
    db.refresh(session)

    assert ends_at is not None
    assert session.timer_ends_at == ends_at
    assert session.timer_minutes == 20


def test_a_finished_game_takes_no_timer(game: Game):
    game.client.post(f"/v1/sessions/{game.session_id}/finish", headers=game.facilitator)

    refused = set_timer(game, 5)

    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == "The game is over"


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)
