"""A class whose pages all reload at once must not make the server stand still.

The endpoints run in 40 worker threads and need a database connection for the whole request. With
more requests than connections, every thread once waited for a connection while the requests that
held the connections waited for a thread: nothing moved for 30 s, until the pool gave up.
"""

import asyncio
import time
import uuid
from datetime import timedelta

import httpx
import pytest
import sqlalchemy as sa

from agilesim.config import get_settings
from agilesim.core.constants import ROLE_FACILITATOR
from agilesim.core.security import create_access_token
from agilesim.db.session import (
    get_engine,
    get_session_factory,
)
from agilesim.main import create_app

REQUESTS = 200


def test_two_hundred_requests_at_once_are_all_answered(
    engine: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The real engine and pool of the application, on the migrated test database.
    monkeypatch.setenv("AGILESIM_DATABASE_URL", engine.url.render_as_string(hide_password=False))
    for cached in (get_settings, get_engine, get_session_factory):
        cached.cache_clear()
    settings = get_settings()
    token = create_access_token(
        uuid.uuid4(), ROLE_FACILITATOR, secret=settings.jwt_secret, ttl=timedelta(minutes=5)
    )

    async def ask_all() -> list[int]:
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            answers = await asyncio.gather(
                *(
                    client.get("/v1/sessions", headers={"Authorization": f"Bearer {token}"})
                    for _ in range(REQUESTS)
                )
            )
        return [answer.status_code for answer in answers]

    try:
        started = time.monotonic()
        statuses = asyncio.run(ask_all())
        assert statuses == [200] * REQUESTS
        assert time.monotonic() - started < 20  # the pool gave up after 30 s
    finally:
        get_engine().dispose()
        for cached in (get_settings, get_engine, get_session_factory):
            cached.cache_clear()
