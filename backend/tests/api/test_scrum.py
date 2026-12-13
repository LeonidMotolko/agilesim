"""LegoScrum, simplified phase 2 (US-26, US-29, US-30, US-31; UC-03)."""

import pytest
from fastapi.testclient import TestClient

from agilesim.db.enums import SprintItemStatus, SprintPhase
from agilesim.services.scrum import phase_minutes, velocity
from tests.api.conftest import auth_header, create_team, join, register_facilitator

pytestmark = pytest.mark.db


def new_scrum(client: TestClient, sprints: int = 3) -> tuple[dict[str, str], dict]:
    headers = register_facilitator(client, "po@example.com")
    response = client.post(
        "/v1/sessions",
        json={"name": "Scrum group", "template": "legoscrum", "sprint_count": sprints},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return headers, response.json()


def add_items(client: TestClient, headers: dict[str, str], session_id: str, points: list[int]):
    state = None
    for number, estimate in enumerate(points, start=1):
        response = client.post(
            f"/v1/sessions/{session_id}/scrum/backlog",
            json={"title": f"Item {number}", "story_points": estimate},
            headers=headers,
        )
        assert response.status_code == 201, response.text
        state = response.json()
    return state


def state_of(client: TestClient, headers: dict[str, str], session_id: str) -> dict:
    response = client.get(f"/v1/sessions/{session_id}/scrum", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def started(client: TestClient, capacity: int = 4, points: list[int] | None = None):
    headers, session = new_scrum(client)
    team = create_team(client, headers, session["id"], "Builders")
    add_items(client, headers, session["id"], points or [1] * 10)
    capacity_url = f"/v1/teams/{team['id']}/capacity"
    assert client.put(capacity_url, json={"capacity": capacity}, headers=headers).status_code == 204
    response = client.post(f"/v1/sessions/{session['id']}/scrum/start", headers=headers)
    assert response.status_code == 200, response.text
    return headers, session, team


def next_phase(client: TestClient, headers: dict[str, str], session_id: str) -> dict:
    response = client.post(f"/v1/sessions/{session_id}/scrum/next-phase", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def plan(client: TestClient, headers: dict[str, str], team_id: str, item_id: str):
    return client.post(
        f"/v1/teams/{team_id}/sprint-items", json={"item_id": item_id}, headers=headers
    )


def test_a_legoscrum_session_has_sprints(client: TestClient):
    """US-26: the template creates a session with 3 sprints (configurable)."""
    _, session = new_scrum(client)
    assert session["kind"] == "scrum"
    assert session["sprint_count"] == 3
    assert session["current_sprint"] is None

    _, two = new_scrum_with(client, "po2@example.com", sprints=2)
    assert two["sprint_count"] == 2


def new_scrum_with(client: TestClient, email: str, sprints: int) -> tuple[dict[str, str], dict]:
    headers = register_facilitator(client, email)
    response = client.post(
        "/v1/sessions",
        json={"name": "Two sprints", "template": "legoscrum", "sprint_count": sprints},
        headers=headers,
    )
    return headers, response.json()


def test_a_startup_flow_session_is_still_the_default(client: TestClient):
    headers = register_facilitator(client, "kanban@example.com")
    session = client.post("/v1/sessions", json={"name": "Kanban"}, headers=headers).json()
    assert session["kind"] == "kanban"
    assert session["sprint_count"] is None
    refused = client.get(f"/v1/sessions/{session['id']}/scrum", headers=headers)
    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == "This is a Startup Flow session"


def test_the_kanban_start_refuses_a_legoscrum_session(client: TestClient):
    headers, session = new_scrum(client)
    response = client.post(f"/v1/sessions/{session['id']}/start", headers=headers)
    assert response.status_code == 409
    assert response.json()["error"]["message"] == "This is a LegoScrum session"


def test_the_start_needs_teams_capacities_and_a_backlog(client: TestClient):
    headers, session = new_scrum(client)
    url = f"/v1/sessions/{session['id']}/scrum/start"

    def message() -> str:
        return client.post(url, headers=headers).json()["error"]["message"]

    assert message() == "Add at least one team before starting"
    team = create_team(client, headers, session["id"], "Builders")
    assert message() == "Give every team a capacity before starting"
    client.put(f"/v1/teams/{team['id']}/capacity", json={"capacity": 3}, headers=headers)
    assert message() == "Write the product backlog before starting"
    add_items(client, headers, session["id"], [3])
    join(client, session["join_code"], "Lonely")
    assert message() == "1 participant has no team"


def test_the_backlog_is_ordered_by_priority(client: TestClient):
    headers, session = new_scrum(client)
    state = add_items(client, headers, session["id"], [5, 8])
    assert [(i["title"], i["priority"], i["status"]) for i in state["backlog"]] == [
        ("Item 1", 1, "open"),
        ("Item 2", 2, "open"),
    ]
    second = state["backlog"][1]["id"]
    url = f"/v1/sessions/{session['id']}/scrum/backlog/{second}"
    changed = client.patch(url, json={"priority": 0, "story_points": 13}, headers=headers)
    assert changed.status_code == 422  # 13 is outside 1 to 12
    changed = client.patch(url, json={"priority": 0, "title": "Café"}, headers=headers)
    assert [i["title"] for i in changed.json()["backlog"]] == ["Café", "Item 1"]
    assert client.delete(url, headers=headers).status_code == 204
    assert len(state_of(client, headers, session["id"])["backlog"]) == 1


@pytest.mark.parametrize("title", ["   ", "Roof\x00", "Roof\nWalls"])
def test_a_blank_title_or_a_control_character_is_refused(client: TestClient, title: str):
    """A blank title was stored as "" (C1); a NUL byte made the database fail with a 500 (B4)."""
    headers, session = new_scrum(client)
    url = f"/v1/sessions/{session['id']}/scrum/backlog"

    added = client.post(url, json={"title": title, "story_points": 3}, headers=headers)
    [item] = add_items(client, headers, session["id"], [3])["backlog"]
    changed = client.patch(f"{url}/{item['id']}", json={"title": title}, headers=headers)

    for response in (added, changed):
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_error"
    assert [i["title"] for i in state_of(client, headers, session["id"])["backlog"]] == ["Item 1"]


def test_planning_stops_at_the_team_capacity(client: TestClient):
    """US-29: 10 items, capacity 4: four go into the sprint, a fifth is refused."""
    headers, session, team = started(client, capacity=4)
    state = state_of(client, headers, session["id"])
    assert state["phase"] == SprintPhase.PLANNING.value
    assert state["current_sprint"] == 1
    assert state["phase_minutes"] == 3
    assert state["timer_seconds_left"] > 170
    items = [item["id"] for item in state["backlog"]]

    for item_id in items[:4]:
        assert plan(client, headers, team["id"], item_id).status_code == 204
    refused = plan(client, headers, team["id"], items[4])
    assert refused.status_code == 422
    assert refused.json()["error"]["message"] == "Capacity 4 reached"

    state = state_of(client, headers, session["id"])
    assert len(state["teams"][0]["items"]) == 4
    assert [i["status"] for i in state["backlog"]].count("open") == 6
    again = plan(client, headers, team["id"], items[0])
    assert again.json()["error"]["message"] == "This item is already in a sprint"

    out = client.delete(f"/v1/teams/{team['id']}/sprint-items/{items[0]}", headers=headers)
    assert out.status_code == 204
    assert plan(client, headers, team["id"], items[4]).status_code == 204


def test_items_are_planned_only_during_planning(client: TestClient):
    headers, session, team = started(client)
    items = [i["id"] for i in state_of(client, headers, session["id"])["backlog"]]
    next_phase(client, headers, session["id"])  # sprinting
    refused = plan(client, headers, team["id"], items[0])
    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == "This is done during planning"
    add = client.post(
        f"/v1/sessions/{session['id']}/scrum/backlog",
        json={"title": "Late idea", "story_points": 2},
        headers=headers,
    )
    assert add.status_code == 409


def test_velocity_counts_the_accepted_story_points(client: TestClient):
    """US-30: items of 2, 3 and 8 points, the first two accepted: velocity 5."""
    headers, session, team = started(client, capacity=3, points=[2, 3, 8])
    items = [i["id"] for i in state_of(client, headers, session["id"])["backlog"]]
    for item_id in items:
        plan(client, headers, team["id"], item_id)
    next_phase(client, headers, session["id"])  # sprinting
    assert state_of(client, headers, session["id"])["phase_minutes"] == 8
    next_phase(client, headers, session["id"])  # review

    sprint_items = state_of(client, headers, session["id"])["teams"][0]["items"]
    by_points = {item["story_points"]: item["id"] for item in sprint_items}
    url = f"/v1/sessions/{session['id']}/scrum/review"
    for points, accepted in ((2, True), (3, True), (8, False)):
        body = {"accepted": accepted, "note": None if accepted else "The roof is missing"}
        response = client.post(f"{url}/{by_points[points]}", json=body, headers=headers)
        assert response.status_code == 204

    state = state_of(client, headers, session["id"])
    assert state["teams"][0]["velocities"] == [
        {
            "sprint": 1,
            "planned_points": 13,
            "accepted_points": 5,
            "accepted_items": 2,
            "notes": ["The roof is missing"],
        }
    ]
    statuses = {i["story_points"]: i["status"] for i in state["backlog"]}
    assert statuses == {2: "accepted", 3: "accepted", 8: "open"}  # rejected: back in the backlog


def test_items_left_unreviewed_count_as_not_accepted(client: TestClient):
    """UC-03 4a: nothing accepted, velocity 0; the item can be planned again next sprint."""
    headers, session, team = started(client, capacity=1, points=[5])
    item = state_of(client, headers, session["id"])["backlog"][0]["id"]
    plan(client, headers, team["id"], item)
    for _ in range(3):  # sprinting, review, retrospective
        next_phase(client, headers, session["id"])
    state = state_of(client, headers, session["id"])
    assert state["phase"] == "retrospective"
    assert state["teams"][0]["velocities"][0]["accepted_points"] == 0

    moved = next_phase(client, headers, session["id"])
    assert moved["current_sprint"] == 2
    assert moved["sprint_phase"] == "planning"
    assert plan(client, headers, team["id"], item).status_code == 204


def test_the_game_ends_after_the_last_retrospective(client: TestClient):
    headers, session, _ = started(client)
    for _ in range(4 * 3 - 1):
        next_phase(client, headers, session["id"])
    last = state_of(client, headers, session["id"])
    assert (last["current_sprint"], last["phase"]) == (3, "retrospective")
    assert last["phase_minutes"] == 5  # the third sprint is longer

    finished = next_phase(client, headers, session["id"])
    assert finished["status"] == "finished"
    assert finished["sprint_phase"] is None
    again = client.post(f"/v1/sessions/{session['id']}/scrum/next-phase", headers=headers)
    assert again.status_code == 409


def test_players_read_the_state_but_cannot_plan(client: TestClient):
    headers, session = new_scrum(client)
    team = create_team(client, headers, session["id"], "Builders")
    player = join(client, session["join_code"], "Anna", team["id"])
    player_headers = auth_header(player["access_token"])
    add_items(client, headers, session["id"], [3])
    client.put(f"/v1/teams/{team['id']}/capacity", json={"capacity": 2}, headers=headers)
    client.post(f"/v1/sessions/{session['id']}/scrum/start", headers=headers)

    seen = state_of(client, player_headers, session["id"])
    assert seen["teams"][0]["team_name"] == "Builders"
    item = seen["backlog"][0]["id"]
    assert plan(client, player_headers, team["id"], item).status_code == 403

    other = register_facilitator(client, "other@example.com")
    assert client.get(f"/v1/sessions/{session['id']}/scrum", headers=other).status_code == 403


def test_the_board_link_is_kept(client: TestClient):
    headers, session = new_scrum(client)
    url = f"/v1/sessions/{session['id']}/scrum/board-url"
    bad = client.put(url, json={"board_url": "javascript:alert(1)"}, headers=headers)
    assert bad.status_code == 422
    good = client.put(url, json={"board_url": "https://example.com/board"}, headers=headers)
    assert good.json()["board_url"] == "https://example.com/board"


def test_every_team_can_have_its_own_board_link(client: TestClient):
    headers, session = new_scrum(client)
    builders = create_team(client, headers, session["id"], "Builders")
    create_team(client, headers, session["id"], "Makers")
    player = auth_header(join(client, session["join_code"], "Anna", builders["id"])["access_token"])
    client.put(
        f"/v1/sessions/{session['id']}/scrum/board-url",
        json={"board_url": "https://example.com/shared"},
        headers=headers,
    )
    url = f"/v1/teams/{builders['id']}/board-url"

    saved = client.put(url, json={"board_url": "https://miro.com/builders"}, headers=headers)

    assert saved.status_code == 200, saved.text
    links = {team["team_name"]: team["board_url"] for team in saved.json()["teams"]}
    assert links == {"Builders": "https://miro.com/builders", "Makers": None}
    assert saved.json()["board_url"] == "https://example.com/shared"  # the shared fallback
    seen = state_of(client, player, session["id"])
    assert seen["teams"][0]["board_url"] == "https://miro.com/builders"

    removed = client.put(url, json={"board_url": None}, headers=headers)

    assert removed.json()["teams"][0]["board_url"] is None


def test_a_team_board_link_is_checked_like_the_session_link(client: TestClient):
    headers, session = new_scrum(client)
    team = create_team(client, headers, session["id"], "Builders")
    player = auth_header(join(client, session["join_code"], "Anna", team["id"])["access_token"])
    url = f"/v1/teams/{team['id']}/board-url"

    for bad in ("javascript:alert(1)", "http://example.com", "https://a b", "https://" + "x" * 500):
        assert client.put(url, json={"board_url": bad}, headers=headers).status_code == 422
    assert client.put(url, json={"board_url": "https://x.io"}, headers=player).status_code == 403
    other = register_facilitator(client, "other@example.com")
    assert client.put(url, json={"board_url": "https://x.io"}, headers=other).status_code == 403
    missing = client.put(
        "/v1/teams/00000000-0000-0000-0000-000000000000/board-url",
        json={"board_url": "https://x.io"},
        headers=headers,
    )
    assert missing.status_code == 404


def test_a_team_board_link_needs_a_legoscrum_session(client: TestClient):
    headers = register_facilitator(client, "kanban@example.com")
    session = client.post("/v1/sessions", json={"name": "Kanban"}, headers=headers).json()
    team = create_team(client, headers, session["id"], "Alpha")

    refused = client.put(
        f"/v1/teams/{team['id']}/board-url", json={"board_url": "https://x.io"}, headers=headers
    )

    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == "This is a Startup Flow session"


def test_phase_lengths_and_velocity_rules():
    assert phase_minutes(SprintPhase.SPRINTING, 1, 3) == 8
    assert phase_minutes(SprintPhase.SPRINTING, 3, 3) == 10
    assert phase_minutes(SprintPhase.REVIEW, 2, 2) == 5  # two sprints: no long last sprint
    assert velocity([(2, SprintItemStatus.ACCEPTED), (8, SprintItemStatus.REJECTED)]) == 2
    assert velocity([]) == 0


def test_the_phase_timer_is_restarted_only_while_the_game_runs(client: TestClient):
    """A LegoScrum session keeps its timer per phase (0018): no game timer in the lobby."""
    headers, session, _ = started(client)
    lobby = client.post(
        "/v1/sessions",
        json={"name": "Scrum group 2", "template": "legoscrum", "sprint_count": 2},
        headers=headers,
    ).json()

    in_lobby = client.post(
        f"/v1/sessions/{lobby['id']}/timer", json={"minutes": 5}, headers=headers
    )
    restarted = client.post(
        f"/v1/sessions/{session['id']}/timer", json={"minutes": 5}, headers=headers
    )

    assert in_lobby.status_code == 409
    assert (
        in_lobby.json()["error"]["message"] == "The phase timer starts with each phase of the game"
    )
    assert restarted.status_code == 200, restarted.text
    assert 295 <= restarted.json()["timer_seconds_left"] <= 300
    assert restarted.json()["timer_minutes"] is None  # a phase timer is not a game timer
