"""Events planned for a day (0022): they hit each team by themselves when its day begins."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import create_team, join, register_facilitator
from tests.api.test_game import EMERGENCY_NUMBER, Game, new_game, two_teams

pytestmark = pytest.mark.db

SKIP: dict[str, Any] = {
    "title": "Test server down",
    "description": "No tests today.",
    "effect": "skip_roll",
}


def plan(game: Game, day: int | None, team_ids: list[str] | None = None, **own: Any):
    """Plan a library event (``library_code``) or, by default, an own event."""
    fields = own or {**SKIP, "stage": "testing"}
    return game.trigger(planned=True, planned_day=day, team_ids=team_ids, **fields)


def replan(game: Game, event_id: str, day: int | None, headers: dict | None = None):
    return game.client.put(
        f"/v1/sessions/{game.session_id}/events/{event_id}/plan",
        json={"planned_day": day},
        headers=headers or game.facilitator,
    )


def act(game: Game, event_id: str, action: str):
    url = f"/v1/sessions/{game.session_id}/events/{event_id}/{action}"
    return game.client.post(url, headers=game.facilitator)


def close(game: Game, days: int = 1) -> None:
    """The facilitator closes days of this team only."""
    for _ in range(days):
        response = game.close_day(force=True, headers=game.facilitator)
        assert response.status_code == 200, response.text


def player_events(game: Game) -> list[str]:
    url = f"/v1/sessions/{game.session_id}/events"
    return [event["title"] for event in game.client.get(url, headers=game.player).json()]


# --------------------------------------------------------------------------- the day comes


def test_a_planned_event_hits_each_team_when_its_own_day_begins(client: TestClient, db: Session):
    alpha, beta = two_teams(client, db)

    created = plan(alpha, 3)

    assert created.status_code == 201, created.text
    event = created.json()
    assert (event["status"], event["planned"], event["planned_day"]) == ("confirmed", True, 3)
    assert set(event["waiting_team_ids"]) == {alpha.team_id, beta.team_id}
    assert (event["team_days"], event["applied_at"]) == ({}, None)

    close(alpha, 2)  # Alpha begins day 3, Beta is still on day 1
    [event] = alpha.events()
    assert (event["status"], event["team_days"]) == ("applied", {alpha.team_id: 3})
    assert event["waiting_team_ids"] == [beta.team_id]
    assert alpha.roll("testing").status_code == 422  # the effect works by itself

    close(beta, 1)
    assert alpha.events()[0]["waiting_team_ids"] == [beta.team_id]
    close(beta, 1)
    [event] = alpha.events()
    assert event["team_days"] == {alpha.team_id: 3, beta.team_id: 3}
    assert event["waiting_team_ids"] == []
    close(alpha, 1)
    assert alpha.events()[0]["team_days"][alpha.team_id] == 3  # once is enough


def test_an_event_planned_in_the_lobby_for_day_one_hits_every_team_at_the_start(
    client: TestClient, db: Session
):
    game = new_game(client, db, start=False)
    assert plan(game, 1).status_code == 201
    # A team added after the event was planned gets it too.
    late = create_team(client, game.facilitator, game.session_id, "Late")
    join(client, game.session()["join_code"], "Boris", late["id"])

    started = client.post(f"/v1/sessions/{game.session_id}/start", headers=game.facilitator)

    assert started.status_code == 200, started.text
    [event] = game.events()
    assert event["team_days"] == {game.team_id: 1, late["id"]: 1}


def test_a_library_event_planned_for_a_day_changes_the_boards(client: TestClient, db: Session):
    alpha, beta = two_teams(client, db, emergency=True)
    assert (
        plan(alpha, 2, [beta.team_id], library_code="critical_bug").json()["title"]
        == "Critical bug"
    )

    close(alpha)
    close(beta)

    assert alpha.board()["emergency_open"] is False
    assert beta.board()["emergency_open"] is True
    assert beta.card(EMERGENCY_NUMBER)["entered_today"] is True


def test_an_event_that_cannot_happen_is_skipped_and_the_day_still_closes(
    client: TestClient, db: Session
):
    game = new_game(client, db, emergency=True)
    assert plan(game, 2, library_code="critical_bug").status_code == 201
    assert plan(game, 2).status_code == 201  # the next event of the day still comes
    assert game.trigger("critical_bug").status_code == 201

    close(game)

    assert game.board()["day"] == 2
    events = {(event["title"], event["status"]): event for event in game.events()}
    skipped = events["Critical bug", "confirmed"]
    assert skipped["skipped_teams"] == {game.team_id: "Alpha already has the emergency card"}
    assert skipped["waiting_team_ids"] == []
    assert events["Test server down", "applied"]["team_days"] == {game.team_id: 2}


def test_players_see_a_planned_event_only_when_it_has_hit_their_team(
    client: TestClient, db: Session
):
    alpha, beta = two_teams(client, db)
    plan(alpha, 2)

    before = player_events(alpha)
    close(alpha)

    assert before == []
    assert player_events(alpha) == ["Test server down"]
    assert player_events(beta) == []


def test_a_plan_does_not_ask_the_facilitator_to_decide(client: TestClient, db: Session):
    game = new_game(client, db)
    plan(game, 4)

    step = client.get(f"/v1/sessions/{game.session_id}/step", headers=game.facilitator).json()

    assert step["code"] == "play"


# --------------------------------------------------------------------------- changing the plan


def test_an_event_without_a_day_waits_until_the_facilitator_sets_one(
    client: TestClient, db: Session
):
    game = new_game(client, db)
    event_id = plan(game, None).json()["id"]
    close(game, 2)
    assert game.events()[0]["status"] == "confirmed"

    moved = replan(game, event_id, 4)
    close(game)

    assert moved.status_code == 200, moved.text
    assert moved.json()["planned_day"] == 4
    assert game.events()[0]["team_days"] == {game.team_id: 4}


def test_a_new_day_counts_only_for_the_teams_not_hit_yet(client: TestClient, db: Session):
    alpha, beta = two_teams(client, db)
    event_id = plan(alpha, 2).json()["id"]
    close(alpha)

    assert replan(alpha, event_id, 3).status_code == 200
    close(alpha)
    close(beta)
    assert alpha.events()[0]["team_days"] == {alpha.team_id: 2}
    close(beta)

    assert alpha.events()[0]["team_days"] == {alpha.team_id: 2, beta.team_id: 3}
    again = replan(alpha, event_id, 5)
    assert again.status_code == 409
    assert again.json()["error"]["message"] == "The event has already hit all its teams"


def test_a_planned_event_can_be_applied_now(client: TestClient, db: Session):
    alpha, beta = two_teams(client, db)
    event_id = plan(alpha, 2).json()["id"]
    close(alpha)

    applied = act(alpha, event_id, "apply")

    assert applied.status_code == 200, applied.text
    assert applied.json()["team_days"] == {alpha.team_id: 2, beta.team_id: 1}
    close(beta)
    assert alpha.events()[0]["team_days"][beta.team_id] == 1  # not a second time


def test_a_dropped_plan_hits_nobody_else(client: TestClient, db: Session):
    alpha, beta = two_teams(client, db)
    untouched = plan(alpha, 5).json()["id"]
    half = plan(alpha, 2).json()["id"]
    close(alpha)

    assert act(alpha, untouched, "dismiss").json()["status"] == "dismissed"
    assert act(alpha, half, "dismiss").json()["status"] == "applied"  # it did hit Alpha
    close(beta)
    close(alpha, 3)

    days = {event["id"]: event["team_days"] for event in alpha.events()}
    assert days == {untouched: {}, half: {alpha.team_id: 2}}
    assert replan(alpha, half, 6).status_code == 409


# --------------------------------------------------------------------------- what is refused


def test_a_day_that_cannot_come_is_refused(client: TestClient, db: Session):
    alpha, beta = two_teams(client, db)
    close(alpha, 2)  # Alpha: day 3, Beta: day 1

    past = plan(alpha, 3, [alpha.team_id])
    for_beta = plan(alpha, 3)
    after_the_end = plan(alpha, 9)
    no_plan = alpha.trigger(**SKIP, stage="testing", planned_day=3)

    assert past.status_code == 422
    assert "Day 3 has already begun for these teams" in past.json()["error"]["message"]
    assert for_beta.status_code == 201, for_beta.text
    assert for_beta.json()["waiting_team_ids"] == [beta.team_id]
    assert after_the_end.status_code == 422
    assert after_the_end.json()["error"]["message"] == "The game has 8 days"
    assert no_plan.json()["error"]["code"] == "validation_error"


def test_only_the_owner_plans_and_an_event_that_hit_has_no_plan(client: TestClient, db: Session):
    game = new_game(client, db)
    other = register_facilitator(client, "other@x.com")
    event_id = plan(game, 4).json()["id"]
    at_once = game.trigger("testing_pile_up").json()["id"]

    assert replan(game, event_id, 5, headers=other).status_code == 403
    assert replan(game, event_id, 5, headers=game.player).status_code == 403
    assert replan(game, at_once, 5).status_code == 409
    in_the_lobby = new_game_in_the_lobby(client, db)
    assert in_the_lobby.trigger("testing_pile_up").status_code == 409  # only planning works


def new_game_in_the_lobby(client: TestClient, db: Session) -> Game:
    facilitator = register_facilitator(client, "lobby@x.com")
    session = client.post("/v1/sessions", json={"name": "Lobby"}, headers=facilitator).json()
    team = create_team(client, facilitator, session["id"], "Gamma")
    return Game(client, facilitator, session["id"], team["id"], facilitator)
