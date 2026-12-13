"""Live notifications (0019): a committed version change is announced on ``agilesim_live``.

A notification is delivered only at commit, so these tests commit real rows (and remove them)
instead of using the rolled-back session of the other tests. A separate autocommit connection
listens, as the API's listener does.
"""

import asyncio
import contextlib
import json
import uuid
from collections.abc import Callable, Iterator

import psycopg
import pytest
import sqlalchemy as sa
from sqlalchemy import Engine

from agilesim.db.session import libpq_url
from agilesim.live.hub import LiveChange, LiveHub, LiveItem
from agilesim.live.listener import LiveListener
from tests.db.factories import ARGON2_SAMPLE, new_code

pytestmark = pytest.mark.db


@pytest.fixture
def committed_team(engine: Engine) -> Iterator[tuple[uuid.UUID, uuid.UUID]]:
    """A committed session with team Alpha: (session id, team id); deleted afterwards."""
    with engine.begin() as connection:
        facilitator_id = connection.scalar(
            sa.text(
                "INSERT INTO facilitators (email, display_name, password_hash) "
                "VALUES (:email, 'Live', :hash) RETURNING id"
            ),
            {"email": f"live-{uuid.uuid4().hex[:8]}@example.com", "hash": ARGON2_SAMPLE},
        )
        session_id = connection.scalar(
            sa.text(
                "INSERT INTO game_sessions (facilitator_id, scenario_id, name, join_code) "
                "SELECT :facilitator, id, 'Live', :code FROM scenarios "
                "WHERE code = 'startup-flow' AND version = 1 AND owner_session_id IS NULL "
                "RETURNING id"
            ),
            {"facilitator": facilitator_id, "code": new_code()},
        )
        team_id = connection.scalar(
            sa.text("INSERT INTO teams (session_id, name) VALUES (:session, 'Alpha') RETURNING id"),
            {"session": session_id},
        )
    assert isinstance(session_id, uuid.UUID)
    assert isinstance(team_id, uuid.UUID)
    try:
        yield session_id, team_id
    finally:
        with engine.begin() as connection:
            connection.execute(
                sa.text("DELETE FROM game_sessions WHERE id = :id"), {"id": session_id}
            )
            connection.execute(
                sa.text("DELETE FROM facilitators WHERE id = :id"), {"id": facilitator_id}
            )


def announced(database_url: str, action: Callable[[], None]) -> list[dict[str, str]]:
    """The notifications on ``agilesim_live`` while ``action`` runs (collected for 1 s)."""
    with psycopg.connect(libpq_url(database_url), autocommit=True) as listener:
        listener.execute("LISTEN agilesim_live")
        action()
        return [json.loads(notify.payload) for notify in listener.notifies(timeout=1.0)]


def run(engine: Engine, *statements: str, **params: object) -> Callable[[], None]:
    """The statements in one committed transaction."""

    def action() -> None:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(sa.text(statement), params)

    return action


def team_note(session_id: uuid.UUID, team_id: uuid.UUID) -> dict[str, str]:
    return {"scope": "team", "id": str(team_id), "session_id": str(session_id)}


def session_note(session_id: uuid.UUID) -> dict[str, str]:
    return {"scope": "session", "id": str(session_id), "session_id": str(session_id)}


def test_closing_a_team_day_sends_a_team_notification_once_per_transaction(
    engine: Engine, database_url: str, committed_team: tuple[uuid.UUID, uuid.UUID]
) -> None:
    session_id, team_id = committed_team

    # The version comes from the BEFORE trigger teams_play_version, not from the SET list.
    notes = announced(
        database_url,
        run(
            engine,
            "UPDATE teams SET current_day = 1 WHERE id = :team",
            "UPDATE teams SET current_day = 2 WHERE id = :team",
            team=team_id,
        ),
    )

    assert notes == [team_note(session_id, team_id)]


def test_pausing_a_session_sends_a_session_notification(
    engine: Engine, database_url: str, committed_team: tuple[uuid.UUID, uuid.UUID]
) -> None:
    session_id, _ = committed_team

    # The version comes from the BEFORE trigger game_sessions_state_version.
    notes = announced(
        database_url,
        run(engine, "UPDATE game_sessions SET paused_at = now() WHERE id = :id", id=session_id),
    )

    assert notes == [session_note(session_id)]


def test_a_board_change_sends_a_team_notification(
    engine: Engine, database_url: str, committed_team: tuple[uuid.UUID, uuid.UUID]
) -> None:
    session_id, team_id = committed_team

    # bump_team_version() and the other AFTER triggers set the version in the SET list.
    notes = announced(
        database_url,
        run(
            engine,
            "UPDATE teams SET state_version = nextval('state_version_seq') WHERE id = :team",
            team=team_id,
        ),
    )

    assert notes == [team_note(session_id, team_id)]


def test_a_new_team_is_announced_by_its_session(
    engine: Engine, database_url: str, committed_team: tuple[uuid.UUID, uuid.UUID]
) -> None:
    session_id, _ = committed_team

    notes = announced(
        database_url,
        run(engine, "INSERT INTO teams (session_id, name) VALUES (:id, 'Beta')", id=session_id),
    )

    assert notes == [session_note(session_id)]


def test_a_rolled_back_change_announces_nothing(
    engine: Engine, database_url: str, committed_team: tuple[uuid.UUID, uuid.UUID]
) -> None:
    session_id, _ = committed_team

    def rolled_back() -> None:
        with engine.connect() as connection:
            connection.execute(
                sa.text("UPDATE game_sessions SET paused_at = now() WHERE id = :id"),
                {"id": session_id},
            )
            connection.rollback()

    assert announced(database_url, rolled_back) == []


def test_a_change_that_keeps_the_version_announces_nothing(
    engine: Engine, database_url: str, committed_team: tuple[uuid.UUID, uuid.UUID]
) -> None:
    _, team_id = committed_team

    notes = announced(
        database_url, run(engine, "UPDATE teams SET name = 'Gamma' WHERE id = :id", id=team_id)
    )

    assert notes == []


def test_the_listener_hands_a_committed_change_to_the_streams_of_its_session(
    engine: Engine, database_url: str, committed_team: tuple[uuid.UUID, uuid.UUID]
) -> None:
    session_id, team_id = committed_team
    close_day = run(engine, "UPDATE teams SET current_day = 1 WHERE id = :team", team=team_id)

    async def scenario() -> LiveItem | None:
        hub = LiveHub()
        subscription = hub.subscribe(session_id)
        listener = LiveListener(database_url, hub)
        task = asyncio.create_task(listener.run())
        try:
            await asyncio.wait_for(listener.listening.wait(), timeout=10)
            await asyncio.to_thread(close_day)
            return await subscription.next(timeout=10)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    assert asyncio.run(scenario()) == LiveChange("team", team_id, session_id)
