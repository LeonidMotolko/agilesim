"""The retrospective of a team (US-22, UC-01 step 8a; supervisor's feedback of 22 December, 0020):
it starts by itself after the day set for the session or by hand at any time, for one team only,
the team waits until the facilitator ends it, and the WIP limits never go on by themselves."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import register_facilitator
from tests.api.test_game import Game, new_game, roll_all, two_teams

pytestmark = pytest.mark.db

AFTER_DAY_ONE = {"retro_after_day": 1, "retro_minutes": 20}


def start(game: Game, headers: dict[str, str] | None = None, **body: object):
    url = f"/v1/teams/{game.team_id}/retrospective"
    return game.client.post(url, json=body, headers=headers or game.facilitator)


def end(game: Game, headers: dict[str, str] | None = None):
    url = f"/v1/teams/{game.team_id}/retrospective/end"
    return game.client.post(url, headers=headers or game.facilitator)


def retros(game: Game) -> list[dict]:
    url = f"/v1/sessions/{game.session_id}/retrospectives"
    response = game.client.get(url, headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def force_close(game: Game):
    response = game.close_day(force=True, headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def settings(game: Game, **changes: object):
    url = f"/v1/sessions/{game.session_id}/settings"
    return game.client.patch(url, json=changes, headers=game.facilitator)


def in_retro(game: Game) -> dict[str, bool]:
    return {team["name"]: team["in_retro"] for team in game.teams()}


# --------------------------------------------------------------------------- by itself


def test_a_new_session_holds_the_retrospective_after_day_4_like_the_scenario(client: TestClient):
    facilitator = register_facilitator(client, "f@x.com")

    default = client.post("/v1/sessions", json={"name": "A"}, headers=facilitator).json()
    by_hand = client.post(
        "/v1/sessions", json={"name": "B", "retro_after_day": None}, headers=facilitator
    ).json()
    scrum = client.post(
        "/v1/sessions", json={"name": "C", "template": "legoscrum"}, headers=facilitator
    ).json()

    assert (default["retro_after_day"], default["retro_minutes"]) == (4, 15)
    assert by_hand["retro_after_day"] is None
    assert scrum["retro_after_day"] is None  # a sprint has its own retrospective phase


def test_closing_the_chosen_day_stops_only_that_team(
    client: TestClient, db: Session, dice: list[int]
):
    alpha, beta = two_teams(client, db, settings=AFTER_DAY_ONE)
    roll_all(alpha, dice)
    assert alpha.spend(6, "analysis", 2).status_code == 200

    closed = alpha.close_day(expected_day=1)  # Anna, the captain

    assert closed.status_code == 200, closed.text
    retro = closed.json()["retro"]
    assert closed.json()["day"] == 2  # the next day waits behind the retrospective
    assert (retro["automatic"], retro["number"], retro["minutes"]) == (True, 1, 20)
    assert (retro["first_day"], retro["after_day"], retro["points_spent"]) == (1, 1, 2)
    assert 0 < retro["seconds_left"] <= 20 * 60
    assert in_retro(alpha) == {"Alpha": True, "Beta": False}
    assert beta.board()["retro"] is None
    dice.append(4)
    assert beta.roll("analysis").status_code == 200


def test_the_wip_limits_never_go_on_by_themselves(client: TestClient, db: Session):
    game = new_game(client, db, settings=AFTER_DAY_ONE)

    force_close(game)
    during = game.session()["wip_limits_enabled"]
    end(game)

    assert (during, game.session()["wip_limits_enabled"]) == (False, False)
    assert game.wip_limits().status_code == 200  # by hand, at any time


def test_the_last_day_ends_the_game_without_a_retrospective(client: TestClient, db: Session):
    game = new_game(client, db, settings={"total_days": 2, "retro_after_day": 2})

    force_close(game)
    force_close(game)

    assert game.session()["status"] == "finished"
    assert retros(game) == []


def test_the_facilitator_changes_the_day_during_the_game_or_switches_it_off(
    client: TestClient, db: Session
):
    game = new_game(client, db, settings=AFTER_DAY_ONE)

    moved = settings(game, retro_after_day=2, retro_minutes=10)
    first = force_close(game)["retro"]
    second = force_close(game)["retro"]
    end(game)
    off = settings(game, retro_after_day=None)
    untouched = settings(game, retro_minutes=30)
    out_of_range = settings(game, retro_after_day=31)

    assert (moved.json()["retro_after_day"], moved.json()["retro_minutes"]) == (2, 10)
    assert first is None
    assert (second["after_day"], second["minutes"]) == (2, 10)
    assert off.json()["retro_after_day"] is None
    assert (untouched.json()["retro_after_day"], untouched.json()["retro_minutes"]) == (None, 30)
    assert out_of_range.status_code == 422


# --------------------------------------------------------------------------- by hand


def test_the_facilitator_starts_one_at_any_time_with_its_length(client: TestClient, db: Session):
    alpha, beta = two_teams(client, db)

    started = start(alpha, minutes=7)
    twice = start(alpha)
    other_team = start(beta)  # the length of the session

    assert started.status_code == 201, started.text
    assert (started.json()["automatic"], started.json()["minutes"]) == (False, 7)
    assert twice.status_code == 409
    assert twice.json()["error"]["message"] == "Alpha is already in a retrospective"
    assert other_team.json()["minutes"] == 15
    assert in_retro(alpha) == {"Alpha": True, "Beta": True}


def test_no_second_one_by_itself_on_a_day_that_already_had_one(client: TestClient, db: Session):
    game = new_game(client, db, settings=AFTER_DAY_ONE)
    start(game)
    end(game)

    assert force_close(game)["retro"] is None
    assert len(retros(game)) == 1


def test_a_later_one_looks_back_on_the_days_since_the_last(client: TestClient, db: Session):
    game = new_game(client, db, settings=AFTER_DAY_ONE)
    force_close(game)
    end(game)
    force_close(game)  # day 3
    start(game)

    newest, first = retros(game)

    assert (first["number"], first["first_day"], first["after_day"]) == (1, 1, 1)
    assert first["ended_at"] is not None
    assert first["seconds_left"] is None
    assert (newest["number"], newest["first_day"], newest["after_day"]) == (2, 2, 3)
    assert newest["ended_at"] is None


@pytest.mark.parametrize("minutes", [0, 121])
def test_its_length_is_1_to_120_minutes(client: TestClient, db: Session, minutes: int):
    assert start(new_game(client, db), minutes=minutes).status_code == 422


# --------------------------------------------------------------------------- while it runs


def test_the_team_waits_until_the_facilitator_ends_it(
    client: TestClient, db: Session, dice: list[int]
):
    game = new_game(client, db)
    roll_all(game, dice)
    game.spend(6, "analysis", 2)
    start(game)

    refused = [
        game.roll("analysis"),
        game.spend(5, "analysis", 1),
        game.move(6, "development"),
    ]
    by_captain = game.close_day(expected_day=1)
    forced = game.close_day(expected_day=1, force=True, headers=game.facilitator)
    reasons = game.board()["close_day"]["reasons"]
    ended = end(game)

    assert [response.status_code for response in refused] == [409, 409, 409]
    assert "retrospective" in refused[0].json()["error"]["message"]
    assert (by_captain.status_code, forced.status_code) == (409, 409)
    assert reasons == ["Your team is in its retrospective."]
    assert ended.status_code == 200, ended.text
    assert ended.json()["ended_at"] is not None
    assert game.board()["retro"] is None
    assert game.spend(5, "analysis", 1).status_code == 200
    assert end(game).status_code == 409  # nothing to end any more


def test_the_facilitator_is_told_which_team_is_in_it(client: TestClient, db: Session):
    alpha, _ = two_teams(client, db)
    url = f"/v1/sessions/{alpha.session_id}"
    before = client.get(f"{url}/version", headers=alpha.facilitator).json()
    start(alpha)

    step = client.get(f"{url}/step", headers=alpha.facilitator).json()

    assert client.get(f"{url}/version", headers=alpha.facilitator).json() != before
    assert (step["code"], step["title"]) == ("retro", "Retrospective: Alpha")
    assert "Alpha: day 1, in its retrospective; Beta: day 1" in step["detail"]


def test_the_end_of_the_game_ends_it(client: TestClient, db: Session):
    game = new_game(client, db)
    start(game)

    finished = client.post(f"/v1/sessions/{game.session_id}/finish", headers=game.facilitator)

    assert finished.status_code == 200, finished.text
    [retro] = retros(game)
    assert retro["ended_at"] is not None
    assert start(game).status_code == 409


def test_none_starts_before_the_game_or_during_a_pause(client: TestClient, db: Session):
    game = new_game(client, db, start=False)
    in_lobby = start(game)
    client.post(f"/v1/sessions/{game.session_id}/start", headers=game.facilitator)
    url = f"/v1/sessions/{game.session_id}/pause"
    client.post(url, json={"paused": True}, headers=game.facilitator)

    paused = start(game)

    assert in_lobby.json()["error"]["message"] == "The game is not running"
    assert paused.json()["error"]["message"] == "Game paused"


def test_only_the_facilitator_of_the_session_runs_it(client: TestClient, db: Session):
    game = new_game(client, db)
    other = register_facilitator(client, "other@x.com")
    url = f"/v1/sessions/{game.session_id}/retrospectives"

    assert start(game, headers=game.player).status_code == 403
    assert start(game, headers=other).status_code == 403
    assert end(game, headers=other).status_code == 403
    assert client.get(url, headers=other).status_code == 403
    assert client.get(url, headers=game.player).status_code == 403


# --------------------------------------------------------------------------- closing a day


def test_points_that_are_left_never_stop_the_day(client: TestClient, db: Session, dice: list[int]):
    """The supervisor's case: the die shows 3 and the card needs only 2 points."""
    game = new_game(client, db)
    dice.extend([3, 3, 3])
    for stage in ("analysis", "development", "testing"):
        game.roll(stage)
    assert game.spend(6, "analysis", 2).status_code == 200

    board = game.board()

    assert next(d["points_left"] for d in board["dice"] if d["stage"] == "analysis") == 1
    assert board["close_day"] == {"allowed": True, "reasons": []}
    assert game.close_day(expected_day=1).status_code == 200


def test_a_day_on_which_no_card_can_take_a_point_can_close(
    client: TestClient, db: Session, dice: list[int]
):
    no_analysis = {number: {"development": 3, "testing": 2} for number in range(2, 7)}
    game = new_game(client, db, squares=no_analysis)
    before_the_dice = game.board()["close_day"]["reasons"]
    roll_all(game, dice)

    closed = game.close_day(expected_day=1)
    moved = game.move(6, "development")  # now there is a card that can take points

    assert "Spend at least one point." in before_the_dice
    assert moved.status_code == 200, moved.text
    assert closed.status_code == 200, closed.text
    roll_all(game, dice)
    assert game.board()["close_day"]["reasons"] == ["Spend at least one point."]
