"""The event stream GET /v1/sessions/{id}/live: access, format and what each caller sees.

The TestClient hands a response over only when its body has ended, so the streams here are
short (``live_max_seconds``) and the changes are published by a scripted hub the moment the
stream subscribes. The way from a committed change to the hub is tested in
tests/db/test_live_notifications.py.
"""

import json
import uuid
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agilesim.api.deps import get_session_opener
from agilesim.config import get_settings
from agilesim.db.models import Facilitator
from agilesim.live.hub import LiveChange, LiveHub, Subscription, get_live_hub
from tests.api.conftest import create_session, create_team, join, register_facilitator
from tests.api.test_game import Game, two_teams

pytestmark = pytest.mark.db

PING = ": ping\n\n"


class ScriptedHub(LiveHub):
    """Publishes ``script`` as soon as a stream subscribes; ``on_subscribe`` runs first."""

    def __init__(self, queue_size: int = 10) -> None:
        super().__init__(queue_size)
        self.script: list[LiveChange] = []
        self.on_subscribe: Callable[[], None] | None = None
        self.subscribed = 0

    def subscribe(self, session_id: uuid.UUID) -> Subscription:
        subscription = super().subscribe(session_id)
        self.subscribed += 1
        if self.on_subscribe is not None:
            self.on_subscribe()
        for change in self.script:
            self.publish(change)
        return subscription


@dataclass
class Live:
    client: TestClient
    app: FastAPI
    hub: ScriptedHub = field(default_factory=ScriptedHub)

    def stream(self, session_id: str, headers: dict[str, str] | None = None):
        return self.client.get(f"/v1/sessions/{session_id}/live", headers=headers or {})


@pytest.fixture
def live(client: TestClient) -> Live:
    app = client.app
    assert isinstance(app, FastAPI)
    setup = Live(client, app)
    settings = get_settings().model_copy(
        update={"live_ping_seconds": 0.1, "live_max_seconds": 0.35}
    )
    app.dependency_overrides[get_live_hub] = lambda: setup.hub
    app.dependency_overrides[get_settings] = lambda: settings
    return setup


@pytest.fixture
def teams(client: TestClient, db: Session) -> tuple[Game, Game]:
    return two_teams(client, db)


def events(body: str) -> list[tuple[str, dict]]:
    """The named events of a stream body, in order (comments left out)."""
    found: list[tuple[str, dict]] = []
    for block in body.split("\n\n"):
        lines = block.split("\n")
        if lines[0].startswith("event: "):
            assert len(lines) == 2, block  # exactly one data line
            assert lines[1].startswith("data: "), block
            found.append((lines[0].removeprefix("event: "), json.loads(lines[1][6:])))
    return found


def change(scope: str, id_: str) -> tuple[str, dict]:
    return ("change", {"scope": scope, "id": id_})


def team(game: Game) -> LiveChange:
    return LiveChange("team", uuid.UUID(game.team_id), uuid.UUID(game.session_id))


def session(game: Game) -> LiveChange:
    session_id = uuid.UUID(game.session_id)
    return LiveChange("session", session_id, session_id)


def test_the_stream_starts_with_ready_and_is_never_buffered(live: Live, teams: tuple[Game, Game]):
    alpha, _ = teams

    response = live.stream(alpha.session_id, alpha.facilitator)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.headers["connection"] == "keep-alive"
    assert response.headers["x-content-type-options"] == "nosniff"  # the middleware passes it
    assert response.text.startswith(
        f'event: ready\ndata: {{"session_id": "{alpha.session_id}", "retry_ms": 3000}}\n\n'
    )
    assert PING in response.text  # every 0.1 s here, 15 s by default
    assert live.hub.count() == 0  # the ended stream left the hub


def test_the_facilitator_gets_the_changes_of_every_team_and_of_the_session(
    live: Live, teams: tuple[Game, Game]
):
    alpha, beta = teams
    live.hub.script = [team(alpha), team(beta), session(alpha)]

    response = live.stream(alpha.session_id, alpha.facilitator)

    assert events(response.text)[1:] == [
        change("team", alpha.team_id),
        change("team", beta.team_id),
        change("session", alpha.session_id),
    ]


def test_a_player_gets_the_session_and_their_own_team_only(live: Live, teams: tuple[Game, Game]):
    alpha, beta = teams
    live.hub.script = [team(alpha), team(beta), session(alpha)]

    response = live.stream(alpha.session_id, beta.player)

    assert events(response.text)[1:] == [
        change("team", beta.team_id),
        change("session", alpha.session_id),
    ]


