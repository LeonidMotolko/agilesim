"""Library events (0017): the facilitator triggers any scenario event on any day for the teams
she chooses; it applies at once to each team's current day, with its effect."""

import uuid

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agilesim.db.enums import EventSource, EventStatus
from agilesim.db.models import GameEvent, Scenario, ScenarioEvent
from tests.api.conftest import register_facilitator
from tests.api.test_game import EMERGENCY_NUMBER, SQUARES, Game, new_game, two_teams

pytestmark = pytest.mark.db

BIG_BACKLOG = 9  # cards 1..9: the five best (5..9) are pulled on day 1, 1..4 wait


def events(client: TestClient, game: Game) -> list[dict]:
    response = client.get(f"/v1/sessions/{game.session_id}/events", headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def apply(client: TestClient, game: Game, event: dict):
    """Apply an event that waits (an own event from before effects, or before 0017)."""
    url = f"/v1/sessions/{game.session_id}/events/{event['id']}/apply"
    return client.post(url, headers=game.facilitator)


def go_to_day(game: Game, day: int) -> None:
    for _ in range(day - 1):
        assert game.next_day().status_code == 200


def waiting_event(db: Session, game: Game, code: str) -> str:
    """An event that waits for the facilitator, as sessions from before 0017 kept them."""
    scenario_id = db.scalar(
        sa.text("SELECT scenario_id FROM game_sessions WHERE id = :id"), {"id": game.session_id}
    )
    template = db.scalars(
        sa.select(ScenarioEvent).where(
            ScenarioEvent.scenario_id == scenario_id, ScenarioEvent.code == code
        )
    ).one()
    event = GameEvent(
        session_id=uuid.UUID(game.session_id),
        scenario_event_id=template.id,
        day=1,
        title=template.title,
        description=template.description,
        source=EventSource.TEMPLATE,
        status=EventStatus.PROPOSED,
    )
    db.add(event)
    db.flush()
    return str(event.id)


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db, cards=BIG_BACKLOG)


# --------------------------------------------------------------------------- the library


def test_no_event_comes_by_itself(client: TestClient, game: Game):
    assert events(client, game) == []
    go_to_day(game, 3)
    assert events(client, game) == []  # no day schedule any more


def test_the_library_lists_the_scenario_events_with_their_effects(client: TestClient, game: Game):
    response = client.get(
        f"/v1/sessions/{game.session_id}/events/library", headers=game.facilitator
    )

    assert response.status_code == 200, response.text
    library = {item["code"]: item for item in response.json()}
    assert set(library) == {
        "marketing_push",
        "integration_error",
        "testing_pile_up",
        "technical_debt",
        "critical_bug",
    }
    blocking = library["integration_error"]
    assert (blocking["effect"], blocking["stage"], blocking["amount"], blocking["points"]) == (
        "block_top_card",
        "development",
        1,
        3,
    )
    assert "Blocks the 1 most valuable card in Development" in blocking["effect_text"]
    assert (
        client.get(
            f"/v1/sessions/{game.session_id}/events/library", headers=game.player
        ).status_code
        == 403
    )


def test_only_the_session_owner_triggers_events_and_players_read_them(
    client: TestClient, game: Game
):
    other = register_facilitator(client, "other@x.com")
    url = f"/v1/sessions/{game.session_id}/events"

    assert (
        client.post(url, json={"library_code": "testing_pile_up"}, headers=other).status_code == 403
    )
    assert (
        client.post(url, json={"library_code": "testing_pile_up"}, headers=game.player).status_code
        == 403
    )
    assert game.trigger("testing_pile_up").status_code == 201
    assert client.get(url, headers=game.player).status_code == 200
    assert client.get(url, headers=other).status_code == 403
    assert client.get(url).status_code == 401


def test_an_unknown_library_code_is_not_found(game: Game):
    response = game.trigger("no_such_event")

    assert response.status_code == 404


def test_a_trigger_needs_a_library_code_or_an_own_event(game: Game):
    response = game.trigger()

    assert response.status_code == 422


def test_a_library_event_can_be_triggered_again_and_records_each_team_day(
    client: TestClient, db: Session
):
    alpha, beta = two_teams(client, db, cards=BIG_BACKLOG)
    alpha.close_day(expected_day=1, force=True, headers=alpha.facilitator)  # Alpha: day 2

    first = alpha.trigger("testing_pile_up")
    second = alpha.trigger("testing_pile_up", team_ids=[beta.team_id])

    assert first.status_code == 201, first.text
    assert first.json()["status"] == "applied"
    assert set(first.json()["team_ids"]) == {alpha.team_id, beta.team_id}
    assert first.json()["team_days"] == {alpha.team_id: 2, beta.team_id: 1}
    assert first.json()["day"] == 1  # the earliest day it hit
    assert second.json()["team_days"] == {beta.team_id: 1}
    assert [e["title"] for e in events(client, alpha)] == ["Testing pile-up"] * 2


