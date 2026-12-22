"""The in-process hub: session id -> the open event streams of that session.

Everything here runs on the event loop of the process (the listener and the streams are tasks of
the same loop), so no lock is needed. A stream reads its changes from a bounded queue: a client
that does not keep up must not make the process buffer without limit, so on overflow its waiting
changes are dropped and it is told to ``resync`` (check its version once, which reloads
whatever changed).
"""

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Self

from agilesim.config import get_settings

logger = logging.getLogger(__name__)

CHANNEL = "agilesim_live"
SCOPE_TEAM = "team"
SCOPE_SESSION = "session"
SCOPES = frozenset({SCOPE_TEAM, SCOPE_SESSION})


@dataclass(frozen=True, slots=True)
class LiveChange:
    """A team or a session got a new ``state_version`` (one notification of 0019)."""

    scope: str
    id: uuid.UUID
    session_id: uuid.UUID
    version: int | None = None  # the new state_version (0021)

    @classmethod
    def from_payload(cls, payload: str) -> Self | None:
        """The change a notification announces; None for a payload that is not one."""
        try:
            data = json.loads(payload)
            scope = data["scope"]
            if scope not in SCOPES:
                return None
            version = data.get("version")
            return cls(
                scope,
                uuid.UUID(str(data["id"])),
                uuid.UUID(str(data["session_id"])),
                int(version) if version is not None else None,
            )
        except (ValueError, KeyError, TypeError):
            return None


@dataclass(frozen=True, slots=True)
class Resync:
    """Changes were lost for this stream: the client must check its version once."""


RESYNC = Resync()

type LiveItem = LiveChange | Resync


class Subscription:
    """One open event stream of a session: its queue of changes."""

    def __init__(self, hub: "LiveHub", session_id: uuid.UUID, queue_size: int) -> None:
        self.session_id = session_id
        self._hub = hub
        self._queue: asyncio.Queue[LiveItem] = asyncio.Queue(maxsize=queue_size)

    def offer(self, item: LiveItem) -> None:
        try:
            self._queue.put_nowait(item)
        except asyncio.QueueFull:
            # The waiting changes are worth nothing once one is lost: the client's next version
            # check sees all of them at once.
            while not self._queue.empty():
                self._queue.get_nowait()
            self._queue.put_nowait(RESYNC)

    async def next(self, timeout: float) -> LiveItem | None:
        """The next change, or None when none came within ``timeout`` seconds."""
        try:
            async with asyncio.timeout(timeout):
                return await self._queue.get()
        except TimeoutError:
            return None

    def close(self) -> None:
        self._hub.unsubscribe(self)


class LiveHub:
    def __init__(self, queue_size: int = 100) -> None:
        self._queue_size = queue_size
        self._by_session: dict[uuid.UUID, set[Subscription]] = {}

    def subscribe(self, session_id: uuid.UUID) -> Subscription:
        subscription = Subscription(self, session_id, self._queue_size)
        self._by_session.setdefault(session_id, set()).add(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        subscriptions = self._by_session.get(subscription.session_id)
        if subscriptions is None:
            return
        subscriptions.discard(subscription)
        if not subscriptions:
            del self._by_session[subscription.session_id]

    def publish(self, change: LiveChange) -> int:
        """Hand the change to every stream of its session; returns how many there are."""
        subscriptions = tuple(self._by_session.get(change.session_id, ()))
        for subscription in subscriptions:
            subscription.offer(change)
        return len(subscriptions)

    def publish_payload(self, payload: str) -> int:
        change = LiveChange.from_payload(payload)
        if change is None:
            logger.warning("live: ignored a notification that is not a change: %r", payload[:200])
            return 0
        return self.publish(change)

    def resync_all(self) -> None:
        """Tell every stream to check its version: notifications may have been missed (the
        listener was disconnected for a while)."""
        for subscriptions in tuple(self._by_session.values()):
            for subscription in tuple(subscriptions):
                subscription.offer(RESYNC)

    def count(self, session_id: uuid.UUID | None = None) -> int:
        """Open streams of one session, or of all sessions."""
        if session_id is not None:
            return len(self._by_session.get(session_id, ()))
        return sum(len(subscriptions) for subscriptions in self._by_session.values())


@lru_cache
def get_live_hub() -> LiveHub:
    """The hub of this process: the listener publishes to it, the streams subscribe to it."""
    return LiveHub(get_settings().live_queue_size)
