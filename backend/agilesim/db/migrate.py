"""Run migrations from code or the command line: ``python -m agilesim.db.migrate [revision]``."""

import sys
from pathlib import Path
from typing import LiteralString, cast

import psycopg
from alembic import command
from alembic.config import Config
from psycopg.rows import TupleRow

from agilesim.config import ENV_DEVELOPMENT, get_settings

_MIGRATIONS = Path(__file__).parent / "migrations"

_PLAYABLE_CARDS: LiteralString = """
SELECT count(*)
  FROM scenario_cards c JOIN scenarios s ON s.id = c.scenario_id
 WHERE s.code = 'startup-flow' AND s.owner_session_id IS NULL AND NOT c.is_emergency
"""


def alembic_config(url: str | None = None) -> Config:
    """Alembic configuration pointing at the packaged migrations (no alembic.ini needed)."""
    config = Config()
    config.set_main_option("script_location", str(_MIGRATIONS))
    if url:
        config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def upgrade(revision: str = "head", url: str | None = None) -> None:
    command.upgrade(alembic_config(url), revision)


def downgrade(revision: str, url: str | None = None) -> None:
    command.downgrade(alembic_config(url), revision)


def load_demo_data(url: str, script: Path) -> bool:
    """Run a data script (demo data or the backlog) once, into a database that has no backlog
    cards yet.

    A game cannot start without the scenario's cards, and both scripts bring them. Returns
    False when the cards are already there (nothing is changed), True after loading. The script
    has its own transaction, so the connection must not start one.
    """
    with psycopg.connect(_conninfo(url), autocommit=True) as connection:
        if _has_playable_cards(connection):
            return False
        connection.execute(cast("LiteralString", script.read_text(encoding="utf-8")))
    return True


def has_playable_cards(url: str) -> bool:
    """Whether the catalogue already holds the scenario's backlog cards."""
    with psycopg.connect(_conninfo(url), autocommit=True) as connection:
        return _has_playable_cards(connection)


def _conninfo(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _has_playable_cards(connection: psycopg.Connection[TupleRow]) -> bool:
    row = connection.execute(_PLAYABLE_CARDS).fetchone()
    return row is not None and row[0] > 0


def load_reference_data() -> None:
    """After the migrations: the demo data (it brings the catalogue too) when asked for, then
    the scenario's catalogue when the database still has no cards (a game needs it)."""
    settings = get_settings()
    if not (settings.load_demo_data or settings.load_backlog):
        return
    owner_url = settings.migration_database_url or settings.database_url
    if owner_url is None:
        msg = "AGILESIM_MIGRATION_DATABASE_URL is needed to load the reference data"
        raise SystemExit(msg)
    if settings.load_demo_data:
        loaded = load_demo_data(owner_url, settings.demo_data_file)
        print("demo data loaded" if loaded else "demo data skipped: backlog cards exist")
    if settings.load_backlog:
        # The path is relative to the working directory (/app in the image); a run from
        # backend/ in a clone finds the file at the repository root.
        here = Path(__file__).resolve()
        candidates = [settings.backlog_file, *(p / settings.backlog_file for p in here.parents)]
        backlog = next((path for path in candidates if path.is_file()), None)
        if backlog is None:
            # Outside development (Render runs the all-in-one image, which ships the file) the
            # backlog is the only source of cards: starting without it would give a site on
            # which no game can start, so the start fails instead and the old version keeps
            # serving. The backend image of Docker Compose has no db/demo/ and runs in
            # development; there the cards are loaded with psql, so a message is enough.
            if settings.app_env != ENV_DEVELOPMENT and not has_playable_cards(owner_url):
                msg = (
                    f"backlog not found: {settings.backlog_file}, and the catalogue has no cards,"
                    " so no game could start. Ship the file (AGILESIM_BACKLOG_FILE), load"
                    " db/demo/backlog.sql by hand, or set AGILESIM_LOAD_BACKLOG=false"
                )
                raise SystemExit(msg)
            print(f"backlog skipped: {settings.backlog_file} not found")
            return
        loaded = load_demo_data(owner_url, backlog)
        print("backlog loaded" if loaded else "backlog skipped: backlog cards exist")


if __name__ == "__main__":
    upgrade(sys.argv[1] if len(sys.argv) > 1 else "head")
    load_reference_data()
