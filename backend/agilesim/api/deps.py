"""FastAPI dependencies: database session, services and the authenticated caller."""

import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from agilesim.assistant.checks import RateLimiter
from agilesim.assistant.llm import AnthropicClient, LlmClient
from agilesim.assistant.service import AssistantService
from agilesim.config import Settings, get_settings
from agilesim.core.constants import ROLE_FACILITATOR, ROLE_PARTICIPANT
from agilesim.core.errors import ForbiddenError, UnauthorizedError
from agilesim.core.security import decode_access_token
from agilesim.db.models import Facilitator
from agilesim.db.session import get_session
from agilesim.live.hub import LiveHub, get_live_hub
from agilesim.services.admin import AdminService
from agilesim.services.auth import AuthService
from agilesim.services.events import EventService
from agilesim.services.export import ExportService
from agilesim.services.game import GameService
from agilesim.services.retro import RetroService
from agilesim.services.scrum import ScrumService
from agilesim.services.sessions import SessionService
from agilesim.services.steps import StepService
from agilesim.services.survey import SurveyService

bearer_scheme = HTTPBearer(
    auto_error=False, description="Access token from /v1/auth/login or /v1/join"
)


async def database_slot(request: Request) -> AsyncGenerator[None]:
    """Waits until the request may use the database.

    The endpoints are synchronous: each step of a request (the session, the endpoint, the
    clean-up) borrows one of 40 worker threads, while its connection stays taken in between.
    Without this gate, a class whose 36 pages reload at once filled all the threads with requests
    waiting for a connection, and the requests that held the connections found no thread to
    finish in: the server stood still until the pool gave up after 30 s. Waiting here costs
    neither a thread nor a connection.
    """
    async with request.app.state.database_slots:
        yield


async def get_request_session(
    _slot: Annotated[None, Depends(database_slot)],
    session: Annotated[Session, Depends(get_session)],
) -> Session:
    """The session of the request, opened after its slot is free and closed before it is given
    back (dependencies end in the reverse order)."""
    return session


DbSession = Annotated[Session, Depends(get_request_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]

SessionOpener = Callable[[], AbstractContextManager[Session]]


def get_session_opener() -> SessionOpener:
    """Opens a short database session on demand (``with open_session() as session``).

    For the event stream: a ``DbSession`` lives as long as the request, and a stream's request
    lasts up to 30 minutes, so it would hold a pooled connection all that time.
    """
    return contextmanager(get_session)


@dataclass(frozen=True, slots=True)
class Principal:
    """Who is calling: the id of a facilitator or of a participant, and the role."""

    id: uuid.UUID
    role: str


def get_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    settings: AppSettings,
) -> Principal:
    if credentials is None:
        raise UnauthorizedError("Missing bearer token")
    subject, role = decode_access_token(credentials.credentials, secret=settings.jwt_secret)
    return Principal(id=subject, role=role)


def require_facilitator(
    principal: Annotated[Principal, Depends(get_principal)], session: DbSession
) -> Principal:
    if principal.role != ROLE_FACILITATOR:
        raise ForbiddenError("Only a facilitator can do this")
    # US-28: an account the administrator switched off stops working at once, not only at its
    # next sign-in.
    facilitator = session.get(Facilitator, principal.id)
    if facilitator is not None and not facilitator.is_active:
        raise UnauthorizedError("This account is disabled")
    return principal


def require_participant(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
    if principal.role != ROLE_PARTICIPANT:
        raise ForbiddenError("Only a player can do this")
    return principal


def get_auth_service(session: DbSession, settings: AppSettings) -> AuthService:
    return AuthService(session, settings)


def get_session_service(session: DbSession, settings: AppSettings) -> SessionService:
    return SessionService(session, settings)


def get_game_service(session: DbSession) -> GameService:
    return GameService(session)


def get_retro_service(session: DbSession) -> RetroService:
    return RetroService(session)


def get_step_service(session: DbSession) -> StepService:
    return StepService(session)


def get_export_service(session: DbSession) -> ExportService:
    return ExportService(session)


def get_event_service(session: DbSession) -> EventService:
    return EventService(session)


def get_admin_service(session: DbSession, settings: AppSettings) -> AdminService:
    return AdminService(session, settings)


def get_survey_service(session: DbSession) -> SurveyService:
    return SurveyService(session)


def get_scrum_service(session: DbSession) -> ScrumService:
    return ScrumService(session)


def get_llm_client(settings: AppSettings) -> LlmClient | None:
    """The language model client, or None when no API key is configured."""
    if not settings.assistant_enabled or settings.anthropic_api_key is None:
        return None
    return AnthropicClient(
        settings.anthropic_api_key.get_secret_value(),
        base_url=settings.anthropic_base_url,
        timeout=settings.assistant_timeout_seconds,
    )


@lru_cache
def get_rate_limiter() -> RateLimiter:
    """One limiter per process, so the counts survive between requests."""
    settings = get_settings()
    return RateLimiter(settings.assistant_rate_limit, settings.assistant_rate_window_seconds)


@lru_cache
def get_budget_limiter() -> RateLimiter:
    """All facilitators together: at most ``assistant_daily_limit`` requests a day."""
    return RateLimiter(get_settings().assistant_daily_limit, 24 * 60 * 60)


def get_assistant_service(
    session: DbSession,
    settings: AppSettings,
    client: Annotated[LlmClient | None, Depends(get_llm_client)],
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    budget: Annotated[RateLimiter, Depends(get_budget_limiter)],
) -> AssistantService:
    return AssistantService(session, settings, client, limiter, budget)


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
CurrentFacilitator = Annotated[Principal, Depends(require_facilitator)]
CurrentParticipant = Annotated[Principal, Depends(require_participant)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
SessionServiceDep = Annotated[SessionService, Depends(get_session_service)]
GameServiceDep = Annotated[GameService, Depends(get_game_service)]
EventServiceDep = Annotated[EventService, Depends(get_event_service)]
ExportServiceDep = Annotated[ExportService, Depends(get_export_service)]
RetroServiceDep = Annotated[RetroService, Depends(get_retro_service)]
StepServiceDep = Annotated[StepService, Depends(get_step_service)]
AssistantServiceDep = Annotated[AssistantService, Depends(get_assistant_service)]
AdminServiceDep = Annotated[AdminService, Depends(get_admin_service)]
SurveyServiceDep = Annotated[SurveyService, Depends(get_survey_service)]
ScrumServiceDep = Annotated[ScrumService, Depends(get_scrum_service)]
SessionOpenerDep = Annotated[SessionOpener, Depends(get_session_opener)]
LiveHubDep = Annotated[LiveHub, Depends(get_live_hub)]
