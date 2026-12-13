"""Administration (US-28): accounts, sessions and the deletion of personal data."""

import uuid
from typing import cast

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agilesim.api.deps import DbSession, get_admin_service
from agilesim.config import get_settings
from agilesim.services.admin import AdminService
from tests.api.conftest import PASSWORD, register_facilitator
from tests.api.test_game import Game, new_game

pytestmark = pytest.mark.db

ADMIN = "admin@x.com"


@pytest.fixture(autouse=True)
def admin_list(client: TestClient) -> None:
    """AGILESIM_ADMIN_EMAILS for these tests (letter case and spaces do not matter)."""
    settings = get_settings().model_copy(update={"admin_emails": " ADMIN@x.com , boss@x.com"})

    def admin_service(session: DbSession) -> AdminService:
        return AdminService(session, settings)

    cast(FastAPI, client.app).dependency_overrides[get_admin_service] = admin_service


@pytest.fixture
def admin(client: TestClient) -> dict[str, str]:
    return register_facilitator(client, ADMIN)


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db, email="owner@x.com")


def facilitators(client: TestClient, admin: dict[str, str]) -> dict[str, dict]:
    response = client.get("/v1/admin/facilitators", headers=admin)
    assert response.status_code == 200, response.text
    return {row["email"]: row for row in response.json()}


def set_active(client: TestClient, admin: dict[str, str], facilitator_id: str, active: bool):
    url = f"/v1/admin/facilitators/{facilitator_id}/active"
    return client.put(url, json={"active": active}, headers=admin)


# --------------------------------------------------------------------------- who is an admin


def test_me_says_whether_the_facilitator_is_an_administrator(
    client: TestClient, admin: dict[str, str], game: Game
):
    me = client.get("/v1/auth/me", headers=admin)
    owner = client.get("/v1/auth/me", headers=game.facilitator)

    assert me.status_code == 200, me.text
    assert me.json()["email"] == ADMIN
    assert me.json()["display_name"] == "Katsiaryna"
    assert me.json()["is_admin"] is True
    uuid.UUID(me.json()["id"])
    assert owner.json()["is_admin"] is False
    assert client.get("/v1/auth/me", headers=game.player).status_code == 403
    assert client.get("/v1/auth/me").status_code == 401


def test_only_an_administrator_opens_the_administration(client: TestClient, game: Game):
    for method, path in (
        ("GET", "/v1/admin/facilitators"),
        ("GET", "/v1/admin/sessions"),
        ("GET", f"/v1/admin/sessions/{game.session_id}/participants"),
        ("DELETE", f"/v1/admin/sessions/{game.session_id}"),
        ("DELETE", f"/v1/admin/participants/{uuid.uuid4()}"),
    ):
        response = client.request(method, path, headers=game.facilitator)
        assert response.status_code == 403, path
        assert response.json()["error"]["message"] == "Only an administrator can do this"
        assert client.request(method, path, headers=game.player).status_code == 403


# --------------------------------------------------------------------------- accounts


def test_the_administrator_lists_every_account_with_its_sessions(
    client: TestClient, admin: dict[str, str], game: Game
):
    rows = facilitators(client, admin)

    assert set(rows) == {ADMIN, "owner@x.com"}
    owner = rows["owner@x.com"]
    assert (owner["sessions"], owner["is_active"], owner["is_admin"]) == (1, True, False)
    assert (rows[ADMIN]["sessions"], rows[ADMIN]["is_admin"]) == (0, True)
    assert owner["created_at"]


def test_a_disabled_account_stops_working_at_once(
    client: TestClient, admin: dict[str, str], game: Game
):
    owner_id = facilitators(client, admin)["owner@x.com"]["id"]

    disabled = set_active(client, admin, owner_id, False)

    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["is_active"] is False
    old_token = client.get("/v1/sessions", headers=game.facilitator)
    assert old_token.status_code == 401
    assert old_token.json()["error"]["message"] == "This account is disabled"
    login = client.post("/v1/auth/login", json={"email": "owner@x.com", "password": PASSWORD})
    assert login.status_code == 401

    assert set_active(client, admin, owner_id, True).json()["is_active"] is True
    assert client.get("/v1/sessions", headers=game.facilitator).status_code == 200