def test_a_player_moved_to_another_team_follows_it(
    live: Live, teams: tuple[Game, Game], db: Session
):
    alpha, beta = teams

    def move_anna_to_beta() -> None:  # the facilitator reassigns her while the stream runs
        db.execute(
            sa.text("UPDATE participants SET team_id = :team WHERE display_name = 'Anna'"),
            {"team": beta.team_id},
        )

    live.hub.on_subscribe = move_anna_to_beta
    live.hub.script = [session(alpha), team(beta), team(alpha)]

    response = live.stream(alpha.session_id, alpha.player)

    assert events(response.text)[1:] == [
        change("session", alpha.session_id),
        change("team", beta.team_id),
    ]


def test_the_stream_of_a_removed_player_ends(live: Live, teams: tuple[Game, Game], db: Session):
    alpha, beta = teams

    def remove_anna() -> None:
        db.execute(sa.text("DELETE FROM participants WHERE display_name = 'Anna'"))

    live.hub.on_subscribe = remove_anna
    live.hub.script = [session(alpha), team(beta), team(alpha)]

    response = live.stream(alpha.session_id, alpha.player)

    assert events(response.text)[1:] == [change("session", alpha.session_id)]


def test_a_stream_that_falls_behind_is_told_to_resync(client: TestClient, teams: tuple[Game, Game]):
    alpha, _ = teams
    app = client.app
    assert isinstance(app, FastAPI)
    hub = ScriptedHub(queue_size=2)
    hub.script = [team(alpha)] * 5
    settings = get_settings().model_copy(update={"live_max_seconds": 0.2})
    app.dependency_overrides[get_live_hub] = lambda: hub
    app.dependency_overrides[get_settings] = lambda: settings

    response = client.get(f"/v1/sessions/{alpha.session_id}/live", headers=alpha.facilitator)

    assert events(response.text)[1:] == [("resync", {})]


def test_the_stream_holds_no_database_session_while_it_runs(live: Live, teams: tuple[Game, Game]):
    alpha, _ = teams
    opener = live.app.dependency_overrides[get_session_opener]()
    open_now: list[int] = [0]
    opened: list[int] = []
    at_subscribe: list[int] = []

    @contextmanager
    def tracked() -> Generator[Session]:
        open_now[0] += 1
        opened.append(1)
        try:
            with opener() as db:
                yield db
        finally:
            open_now[0] -= 1

    def opener_dependency() -> Callable[[], AbstractContextManager[Session]]:
        return tracked

    live.app.dependency_overrides[get_session_opener] = opener_dependency
    live.hub.on_subscribe = lambda: at_subscribe.append(open_now[0])

    response = live.stream(alpha.session_id, alpha.player)

    assert response.status_code == 200
    assert opened == [1]  # one short session for the access check
    assert at_subscribe == [0]  # and it was closed before the stream began


def test_the_stream_needs_a_token(live: Live, teams: tuple[Game, Game]):
    alpha, _ = teams

    assert live.stream(alpha.session_id).status_code == 401
    assert live.hub.subscribed == 0


def test_another_facilitator_is_refused(live: Live, teams: tuple[Game, Game]):
    alpha, _ = teams
    other = register_facilitator(live.client, "other@x.com")

    assert live.stream(alpha.session_id, other).status_code == 403
    assert live.hub.subscribed == 0


def test_a_disabled_facilitator_is_refused(live: Live, teams: tuple[Game, Game], db: Session):
    alpha, _ = teams
    # Through the ORM: the session's identity map holds the account and would hide a SQL update.
    facilitator = db.scalars(sa.select(Facilitator).where(Facilitator.email == "f@x.com")).one()
    facilitator.is_active = False

    assert live.stream(alpha.session_id, alpha.facilitator).status_code == 401
    assert live.hub.subscribed == 0


def test_an_unknown_session_is_not_found(live: Live, teams: tuple[Game, Game]):
    alpha, _ = teams

    assert live.stream(str(uuid.uuid4()), alpha.facilitator).status_code == 404
    assert live.hub.subscribed == 0


def test_a_player_of_another_session_is_refused(live: Live, teams: tuple[Game, Game]):
    alpha, _ = teams
    other = create_session(live.client, alpha.facilitator, "Group 2")
    other_team = create_team(live.client, alpha.facilitator, other["id"], "Gamma")
    stranger = join(live.client, other["join_code"], "Gleb", other_team["id"])
    headers = {"Authorization": f"Bearer {stranger['access_token']}"}

    assert live.stream(alpha.session_id, headers).status_code == 403
    assert live.stream(other["id"], headers).status_code == 200  # their own session is fine
    assert live.hub.subscribed == 1
