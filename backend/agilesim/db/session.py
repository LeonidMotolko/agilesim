"""Engine and session helpers (SQLAlchemy 2.0, psycopg 3)."""

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from agilesim.config import get_settings

# At most this many requests use the database at the same time; the others wait for a slot
# (agilesim.api.deps.database_slot) before they take a worker thread or a connection.
REQUEST_SLOTS = 10
# Connections beyond the request slots: the event streams look their player up outside a request
# slot, and the readiness check needs one too.
SPARE_CONNECTIONS = 5


def normalize_url(url: str) -> str:
    """Accept ``postgresql://`` and ``postgres://`` URLs and select the psycopg 3 driver."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


def libpq_url(url: str) -> str:
    """The same URL as psycopg (libpq) reads it: ``postgresql://``, without a SQLAlchemy driver.

    ``AGILESIM_DATABASE_URL`` may name the driver (``postgresql+psycopg://``), which only
    SQLAlchemy understands; a plain psycopg connection (the live listener) needs the bare form.
    """
    scheme, separator, rest = url.partition("://")
    if separator and scheme.split("+", 1)[0] in ("postgresql", "postgres"):
        return "postgresql://" + rest
    return url


def make_engine(url: str) -> Engine:
    return create_engine(
        normalize_url(url),
        pool_pre_ping=True,
        pool_size=REQUEST_SLOTS,
        max_overflow=SPARE_CONNECTIONS,
    )


@lru_cache
def get_engine() -> Engine:
    """Engine of the application role (``AGILESIM_DATABASE_URL``), created on first use."""
    url = get_settings().database_url
    if not url:
        msg = "AGILESIM_DATABASE_URL is not set"
        raise RuntimeError(msg)
    return make_engine(url)


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_session() -> Generator[Session]:
    """FastAPI dependency: one session per request, closed afterwards."""
    with get_session_factory()() as session:
        yield session
