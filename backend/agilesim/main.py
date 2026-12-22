"""FastAPI application entry point: ``uvicorn agilesim.main:app``."""

import asyncio

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from agilesim.api.routers import (
    admin,
    assistant,
    auth,
    cards,
    events,
    game,
    live,
    retro,
    scrum,
    sessions,
)
from agilesim.config import DEFAULT_JWT_SECRET, ENV_DEVELOPMENT, get_settings
from agilesim.core.constants import API_PREFIX
from agilesim.core.errors import register_error_handlers
from agilesim.core.logging import configure_logging, install_request_logging
from agilesim.core.security_headers import SecurityHeaders
from agilesim.db.session import REQUEST_SLOTS, get_engine
from agilesim.live.listener import live_lifespan


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.app_env != ENV_DEVELOPMENT and settings.jwt_secret == DEFAULT_JWT_SECRET:
        msg = "AGILESIM_JWT_SECRET must be set outside the development environment"
        raise RuntimeError(msg)
    configure_logging(settings.log_level)
    # The lifespan runs the live listener (agilesim.live). Mounted in the site, this app's
    # lifespan does not run; the site starts the listener in its own (agilesim.site).
    app = FastAPI(
        title="AgileSim API",
        version="0.1.0",
        debug=settings.app_env == ENV_DEVELOPMENT,
        lifespan=live_lifespan,
    )
    # The gate of agilesim.api.deps.database_slot: one per application, shared by its requests.
    app.state.database_slots = asyncio.Semaphore(REQUEST_SLOTS)
    install_request_logging(app)
    app.add_middleware(SecurityHeaders)
    register_error_handlers(app)
    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(sessions.router, prefix=API_PREFIX)
    app.include_router(game.router, prefix=API_PREFIX)
    app.include_router(events.router, prefix=API_PREFIX)
    app.include_router(cards.router, prefix=API_PREFIX)
    app.include_router(retro.router, prefix=API_PREFIX)
    app.include_router(assistant.router, prefix=API_PREFIX)
    app.include_router(admin.router, prefix=API_PREFIX)
    app.include_router(scrum.router, prefix=API_PREFIX)
    app.include_router(live.router, prefix=API_PREFIX)

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        """Liveness probe used by Docker Compose and CI smoke checks."""
        return {"status": "ok"}

    @app.get("/health/db", tags=["system"])
    def health_db() -> JSONResponse:
        """Readiness probe: 200 when the database answers, 503 otherwise."""
        try:
            with get_engine().connect() as connection:
                connection.execute(text("SELECT 1"))
        except (RuntimeError, SQLAlchemyError):
            return JSONResponse({"database": "unavailable"}, status_code=503)
        return JSONResponse({"database": "ok"})

    return app


app = create_app()
