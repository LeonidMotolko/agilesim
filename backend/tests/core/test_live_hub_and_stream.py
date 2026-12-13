"""Live updates inside the process: the hub, the event stream and the listener's reconnects."""

import asyncio
import contextlib
import time
import uuid
from collections.abc import Sequence

import pytest

from agilesim.config import get_settings
from agilesim.db.session import libpq_url
from agilesim.live.hub import RESYNC, LiveChange, LiveHub, LiveItem, Subscription
from agilesim.live.listener import ListenerControl, LiveListener
from agilesim.live.stream import (
    PING,
    RESYNC_EVENT,
    Audience,
    LeftSessionError,
    TeamLookup,
    live_events,
)

SESSION = uuid.uuid4()
OTHER_SESSION = uuid.uuid4()
ALPHA = uuid.uuid4()
BETA = uuid.uuid4()


def team_change(team: uuid.UUID, session: uuid.UUID = SESSION) -> LiveChange:
    return LiveChange("team", team, session)


def session_change(session: uuid.UUID = SESSION) -> LiveChange:
    return LiveChange("session", session, session)


def change_event(change: LiveChange) -> str:
    return f'event: change\ndata: {{"scope": "{change.scope}", "id": "{change.id}"}}\n\n'


async def waiting(subscription: Subscription) -> list[LiveItem]:
    """Everything the stream has waiting now."""
    items: list[LiveItem] = []
    while (item := await subscription.next(0.01)) is not None:
        items.append(item)
    return items


# --------------------------------------------------------------------------- hub


def test_a_change_reaches_every_stream_of_its_session_and_no_other() -> None:
    async def scenario() -> None:
        hub = LiveHub()
        first, second = hub.subscribe(SESSION), hub.subscribe(SESSION)
        elsewhere = hub.subscribe(OTHER_SESSION)

        reached = hub.publish(team_change(ALPHA))

        assert reached == 2
        assert await waiting(first) == [team_change(ALPHA)]
        assert await waiting(second) == [team_change(ALPHA)]
        assert await waiting(elsewhere) == []

    asyncio.run(scenario())


def test_a_closed_stream_leaves_the_hub() -> None:
    hub = LiveHub()
    subscription = hub.subscribe(SESSION)
    hub.subscribe(OTHER_SESSION)

    subscription.close()
    subscription.close()  # twice changes nothing

    assert hub.count(SESSION) == 0
    assert hub.count() == 1
    assert hub.publish(session_change()) == 0


def test_a_stream_that_falls_behind_gets_resync_instead_of_its_old_changes() -> None:
    async def scenario() -> None:
        hub = LiveHub(queue_size=2)
        subscription = hub.subscribe(SESSION)

        for team in (ALPHA, BETA, uuid.uuid4()):  # one more than fits
            hub.publish(team_change(team))
        hub.publish(session_change())

        assert await waiting(subscription) == [RESYNC, session_change()]

    asyncio.run(scenario())


def test_resync_all_reaches_every_open_stream() -> None:
    async def scenario() -> None:
        hub = LiveHub()
        streams = [hub.subscribe(SESSION), hub.subscribe(OTHER_SESSION)]

        hub.resync_all()

        assert [await waiting(stream) for stream in streams] == [[RESYNC], [RESYNC]]

    asyncio.run(scenario())


def test_a_notification_of_the_database_becomes_a_change() -> None:
    # json_build_object() writes " : " between key and value
    payload = f'{{"scope" : "team", "id" : "{ALPHA}", "session_id" : "{SESSION}"}}'

    assert LiveChange.from_payload(payload) == team_change(ALPHA)


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        "5",
        "[]",
        '{"scope": "team"}',
        f'{{"scope": "card", "id": "{ALPHA}", "session_id": "{SESSION}"}}',
        f'{{"scope": "team", "id": "alpha", "session_id": "{SESSION}"}}',
    ],
)
def test_a_payload_that_is_no_change_is_ignored(payload: str) -> None:
    hub = LiveHub()
    hub.subscribe(SESSION)

    assert LiveChange.from_payload(payload) is None
    assert hub.publish_payload(payload) == 0


# --------------------------------------------------------------------------- stream


