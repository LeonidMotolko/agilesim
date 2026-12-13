"""Live updates: one event stream per page instead of a version poll every second.

The stream only says *that* something changed (a team or the session); the page then checks its
version (``/sessions/{id}/version`` or ``/teams/{id}/version``) and reloads as before. See
``agilesim.live`` for the way from the database to the stream.
"""

import uuid
from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from agilesim.api.deps import (
    AppSettings,
    CurrentPrincipal,
    LiveHubDep,
    Principal,
    SessionOpener,
    SessionOpenerDep,
)
from agilesim.config import Settings
from agilesim.core.constants import ROLE_FACILITATOR, ROLE_PARTICIPANT
from agilesim.core.errors import ForbiddenError, UnauthorizedError
from agilesim.db.models import Facilitator, Participant
from agilesim.live.stream import Audience, LeftSessionError, TeamLookup, live_events
from agilesim.services.sessions import SessionService

router = APIRouter(tags=["live"])

EVENT_STREAM = "text/event-stream"
# No cache may keep the stream, and nginx must pass every event on at once instead of filling its
# buffer first (``X-Accel-Buffering``; frontend/nginx.conf also switches buffering off).
STREAM_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}
STREAM_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "description": "Server-Sent Events: `ready` first, then `change` and `resync` events "
        "and a `: ping` comment line regularly; the stream ends after "
        "`AGILESIM_LIVE_MAX_SECONDS` (30 minutes) and the client reconnects.",
        "content": {EVENT_STREAM: {"schema": {"type": "string"}}},
    }
}


def player_team(db: Session, participant_id: uuid.UUID, session_id: uuid.UUID) -> uuid.UUID | None:
    """The player's team now (None: not assigned yet); 403 unless a player of the session."""
    row = db.execute(
        sa.select(Participant.session_id, Participant.team_id).where(
            Participant.id == participant_id
        )
    ).one_or_none()
    if row is None or row[0] != session_id:
        raise ForbiddenError("You are not a player of this session")
    return row[1]


def authorize(
    open_session: SessionOpener, settings: Settings, session_id: uuid.UUID, caller: Principal
) -> Audience:
    """The same rules as ``GET /sessions/{id}``: its facilitator or one of its players.

    Runs once, in a database session that is closed before the stream starts."""
    with open_session() as db:
        if caller.role == ROLE_FACILITATOR:
            facilitator = db.get(Facilitator, caller.id)
            if facilitator is not None and not facilitator.is_active:
                raise UnauthorizedError("This account is disabled")
            SessionService(db, settings).owned(session_id, caller.id)  # 404, 403
            return Audience(session_id)
        if caller.role != ROLE_PARTICIPANT:
            raise ForbiddenError("You are not a player of this session")
        team_id = player_team(db, caller.id, session_id)
    return Audience(session_id, team_id, team_lookup(open_session, caller.id, session_id))


def read_player_team(
    open_session: SessionOpener, participant_id: uuid.UUID, session_id: uuid.UUID
) -> uuid.UUID | None:
    with open_session() as db:
        return player_team(db, participant_id, session_id)


def team_lookup(
    open_session: SessionOpener, participant_id: uuid.UUID, session_id: uuid.UUID
) -> TeamLookup:
    """Looks the player's team up again during the stream, in a short session of its own."""

    async def lookup() -> uuid.UUID | None:
        try:
            return await run_in_threadpool(
                read_player_team, open_session, participant_id, session_id
            )
        except ForbiddenError as exc:  # the player was removed from the session
            raise LeftSessionError from exc

    return lookup


@router.get("/sessions/{session_id}/live", responses=STREAM_RESPONSES)
async def live_updates(
    session_id: uuid.UUID,
    caller: CurrentPrincipal,
    settings: AppSettings,
    hub: LiveHubDep,
    open_session: SessionOpenerDep,
) -> StreamingResponse:
    """Server-Sent Events for one page: the facilitator gets the changes of the session and of
    all its teams, a player those of the session and of their own team. Authenticated with the
    usual bearer header (so the browser reads it with ``fetch``, not ``EventSource``)."""
    # A blocking query must not run on the event loop, which serves every open stream.
    audience = await run_in_threadpool(authorize, open_session, settings, session_id, caller)
    events = live_events(
        hub,
        audience,
        ping_seconds=settings.live_ping_seconds,
        max_seconds=settings.live_max_seconds,
        retry_ms=settings.live_retry_ms,
    )
    return StreamingResponse(events, media_type=EVENT_STREAM, headers=STREAM_HEADERS)
