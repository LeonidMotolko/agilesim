"""The listener: one ``LISTEN agilesim_live`` connection per process, feeding the hub.

It uses its own psycopg connection, outside the SQLAlchemy pool: it is held for as long as the
process runs and waits for notifications, which a pooled connection must never do. When the
connection fails it reconnects after 1, 2, 4 ... 30 s and tells every open stream to resync,
because the notifications of the gap are lost.

The listener belongs to the process, not to an application object. The API app starts it in its
lifespan; when the API is mounted in the all-in-one site (``agilesim.site``), Starlette does not
run the lifespan of a mounted app, so the site starts it in its own. A use count makes sure it
runs once, whoever starts it.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI

from agilesim.config import Settings, get_settings
from agilesim.db.session import libpq_url
from agilesim.live.hub import LiveHub, get_live_hub

logger = logging.getLogger(__name__)

MIN_RETRY_SECONDS = 1.0
MAX_RETRY_SECONDS = 30.0


class LiveListener:
    def __init__(
        self,
        url: str,
        hub: LiveHub,
        *,
        min_retry: float = MIN_RETRY_SECONDS,
        max_retry: float = MAX_RETRY_SECONDS,
    ) -> None:
        self._url = libpq_url(url)
        self._hub = hub
        self._min_retry = min_retry
        self._max_retry = max_retry
        self._retry = min_retry
        self._listened = False
        self.listening = asyncio.Event()

    async def run(self) -> None:
        """Listen until cancelled; every failure is logged and followed by a reconnect."""
        while True:
            try:
                await self._listen()
                logger.warning("live: the notification connection was closed")
            except Exception:
                logger.warning(
                    "live: the notification connection failed; reconnecting in %.0f s",
                    self._retry,
                    exc_info=True,
                )
            self.listening.clear()
            await self._pause(self._retry)
            self._retry = min(self._retry * 2, self._max_retry)

    async def _listen(self) -> None:
        # TCP keepalives: a database that went away without closing the connection (a restart of
        # the host) is noticed within about a minute, and the listener reconnects.
        connection = await psycopg.AsyncConnection.connect(
            self._url, autocommit=True, keepalives=1, keepalives_idle=30, keepalives_interval=10
        )
        async with connection:
            await connection.execute("LISTEN agilesim_live")
            self._on_listening()
            async for notify in connection.notifies():
                self._hub.publish_payload(notify.payload)

    def _on_listening(self) -> None:
        if self._listened:
            # Changes committed while the connection was down were never announced.
            self._hub.resync_all()
            logger.info("live: listening again")
        else:
            logger.info("live: listening")
        self._listened = True
        self._retry = self._min_retry
        self.listening.set()

    async def _pause(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class ListenerControl:
    """Starts the listener of the process with its first user and stops it with the last."""

    def __init__(self) -> None:
        self._users = 0
        self._task: asyncio.Task[None] | None = None
        self.listener: LiveListener | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def acquire(self, settings: Settings) -> None:
        self._users += 1
        if self._users > 1:
            return
        if not settings.live_enabled:
            logger.info("live: switched off (AGILESIM_LIVE_ENABLED=false)")
            return
        if not settings.database_url:
            logger.info("live: no AGILESIM_DATABASE_URL, no listener")
            return
        self.listener = LiveListener(settings.database_url, get_live_hub())
        self._task = asyncio.create_task(self.listener.run(), name="agilesim-live-listener")

    async def release(self) -> None:
        self._users = max(self._users - 1, 0)
        if self._users > 0 or self._task is None:
            return
        task, self._task, self.listener = self._task, None, None
        task.cancel()
        # The connection is closed by the cancelled ``async with``; nothing else to wait for.
        with contextlib.suppress(asyncio.CancelledError):
            await task


control = ListenerControl()


@asynccontextmanager
async def live_lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Lifespan of the API app and of the site: the listener runs while the app does."""
    control.acquire(get_settings())
    try:
        yield
    finally:
        await control.release()
