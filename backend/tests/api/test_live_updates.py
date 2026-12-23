"""Live updates (US-04, US-21): version values to poll and the facilitator's dashboard."""

import uuid

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import join, register_facilitator
from tests.api.test_game import Game, new_game, play_card_six_to_done, two_teams

pytestmark = pytest.mark.db


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)


def team_version(game: Game, headers: dict[str, str] | None = None) -> str:
    url = f"/v1/teams/{game.team_id}/version"
    response = game.client.get(url, headers=headers or game.player)
    assert response.status_code == 200, response.text
    return response.json()["version"]


def session_version(game: Game) -> str:
    url = f"/v1/sessions/{game.session_id}/version"
    response = game.client.get(url, headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()["version"]


def test_the_team_version_changes_with_every_roll_spend_and_move(game: Game, dice: list[int]):
    seen = [team_version(game)]
    game.board()
    assert team_version(game) == seen[0]  # reading changes nothing

    dice.append(6)
    game.roll("analysis")
    seen.append(team_version(game))
    game.spend(6, "analysis", 1)
    seen.append(team_version(game))
    game.spend(6, "analysis", 1)  # the last square: the card is finished
    seen.append(team_version(game))
    game.next_day()
    seen.append(team_version(game))
    game.move(6, "development")
    seen.append(team_version(game, game.facilitator))  # the facilitator may poll it too

    assert len(set(seen)) == len(seen)


def test_the_session_version_follows_its_teams_events_and_days(client: TestClient, game: Game):
    seen = [session_version(game)]
    game.next_day()  # day 2 of the team
    seen.append(session_version(game))
    game.trigger("marketing_push")
    seen.append(session_version(game))
    session = client.get(f"/v1/sessions/{game.session_id}", headers=game.facilitator).json()
    join(client, session["join_code"], "Boris")  # a player waiting for a team
    seen.append(session_version(game))
    game.client.post(
        f"/v1/sessions/{game.session_id}/timer", json={"minutes": 5}, headers=game.facilitator
    )
    seen.append(session_version(game))

    assert len(set(seen)) == len(seen)


def test_the_team_version_follows_its_day_its_captain_and_new_cards(
    client: TestClient, db: Session
):
    alpha = new_game(client, db, start=False)
    boris = join(client, alpha.session()["join_code"], "Boris", alpha.team_id)
    client.post(f"/v1/sessions/{alpha.session_id}/start", headers=alpha.facilitator)
    seen = [team_version(alpha)]

    alpha.close_day(force=True, headers=alpha.facilitator)  # a new day of the team
    seen.append(team_version(alpha))
    client.post(
        f"/v1/teams/{alpha.team_id}/captain-vote",
        json={"participant_id": boris["participant"]["id"]},
        headers=alpha.player,
    )  # a vote and a new captain
    seen.append(team_version(alpha))
    client.post(
        f"/v1/sessions/{alpha.session_id}/cards",
        json={"title": "Late idea", "value": 30, "work": {"analysis": 1}},
        headers=alpha.facilitator,
    )  # a card on the board
    seen.append(team_version(alpha))

    assert len(set(seen)) == len(seen)


def test_a_move_of_a_team_changes_the_session_version_too(game: Game, dice: list[int]):
    before = session_version(game)
    dice.append(4)

    game.roll("testing")

    assert session_version(game) != before  # the dashboard reloads


def test_a_team_that_commits_a_lower_version_later_changes_the_session_version(
    client: TestClient, db: Session
):
    """Teams take their numbers from one sequence, so the team that took the lower number may
    commit last (V1-05); the session version must change then too, or the dashboard misses it."""
    alpha, beta = two_teams(client, db)

    def set_team_version(game: Game, version: int) -> None:
        db.execute(
            sa.text("UPDATE teams SET state_version = :version WHERE id = :id"),
            {"version": version, "id": uuid.UUID(game.team_id)},
        )

    set_team_version(alpha, 100)
    set_team_version(beta, 50)
    before = session_version(alpha)

    set_team_version(beta, 60)  # Beta's number is lower than Alpha's but lands later

    assert session_version(alpha) != before


def test_versions_are_private_to_the_session(client: TestClient, game: Game):
    other = register_facilitator(client, "versions@x.com")
    session = client.get(f"/v1/sessions/{game.session_id}", headers=game.facilitator).json()
    waiting = join(client, session["join_code"], "Boris")  # no team: not a player of Alpha
    stranger = {"Authorization": f"Bearer {waiting['access_token']}"}

    assert client.get(f"/v1/sessions/{game.session_id}/version", headers=other).status_code == 403
    assert client.get(f"/v1/teams/{game.team_id}/version", headers=other).status_code == 403
    assert client.get(f"/v1/teams/{game.team_id}/version", headers=stranger).status_code == 403
    assert client.get(f"/v1/teams/{game.team_id}/version").status_code == 401
    unknown = client.get(f"/v1/teams/{uuid.uuid4()}/version", headers=game.facilitator)
    assert unknown.status_code == 404
    session_url = f"/v1/sessions/{game.session_id}/version"
    assert client.get(session_url, headers=game.player).status_code == 403


# --------------------------------------------------------------------------- dashboard


def dashboard(game: Game) -> list[dict]:
    url = f"/v1/sessions/{game.session_id}/dashboard"
    response = game.client.get(url, headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_dashboard_shows_every_team_at_a_glance(game: Game, dice: list[int]):
    [start] = dashboard(game)
    assert start["team_id"] == game.team_id
    assert start["team_name"] == "Alpha"
    assert start["backlog_cards"] == 1
    assert start["columns"] == [
        {"stage": "analysis", "count": 5, "limit": None},  # no limits in Round 1
        {"stage": "development", "count": 0, "limit": None},
        {"stage": "testing", "count": 0, "limit": None},
    ]
    assert (start["blocked_cards"], start["done_cards"], start["money_earned"]) == (0, 0, 0)
    assert start["avg_lead_time_days"] is None

    assert (start["current_day"], start["finished"]) == (1, False)

    play_card_six_to_done(game, dice)
    [after] = dashboard(game)

    assert [column["count"] for column in after["columns"]] == [4, 0, 0]
    assert (after["done_cards"], after["money_earned"], after["avg_lead_time_days"]) == (1, 60, 3)
    assert after["current_day"] == 4


def test_the_dashboard_shows_the_limits_once_they_are_on(game: Game):
    for _ in range(3):
        game.next_day()  # day 4
    game.wip_limits()

    [team] = dashboard(game)

    assert [column["limit"] for column in team["columns"]] == [2, 3, 2]


def test_the_dashboard_belongs_to_the_facilitator_of_the_session(client: TestClient, game: Game):
    other = register_facilitator(client, "dashboard@x.com")
    url = f"/v1/sessions/{game.session_id}/dashboard"

    assert client.get(url, headers=other).status_code == 403
    assert client.get(url, headers=game.player).status_code == 403