def test_an_event_for_a_team_of_another_session_or_a_finished_team_is_refused(
    client: TestClient, db: Session
):
    alpha, beta = two_teams(client, db, cards=BIG_BACKLOG, settings={"total_days": 1})
    alpha.close_day(expected_day=1, force=True, headers=alpha.facilitator)  # Alpha finished

    unknown = alpha.trigger("testing_pile_up", team_ids=[str(uuid.uuid4())])
    finished = alpha.trigger("testing_pile_up", team_ids=[alpha.team_id])
    none = alpha.trigger("testing_pile_up", team_ids=[])
    default = alpha.trigger("testing_pile_up")

    assert unknown.status_code == 404
    assert finished.status_code == 409
    assert finished.json()["error"]["message"] == "Alpha has finished the game"
    assert none.status_code == 422
    assert default.json()["team_ids"] == [beta.team_id]  # every team still playing


# --------------------------------------------------------------------------- effects


def name_marketing_cards(db: Session, numbers: list[int] | None) -> None:
    """The test scenario has cards 1..9, so the event gets card numbers that exist in it (in
    the template and in every session's private copy)."""
    db.execute(
        sa.update(ScenarioEvent)
        .where(ScenarioEvent.code == "marketing_push")
        .values(effect_card_numbers=numbers)
    )


def test_the_seeded_marketing_push_names_cards_107_108_and_106(db: Session):
    event = db.scalars(
        sa.select(ScenarioEvent)
        .join(Scenario, Scenario.id == ScenarioEvent.scenario_id)
        .where(ScenarioEvent.code == "marketing_push", Scenario.owner_session_id.is_(None))
        .where(Scenario.version == 1, Scenario.code == "startup-flow")
    ).one()

    assert event.effect_card_numbers == [107, 108, 106]
    assert "ID-107 and ID-108" in event.description


def test_marketing_push_pulls_the_named_cards_still_in_the_backlog(
    client: TestClient, db: Session, game: Game
):
    name_marketing_cards(db, [3, 2, 7])  # card 7 is already in Analysis since day 1
    game.next_day()

    applied = game.trigger("marketing_push")

    assert applied.status_code == 201, applied.text
    assert applied.json()["status"] == "applied"
    assert applied.json()["applied_at"] is not None
    stages = {c["number"]: c["stage"] for c in game.board()["cards"]}
    assert [stages[n] for n in (3, 2, 7)] == ["analysis"] * 3
    assert [stages[n] for n in (4, 1)] == ["backlog"] * 2
    assert game.card(3)["state"] == "in_progress"
    assert game.card(3)["entered_today"] is True  # pulled on the team's day 2


def test_marketing_push_without_names_pulls_the_most_valuable_cards(
    client: TestClient, db: Session, game: Game
):
    name_marketing_cards(db, None)

    assert game.trigger("marketing_push").status_code == 201

    stages = {c["number"]: c["stage"] for c in game.board()["cards"]}
    # Cards 4, 3 and 2 were the most valuable ones left in the backlog.
    assert [stages[n] for n in (4, 3, 2)] == ["analysis"] * 3
    assert stages[1] == "backlog"


def test_an_event_hits_only_the_chosen_teams(client: TestClient, db: Session):
    name_marketing_cards(db, None)
    alpha, beta = two_teams(client, db, cards=BIG_BACKLOG)

    assert alpha.trigger("marketing_push", team_ids=[beta.team_id]).status_code == 201

    assert alpha.card(4)["stage"] == "backlog"
    assert beta.card(4)["stage"] == "analysis"


def test_integration_error_blocks_the_best_card_in_development(game: Game, dice: list[int]):
    dice.extend([6, 5])
    game.roll("analysis")
    game.spend(9, "analysis", 2)
    go_to_day(game, 3)
    assert game.move(9, "development").status_code == 200

    applied = game.trigger("integration_error")

    assert applied.status_code == 201, applied.text
    assert game.card(9)["is_blocked"] is True
    assert game.card(8)["is_blocked"] is False
    blocked_move = game.move(9, "testing")
    assert blocked_move.status_code == 422
    assert "Card blocked" in blocked_move.json()["error"]["message"]
    game.roll("development")  # day 3, die shows 5
    wrong_stage = game.spend(9, "analysis", 1)  # no analysis die yet today, and not Development
    assert wrong_stage.status_code == 422


def test_three_development_points_remove_the_block_and_do_not_advance_the_card(
    game: Game, dice: list[int]
):
    dice.extend([6, 6, 5])
    game.roll("analysis")
    game.spend(9, "analysis", 2)
    go_to_day(game, 3)
    game.move(9, "development")
    game.trigger("integration_error")
    game.roll("analysis")  # day 3: 6
    game.roll("development")  # day 3: 5

    other_stage = game.spend(9, "analysis", 2)
    assert other_stage.status_code == 422
    assert "only Development points" in other_stage.json()["error"]["message"]

    first = game.spend(9, "development", 2)
    assert first.status_code == 200, first.text
    assert first.json()["squares_crossed"] == 0
    assert first.json()["card"]["is_blocked"] is True
    assert first.json()["card"]["squares_left"]["development"] == 3

    too_many = game.spend(9, "development", 2)
    assert too_many.status_code == 422
    assert "Only 1 more point is needed to unblock the card" in too_many.json()["error"]["message"]

    last = game.spend(9, "development", 1)
    assert last.status_code == 200
    assert last.json()["card"]["is_blocked"] is False
    assert last.json()["points_left"] == 2
    assert game.card(9)["squares_left"]["development"] == 3

    working = game.spend(9, "development", 2)  # the card is free: points advance it again
    assert working.json()["squares_crossed"] == 2
    assert working.json()["card"]["squares_left"]["development"] == 1


