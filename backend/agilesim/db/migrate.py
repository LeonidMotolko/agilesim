"""Run migrations from code or the command line: ``python -m agilesim.db.migrate [revision]``."""

import sys
from pathlib import Path
from typing import LiteralString, cast

import psycopg
from alembic import command
from alembic.config import Config

from agilesim.config import get_settings

_MIGRATIONS = Path(__file__).parent / "migrations"

_PLAYABLE_CARDS: LiteralString = """
SELECT count(*)
  FROM scenario_cards c JOIN scenarios s ON s.id = c.scenario_id
 WHERE s.code = 'startup-flow' AND NOT c.is_emergency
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
    conninfo = url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(conninfo, autocommit=True) as connection:
        row = connection.execute(_PLAYABLE_CARDS).fetchone()
        if row is not None and row[0] > 0:
            return False
        connection.execute(cast("LiteralString", script.read_text(encoding="utf-8")))
    return True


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
            print(f"backlog skipped: {settings.backlog_file} not found")
            return
        loaded = load_demo_data(owner_url, backlog)
        print("backlog loaded" if loaded else "backlog skipped: backlog cards exist")


if __name__ == "__main__":
    upgrade(sys.argv[1] if len(sys.argv) > 1 else "head")
    load_reference_data()
