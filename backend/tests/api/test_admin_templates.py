"""Template management (US-28): an edit is saved as the next version; sessions keep theirs."""

from typing import cast

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agilesim.api.deps import DbSession, get_admin_service
from agilesim.config import get_settings
from agilesim.db.models import Scenario, ScenarioCardWork, ScenarioEvent, ScenarioStage
from agilesim.services.admin import AdminService
from tests.api.conftest import auth_header, create_team, join, register_facilitator
from tests.api.test_game import Game, new_game

pytestmark = pytest.mark.db

URL = "/v1/admin/templates"


@pytest.fixture(autouse=True)
def admin_list(client: TestClient) -> None:
    settings = get_settings().model_copy(update={"admin_emails": "admin@x.com"})

    def admin_service(session: DbSession) -> AdminService:
        return AdminService(session, settings)

    cast(FastAPI, client.app).dependency_overrides[get_admin_service] = admin_service


@pytest.fixture
def admin(client: TestClient) -> dict[str, str]:
    return register_facilitator(client, "admin@x.com")


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    """A started session on version 1 with cards 1..6 (card n worth 10 * n)."""
    return new_game(client, db, email="owner@x.com")


def template(client: TestClient, admin: dict[str, str], code: str = "startup-flow") -> dict:
    response = client.get(f"{URL}/{code}", headers=admin)
    assert response.status_code == 200, response.text
    return response.json()


def edit(client: TestClient, admin: dict[str, str], body: dict, code: str = "startup-flow"):
    return client.put(f"{URL}/{code}", json=body, headers=admin)


def test_only_an_administrator_sees_and_edits_templates(client: TestClient, game: Game):
    for method, path, body in (
        ("GET", URL, None),
        ("GET", f"{URL}/startup-flow", None),
        ("PUT", f"{URL}/startup-flow", {"version": 1, "name": "x"}),
    ):
        assert client.request(method, path, json=body, headers=game.facilitator).status_code == 403
        assert client.request(method, path, json=body, headers=game.player).status_code == 403
        assert client.request(method, path, json=body).status_code == 401


def test_the_administrator_lists_the_templates(
    client: TestClient, admin: dict[str, str], game: Game
):
    response = client.get(URL, headers=admin)

    assert response.status_code == 200, response.text
    rows = {row["code"]: row for row in response.json()}
    assert set(rows) == {"startup-flow", "legoscrum"}
    flow = rows["startup-flow"]
    assert (flow["kind"], flow["version"], flow["cards"], flow["sessions"]) == ("kanban", 1, 6, 1)
    assert flow["events"] >= 4
    assert (rows["legoscrum"]["kind"], rows["legoscrum"]["cards"]) == ("scrum", 0)


def test_a_template_shows_its_cards_work_and_events(
    client: TestClient, admin: dict[str, str], game: Game
):
    body = template(client, admin)

    assert body["version"] == 1
    assert body["stages"] == ["analysis", "development", "testing"]
    first = body["cards"][0]
    assert (first["number"], first["title"], first["value"]) == (1, "Card 1", 10.0)
    assert set(first["work"]) <= set(body["stages"])
    assert all(squares >= 1 for squares in first["work"].values())
    push = next(event for event in body["events"] if event["code"] == "marketing_push")
    assert (push["day"], push["effect"]) == (2, "pull_cards")
    assert client.get(f"{URL}/no-such-template", headers=admin).status_code == 404


def test_an_edit_makes_a_new_version_and_only_new_sessions_use_it(
    client: TestClient, db: Session, admin: dict[str, str], game: Game
):
    before = template(client, admin)

    saved = edit(
        client,
        admin,
        {
            "version": 1,
            "name": "Startup Flow (course 2027)",
            "cards": [{"number": 6, "title": "  Landing page  ", "value": 55.5}],
            "events": [
                {"code": "marketing_push", "title": "Big campaign", "description": "Pull 3."}
            ],
        },
    )

    assert saved.status_code == 200, saved.text
    after = saved.json()
    assert (after["version"], after["name"]) == (2, "Startup Flow (course 2027)")
    assert (after["cards"][5]["title"], after["cards"][5]["value"]) == ("Landing page", 55.5)
    # The rules are copied unchanged: work squares, the other cards, the event effects.
    assert [card["work"] for card in after["cards"]] == [card["work"] for card in before["cards"]]
    assert after["cards"][:5] == before["cards"][:5]
    push = next(event for event in after["events"] if event["code"] == "marketing_push")
    assert (push["title"], push["description"], push["effect"]) == (
        "Big campaign",
        "Pull 3.",
        "pull_cards",
    )
    assert len(after["events"]) == len(before["events"])

    # Version 1 is stored as it was, with its own stages and work rows.
    versions = db.scalars(
        sa.select(Scenario)
        .where(Scenario.code == "startup-flow", Scenario.owner_session_id.is_(None))
        .order_by(Scenario.version)
    ).all()
    assert [(s.version, s.name) for s in versions] == [
        (1, versions[0].name),
        (2, "Startup Flow (course 2027)"),
    ]
    for scenario in versions:
        stages = db.scalar(
            sa.select(sa.func.count())
            .select_from(ScenarioStage)
            .where(ScenarioStage.scenario_id == scenario.id)
        )
        work = db.scalar(
            sa.select(sa.func.count())
            .select_from(ScenarioCardWork)
            .where(ScenarioCardWork.scenario_id == scenario.id)
        )
        events = db.scalar(
            sa.select(sa.func.count())
            .select_from(ScenarioEvent)
            .where(ScenarioEvent.scenario_id == scenario.id)
        )
        assert (stages, events) == (5, len(before["events"]))
        assert work == sum(len(card["work"]) for card in before["cards"])

    # The running session keeps version 1: its card 6 is still worth $60.
    assert (game.card(6)["title"], game.card(6)["value"]) == ("Card 6", 60.0)

    # A new session starts from version 2 and plays normally.
    owner = game.facilitator
    created = client.post("/v1/sessions", json={"name": "Group 2"}, headers=owner)
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    team = create_team(client, owner, session_id, "Gamma")
    player = join(client, created.json()["join_code"], "Greta", team["id"])
    started = client.post(f"/v1/sessions/{session_id}/start", headers=owner)
    assert started.status_code == 200, started.text
    new_game_on_v2 = Game(
        client, owner, session_id, team["id"], auth_header(player["access_token"])
    )
    card = new_game_on_v2.card(6)
    assert (card["title"], card["value"]) == ("Landing page", 55.5)

    rows = {row["code"]: row for row in client.get(URL, headers=admin).json()}
    assert (rows["startup-flow"]["version"], rows["startup-flow"]["sessions"]) == (2, 2)
    # Each session plays on its own copy (0017): of version 1 and of version 2.
    copies = db.scalars(
        sa.select(Scenario.version)
        .where(Scenario.owner_session_id.is_not(None))
        .order_by(Scenario.version)
    ).all()
    assert copies == [1, 2]