def test_critical_bug_adds_the_emergency_card_outside_the_wip_limit(
    client: TestClient, db: Session
):
    game = new_game(client, db, cards=BIG_BACKLOG, emergency=True)
    go_to_day(game, 7)
    assert game.wip_limits().status_code == 200
    assert game.board()["wip_limits_enabled"] is True

    applied = game.trigger("critical_bug")

    assert applied.status_code == 201, applied.text
    card = game.card(EMERGENCY_NUMBER)
    assert card["is_emergency"] is True
    assert card["value"] == 0
    assert card["stage"] == "analysis"
    assert card["state"] == "ready"  # no Analysis work
    assert card["entered_today"] is True  # it moves on from the team's next day
    assert game.board()["emergency_open"] is True


def test_critical_bug_twice_for_the_same_team_is_refused(client: TestClient, db: Session):
    game = new_game(client, db, cards=BIG_BACKLOG, emergency=True)
    assert game.trigger("critical_bug").status_code == 201

    again = game.trigger("critical_bug")

    assert again.status_code == 422
    assert again.json()["error"]["message"] == "Alpha already has the emergency card"
    assert len(events(client, game)) == 1


def test_an_emergency_card_with_analysis_work_enters_in_progress(client: TestClient, db: Session):
    game = new_game(
        client, db, cards=BIG_BACKLOG, emergency=True, squares={EMERGENCY_NUMBER: SQUARES}
    )

    assert game.trigger("critical_bug").status_code == 201

    assert game.card(EMERGENCY_NUMBER)["state"] == "in_progress"


def test_critical_bug_without_an_emergency_card_in_the_scenario_is_refused(
    client: TestClient, game: Game
):
    response = game.trigger("critical_bug")

    assert response.status_code == 422
    assert "no emergency card" in response.json()["error"]["message"]
    assert events(client, game) == []


def test_informational_events_are_just_marked_applied(game: Game):
    assert game.trigger("testing_pile_up").json()["status"] == "applied"


# --------------------------------------------------------------------------- waiting events


def test_an_event_that_waits_from_before_the_library_can_be_applied_once(
    client: TestClient, db: Session, game: Game
):
    name_marketing_cards(db, None)
    event_id = waiting_event(db, game, "marketing_push")
    url = f"/v1/sessions/{game.session_id}/events/{event_id}"

    by_player = client.post(f"{url}/apply", headers=game.player)
    applied = client.post(f"{url}/apply", headers=game.facilitator)
    again = client.post(f"{url}/apply", headers=game.facilitator)

    assert by_player.status_code == 403
    assert applied.status_code == 200, applied.text
    assert applied.json()["team_days"] == {game.team_id: 1}
    assert game.card(4)["stage"] == "analysis"
    assert again.status_code == 409
    assert "already applied" in again.json()["error"]["message"]


def test_a_dismissed_waiting_event_has_no_effect(client: TestClient, db: Session, game: Game):
    event_id = waiting_event(db, game, "marketing_push")
    url = f"/v1/sessions/{game.session_id}/events/{event_id}"

    dismissed = client.post(f"{url}/dismiss", headers=game.facilitator)

    assert dismissed.json()["status"] == "dismissed"
    assert game.card(4)["stage"] == "backlog"
    assert client.post(f"{url}/apply", headers=game.facilitator).status_code == 409


def test_unknown_event_is_not_found(client: TestClient, game: Game):
    url = f"/v1/sessions/{game.session_id}/events/{uuid.uuid4()}/apply"

    assert client.post(url, headers=game.facilitator).status_code == 404


# --------------------------------------------------------------------------- own events


def test_facilitator_triggers_an_event_of_their_own(game: Game):
    created = game.trigger(title="Fire drill", description="Everyone leaves the room for a minute.")

    assert created.status_code == 201, created.text
    event = created.json()
    assert event["source"] == "manual"
    assert (event["effect"], event["effect_text"]) == ("none", "No effect on the boards")
    assert (event["day"], event["status"]) == (1, "applied")


def test_manual_event_needs_a_title_and_a_running_game(client: TestClient, game: Game):
    url = f"/v1/sessions/{game.session_id}/events"
    empty = client.post(url, json={"title": "", "description": "x"}, headers=game.facilitator)
    assert empty.status_code == 422
    as_player = client.post(url, json={"title": "a", "description": "b"}, headers=game.player)
    assert as_player.status_code == 403