async def run_stream(
    hub: LiveHub,
    audience: Audience,
    changes: Sequence[LiveChange] = (),
    *,
    ping_seconds: float = 10.0,
    max_seconds: float = 0.2,
) -> list[str]:
    """The whole stream; ``changes`` are published once it has subscribed (after "ready")."""
    events = live_events(
        hub, audience, ping_seconds=ping_seconds, max_seconds=max_seconds, retry_ms=3000
    )
    chunks = [await anext(events)]
    for change in changes:
        hub.publish(change)
    chunks.extend([chunk async for chunk in events])
    return chunks


def lookup_returning(team: uuid.UUID | None, calls: list[int]) -> TeamLookup:
    async def lookup() -> uuid.UUID | None:
        calls.append(1)
        return team

    return lookup


def test_the_stream_starts_with_ready_and_ends_after_its_time() -> None:
    hub = LiveHub()
    started = time.monotonic()

    chunks = asyncio.run(run_stream(hub, Audience(SESSION), max_seconds=0.2))

    assert chunks == [f'event: ready\ndata: {{"session_id": "{SESSION}", "retry_ms": 3000}}\n\n']
    assert 0.15 < time.monotonic() - started < 2
    assert hub.count() == 0


def test_the_facilitator_sees_every_change_of_the_session() -> None:
    changes = [team_change(ALPHA), team_change(BETA), session_change()]

    chunks = asyncio.run(run_stream(LiveHub(), Audience(SESSION), changes))

    assert chunks[1:] == [change_event(change) for change in changes]


def test_a_player_sees_the_session_and_their_own_team_only() -> None:
    calls: list[int] = []
    audience = Audience(SESSION, ALPHA, lookup_returning(ALPHA, calls))
    changes = [team_change(ALPHA), team_change(BETA), session_change()]

    chunks = asyncio.run(run_stream(LiveHub(), audience, changes))

    assert chunks[1:] == [change_event(team_change(ALPHA)), change_event(session_change())]
    assert calls == []  # no session change came before the other team's change


def test_a_player_moved_to_another_team_follows_it_after_the_session_change() -> None:
    calls: list[int] = []
    audience = Audience(SESSION, ALPHA, lookup_returning(BETA, calls))
    changes = [session_change(), team_change(BETA), team_change(ALPHA), team_change(BETA)]

    chunks = asyncio.run(run_stream(LiveHub(), audience, changes))

    assert chunks[1:] == [
        change_event(session_change()),
        change_event(team_change(BETA)),
        change_event(team_change(BETA)),
    ]
    assert calls == [1]  # looked up once, after the session change


def test_a_player_without_a_team_sees_the_team_they_were_given() -> None:
    calls: list[int] = []
    audience = Audience(SESSION, None, lookup_returning(ALPHA, calls))

    chunks = asyncio.run(
        run_stream(LiveHub(), audience, [team_change(ALPHA), session_change(), team_change(ALPHA)])
    )

    assert chunks[1:] == [change_event(session_change()), change_event(team_change(ALPHA))]


def test_the_stream_of_a_player_who_left_the_session_ends() -> None:
    async def gone() -> uuid.UUID | None:
        raise LeftSessionError

    hub = LiveHub()
    started = time.monotonic()

    chunks = asyncio.run(
        run_stream(
            hub,
            Audience(SESSION, ALPHA, gone),
            [session_change(), team_change(BETA)],
            max_seconds=30,
        )
    )

    assert chunks[1:] == [change_event(session_change())]
    assert time.monotonic() - started < 5
    assert hub.count() == 0


def test_a_change_of_another_session_is_never_shown() -> None:
    audience = Audience(SESSION)

    assert asyncio.run(audience.sees(team_change(ALPHA, OTHER_SESSION))) is False


def test_pings_keep_an_idle_stream_open() -> None:
    chunks = asyncio.run(
        run_stream(LiveHub(), Audience(SESSION), ping_seconds=0.05, max_seconds=0.3)
    )

    assert chunks.count(PING) >= 2
    assert set(chunks[1:]) == {PING}


def test_a_stream_that_fell_behind_is_told_to_resync() -> None:
    hub = LiveHub(queue_size=1)

    chunks = asyncio.run(run_stream(hub, Audience(SESSION), [team_change(ALPHA)] * 3))

    assert chunks[1:] == [RESYNC_EVENT]