def test_private_card_lists_are_not_template_versions(
    client: TestClient, db: Session, admin: dict[str, str], game: Game
):
    for name in ("Group 2", "Group 3"):  # two more private copies of version 1
        created = client.post("/v1/sessions", json={"name": name}, headers=game.facilitator)
        assert created.status_code == 201, created.text

    listed = {row["code"]: row for row in client.get(URL, headers=admin).json()}
    saved = edit(client, admin, {"version": 1, "name": "Renamed"})

    assert listed["startup-flow"]["version"] == 1
    assert listed["startup-flow"]["sessions"] == 3
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == 2
    shared = db.scalars(
        sa.select(Scenario.version).where(
            Scenario.code == "startup-flow", Scenario.owner_session_id.is_(None)
        )
    ).all()
    assert sorted(shared) == [1, 2]


def test_an_edit_without_a_difference_saves_no_version(
    client: TestClient, admin: dict[str, str], game: Game
):
    same = edit(
        client,
        admin,
        {"version": 1, "cards": [{"number": 2, "title": "Card 2", "value": 20}]},
    )

    assert same.status_code == 200, same.text
    assert same.json()["version"] == 1
    assert template(client, admin)["version"] == 1


def test_a_stale_edit_is_refused(client: TestClient, admin: dict[str, str], game: Game):
    assert edit(client, admin, {"version": 1, "name": "First"}).status_code == 200

    stale = edit(client, admin, {"version": 1, "name": "Second"})

    assert stale.status_code == 409
    assert "version 2 is the latest" in stale.json()["error"]["message"]
    assert template(client, admin)["name"] == "First"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"cards": [{"number": 99, "title": "x", "value": 1}]}, "Card ID-99 is not in"),
        (
            {"cards": [{"number": 1, "title": "a", "value": 1}] * 2},
            "Card ID-1 is listed twice",
        ),
        ({"events": [{"code": "nope", "title": "x", "description": "y"}]}, "Event nope is not"),
        (
            {"events": [{"code": "marketing_push", "title": "x", "description": "y"}] * 2},
            "Event marketing_push is listed twice",
        ),
    ],
    ids=["unknown-card", "card-twice", "unknown-event", "event-twice"],
)
def test_an_edit_of_something_outside_the_template_is_refused(
    client: TestClient, admin: dict[str, str], game: Game, body: dict, message: str
):
    refused = edit(client, admin, {"version": 1, **body})

    assert refused.status_code == 422
    assert message in refused.json()["error"]["message"]
    assert template(client, admin)["version"] == 1


@pytest.mark.parametrize(
    "card",
    [
        {"number": 1, "title": "", "value": 1},
        {"number": 1, "title": "x", "value": -1},
        {"number": 1, "title": "x", "value": 10001},
        {"number": 1, "title": "x" * 201, "value": 1},
        {"number": 1, "title": "   ", "value": 1},  # was stored as "" (C1)
        {"number": 1, "title": "Card\x00", "value": 1},  # was a 500 (B4)
    ],
    ids=["empty-title", "negative", "too-much", "long-title", "blank-title", "nul-title"],
)
def test_invalid_card_values_are_refused(
    client: TestClient, admin: dict[str, str], game: Game, card: dict
):
    assert edit(client, admin, {"version": 1, "cards": [card]}).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"name": "   "},
        {"events": [{"code": "marketing_push", "title": "  ", "description": "Text."}]},
        {"events": [{"code": "marketing_push", "title": "Push", "description": "\x00"}]},
    ],
    ids=["blank-name", "blank-event-title", "nul-event-description"],
)
def test_blank_or_control_texts_of_a_template_are_refused(
    client: TestClient, admin: dict[str, str], game: Game, body: dict
):
    refused = edit(client, admin, {"version": 1, **body})

    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "validation_error"
    assert template(client, admin)["version"] == 1


def test_a_template_code_with_a_control_character_is_a_validation_error(
    client: TestClient, admin: dict[str, str]
):
    assert client.get(f"{URL}/startup%00flow", headers=admin).status_code == 422


def test_the_scrum_template_can_be_renamed(client: TestClient, admin: dict[str, str]):
    saved = edit(client, admin, {"version": 1, "name": "LegoScrum 2027"}, code="legoscrum")

    assert saved.status_code == 200, saved.text
    assert (saved.json()["version"], saved.json()["kind"]) == (2, "scrum")
    assert saved.json()["stages"] == []
