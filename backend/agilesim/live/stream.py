"""The event stream of one caller: what it may see of its session's changes, in SSE format.

    event: ready      data: {"session_id": "...", "retry_ms": 3000}   (first, once)
    event: change     data: {"scope": "team" | "session", "id": "...", "version": 4711}
    event: resync     data: {}                                         (changes were lost)
    : ping                                                             (a comment, regularly)

The data carry no game state, only the new version number: the browser reloads what depends on
the team or on the session, so the stream needs no access rules beyond who may see which team
changed.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field

from agilesim.live.hub import SCOPE_SESSION, LiveChange, LiveHub, Resync

PING = ": ping\n\n"
RESYNC_EVENT = "event: resync\ndata: {}\n\n"


def sse_event(name: str, data: dict[str, object]) -> str:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


class LeftSessionError(Exception):
    """The player no longer belongs to the session: the stream ends."""


type TeamLookup = Callable[[], Awaitable[uuid.UUID | None]]


@dataclass(slots=True)
class Audience:
    """Which changes of the session a caller sees.

    The facilitator sees all of them. A player sees the session's changes and those of their
    own team. The team can change while the stream is open (the facilitator assigns or moves a
    player); that change is a participant update, which bumps the session. So after a session
    change the team is looked up again, but only when a change of another team arrives, which
    keeps the database out of the common case.
    """

    session_id: uuid.UUID
    team_id: uuid.UUID | None = None
    lookup_team: TeamLookup | None = None  # None: the facilitator, who sees every team
    stale: bool = field(default=False, init=False)

    async def sees(self, change: LiveChange) -> bool:
        if change.session_id != self.session_id:
            return False
        if change.scope == SCOPE_SESSION:
            self.stale = True
            return True
        lookup = self.lookup_team
        if lookup is None or change.id == self.team_id:
            return True
        if not self.stale:
            return False
        self.stale = False
        self.team_id = await lookup()  # may raise LeftSessionError
        return change.id == self.team_id


async def live_events(
    hub: LiveHub,
    audience: Audience,
    *,
    ping_seconds: float,
    max_seconds: float,
    retry_ms: int,
) -> AsyncIterator[str]:
    """The stream: subscribed only while it runs, so a stream that never starts leaves nothing."""
    subscription = hub.subscribe(audience.session_id)
    try:
        yield sse_event("ready", {"session_id": str(audience.session_id), "retry_ms": retry_ms})
        loop = asyncio.get_running_loop()
        end = loop.time() + max_seconds
        next_ping = loop.time() + ping_seconds
        while True:
            now = loop.time()
            if now >= end:
                return  # the browser reconnects
            if now >= next_ping:
                yield PING
                next_ping = now + ping_seconds
                continue
            item = await subscription.next(min(end, next_ping) - now)
            if item is None:
                continue
            if isinstance(item, Resync):
                yield RESYNC_EVENT
            elif await audience.sees(item):
                data: dict[str, object] = {"scope": item.scope, "id": str(item.id)}
                if item.version is not None:
                    data["version"] = item.version
                yield sse_event("change", data)
    except LeftSessionError:
        return
    finally:
        subscription.close()