def test_a_stream_whose_client_left_leaves_the_hub() -> None:
    async def scenario() -> None:
        hub = LiveHub()
        events = live_events(hub, Audience(SESSION), ping_seconds=10, max_seconds=60, retry_ms=3000)
        await anext(events)

        async def next_chunk() -> str:
            return await anext(events)

        reading = asyncio.create_task(next_chunk())
        await asyncio.sleep(0.01)
        assert hub.count(SESSION) == 1

        reading.cancel()  # what Starlette does when the client disconnects
        with contextlib.suppress(asyncio.CancelledError):
            await reading

        assert hub.count() == 0

    asyncio.run(scenario())


# --------------------------------------------------------------------------- listener


def test_the_listener_needs_the_plain_postgresql_url() -> None:
    assert libpq_url("postgresql+psycopg://app:pw@db:5432/agilesim") == (
        "postgresql://app:pw@db:5432/agilesim"
    )
    assert libpq_url("postgres://app@db/agilesim") == "postgresql://app@db/agilesim"
    assert libpq_url("postgresql://app@db/agilesim") == "postgresql://app@db/agilesim"
    assert libpq_url("sqlite:///x.db") == "sqlite:///x.db"


class FlakyListener(LiveListener):
    """Fails four times, listens once (one change arrives, then the connection is lost), and
    listens again until cancelled. Pauses are recorded instead of waited."""

    def __init__(self, hub: LiveHub) -> None:
        super().__init__("postgresql+psycopg://app@db/agilesim", hub, min_retry=1, max_retry=4)
        self.attempts = 0
        self.pauses: list[float] = []

    async def _listen(self) -> None:
        self.attempts += 1
        if self.attempts <= 4:
            raise OSError("connection refused")
        self._on_listening()
        if self.attempts == 5:
            self._hub.publish(team_change(ALPHA))
            raise OSError("connection lost")
        await asyncio.Event().wait()

    async def _pause(self, seconds: float) -> None:
        self.pauses.append(seconds)


def test_the_listener_reconnects_with_growing_pauses_and_resyncs_the_streams() -> None:
    async def scenario() -> tuple[FlakyListener, list[LiveItem]]:
        hub = LiveHub()
        subscription = hub.subscribe(SESSION)
        listener = FlakyListener(hub)
        task = asyncio.create_task(listener.run())
        for _ in range(100):
            if listener.attempts == 6 and listener.listening.is_set():
                break
            await asyncio.sleep(0)
        items = await waiting(subscription)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        return listener, items

    listener, items = asyncio.run(scenario())

    assert listener.attempts == 6
    # 1, 2, 4, then capped at 4; back to 1 after a connection that worked
    assert listener.pauses == [1, 2, 4, 4, 1]
    # the change of the first connection, then a resync for what the gap may have lost
    assert items == [team_change(ALPHA), RESYNC]


def test_no_listener_runs_without_a_database_url_or_when_switched_off() -> None:
    settings = get_settings()

    async def scenario() -> list[bool]:
        seen: list[bool] = []
        for update in (
            {"database_url": None, "live_enabled": True},
            {"database_url": "postgresql://app@db/agilesim", "live_enabled": False},
        ):
            control = ListenerControl()
            control.acquire(settings.model_copy(update=update))
            seen.append(control.running)
            await control.release()
        return seen

    assert asyncio.run(scenario()) == [False, False]


def test_the_listener_runs_once_however_many_apps_start_it(monkeypatch: pytest.MonkeyPatch):
    started: list[LiveListener] = []

    async def run_until_cancelled(self: LiveListener) -> None:
        started.append(self)
        await asyncio.Event().wait()

    monkeypatch.setattr(LiveListener, "run", run_until_cancelled)
    settings = get_settings().model_copy(
        update={"database_url": "postgresql://app@db/agilesim", "live_enabled": True}
    )

    async def scenario() -> list[bool]:
        control = ListenerControl()
        control.acquire(settings)  # the site
        control.acquire(settings)  # the API app, should its lifespan ever run as well
        await asyncio.sleep(0)
        running = [control.running]
        await control.release()
        running.append(control.running)
        await control.release()
        running.append(control.running)
        return running

    assert asyncio.run(scenario()) == [True, True, False]
    assert len(started) == 1