def test_the_administrator_cannot_switch_off_her_own_account(
    client: TestClient, admin: dict[str, str]
):
    own_id = facilitators(client, admin)[ADMIN]["id"]

    refused = set_active(client, admin, own_id, False)

    assert refused.status_code == 409
    assert set_active(client, admin, own_id, True).status_code == 200  # switching on is harmless
    assert set_active(client, admin, str(uuid.uuid4()), False).status_code == 404


# --------------------------------------------------------------------------- sessions and data


def test_the_administrator_lists_every_session_and_its_participants(
    client: TestClient, admin: dict[str, str], game: Game
):
    sessions = client.get("/v1/admin/sessions", headers=admin)
    participants = client.get(f"/v1/admin/sessions/{game.session_id}/participants", headers=admin)

    assert sessions.status_code == 200, sessions.text
    [row] = sessions.json()
    assert (row["id"], row["name"], row["status"]) == (game.session_id, "Group 1", "running")
    assert (row["facilitator_name"], row["participants"]) == ("Katsiaryna", 1)
    assert participants.json() == [
        {
            "id": participants.json()[0]["id"],
            "display_name": "Anna",
            "team_name": "Alpha",
            "survey_answers": 0,
        }
    ]


def test_deleting_a_participant_keeps_the_moves_without_the_name(
    client: TestClient, db: Session, admin: dict[str, str], game: Game, dice: list[int]
):
    dice.append(6)
    game.roll("analysis")
    game.spend(6, "analysis", 2)  # Anna's spend makes card 6 ready: a movement in her name
    game.client.post(
        "/v1/participants/me/survey", json={"phase": "pre", "confidence": 3}, headers=game.player
    )
    [anna] = client.get(f"/v1/admin/sessions/{game.session_id}/participants", headers=admin).json()
    assert anna["survey_answers"] == 1
    moves = db.scalar(sa.text("SELECT count(*) FROM card_movements"))

    deleted = client.delete(f"/v1/admin/participants/{anna['id']}", headers=admin)

    assert deleted.status_code == 204
    assert db.scalar(sa.text("SELECT count(*) FROM card_movements")) == moves
    named = "SELECT count(*) FROM card_movements WHERE actor_participant_id IS NOT NULL"
    assert db.scalar(sa.text(named)) == 0
    assert db.scalar(sa.text("SELECT count(*) FROM survey_responses")) == 0
    assert db.scalar(sa.text("SELECT count(*) FROM dice_rolls WHERE rolled_by IS NULL")) == 1
    remaining = client.get(f"/v1/admin/sessions/{game.session_id}/participants", headers=admin)
    assert remaining.json() == []
    again = client.delete(f"/v1/admin/participants/{anna['id']}", headers=admin)
    assert again.status_code == 404


def test_only_a_finished_session_can_be_deleted(
    client: TestClient, db: Session, admin: dict[str, str], game: Game
):
    url = f"/v1/admin/sessions/{game.session_id}"
    running = client.delete(url, headers=admin)
    assert running.status_code == 409
    assert running.json()["error"]["message"] == "Only a finished session can be deleted"

    for _ in range(8):
        game.next_day()
    deleted = client.delete(url, headers=admin)

    assert deleted.status_code == 204
    assert client.get("/v1/admin/sessions", headers=admin).json() == []
    for table in (
        "teams",
        "participants",
        "cards",
        "card_movements",
        "game_events",
        "game_event_teams",
    ):
        assert db.scalar(sa.text(f"SELECT count(*) FROM {table}")) == 0, table  # noqa: S608
    # The session's private card list (0017) went with it; the template stays.
    private = "SELECT count(*) FROM scenarios WHERE owner_session_id IS NOT NULL"
    assert db.scalar(sa.text(private)) == 0
    assert client.delete(url, headers=admin).status_code == 404
