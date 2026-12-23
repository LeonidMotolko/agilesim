"""Migrations: the models match the schema, and every step can be undone."""

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine

from agilesim.db import migrate
from agilesim.db.base import Base
from tests.db.test_metadata_and_url import EXPECTED_TABLES

pytestmark = pytest.mark.db


def test_models_match_the_migrated_schema(engine: Engine) -> None:
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        differences = compare_metadata(context, Base.metadata)

    assert differences == []


def test_migrations_create_exactly_the_modelled_tables(engine: Engine) -> None:
    tables = set(sa.inspect(engine).get_table_names()) - {"alembic_version"}

    assert tables == EXPECTED_TABLES


def test_downgrade_to_base_and_upgrade_again(engine: Engine, database_url: str) -> None:
    migrate.downgrade("base", url=database_url)

    assert sa.inspect(engine).get_table_names() == ["alembic_version"]
    with engine.connect() as connection:
        functions = connection.scalars(
            sa.text(
                "SELECT proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'public'"
            )
        ).all()
    assert functions == []

    migrate.upgrade("head", url=database_url)

    assert set(sa.inspect(engine).get_table_names()) - {"alembic_version"} == EXPECTED_TABLES


def columns(engine: Engine, table: str) -> set[str]:
    return {column["name"] for column in sa.inspect(engine).get_columns(table)}


def test_revision_0013_can_be_undone(engine: Engine, database_url: str) -> None:
    migrate.downgrade("0012", url=database_url)

    assert "state_version" not in columns(engine, "teams")
    assert columns(engine, "game_sessions").isdisjoint(
        {"emergency_penalty", "dev_bonus_capped", "ai_free_text", "wip_switched_on_day"}
    )
    assert columns(engine, "scenario_cards").isdisjoint({"start_stage_code", "start_state"})
    with engine.connect() as connection:
        leftovers = connection.scalars(
            sa.text(
                "SELECT relname FROM pg_class WHERE relname = 'state_version_seq' "
                "UNION ALL SELECT tgname FROM pg_trigger WHERE tgname LIKE '%_version'"
            )
        ).all()
    assert leftovers == []

    migrate.upgrade("head", url=database_url)

    assert {"state_version", "refactored_on_day"} <= columns(engine, "teams")
    assert "emergency_penalty" in columns(engine, "game_sessions")


def test_revision_0015_can_be_undone(engine: Engine, database_url: str) -> None:
    migrate.downgrade("0014", url=database_url)

    assert columns(engine, "game_events").isdisjoint(
        {"effect", "effect_stage", "effect_amount", "effect_points"}
    )
    assert "unblock_points" not in columns(engine, "cards")
    assert "board_url" not in columns(engine, "teams")
    with engine.connect() as connection:
        leftovers = connection.scalars(
            sa.text("SELECT tgname FROM pg_trigger WHERE tgname = 'teams_board_url_version'")
        ).all()
    assert leftovers == []

    migrate.upgrade("head", url=database_url)

    assert {"effect", "effect_stage", "effect_amount", "effect_points"} <= columns(
        engine, "game_events"
    )
    assert "board_url" in columns(engine, "teams")


def test_revision_0016_can_be_undone(engine: Engine, database_url: str) -> None:
    privilege = sa.text("SELECT has_table_privilege('app_write', 'scenario_cards', 'INSERT')")
    with engine.connect() as connection:
        assert connection.scalar(privilege) is True

    migrate.downgrade("0015", url=database_url)

    with engine.connect() as connection:
        assert connection.scalar(privilege) is False

    migrate.upgrade("head", url=database_url)

    with engine.connect() as connection:
        assert connection.scalar(privilege) is True


def test_revision_0017_can_be_undone(engine: Engine, database_url: str) -> None:
    privilege = sa.text("SELECT has_table_privilege('app_write', 'scenario_cards', 'UPDATE')")
    with engine.connect() as connection:
        assert connection.scalar(privilege) is True

    migrate.downgrade("0016", url=database_url)

    assert "game_event_teams" not in sa.inspect(engine).get_table_names()
    assert columns(engine, "teams").isdisjoint(
        {"current_day", "finished_at", "captain_id", "captain_by_facilitator", "wip_from_day"}
    )
    assert "total_days" not in columns(engine, "game_sessions")
    assert "captain_vote_id" not in columns(engine, "participants")
    assert "owner_session_id" not in columns(engine, "scenarios")
    with engine.connect() as connection:
        assert connection.scalar(privilege) is False
        leftovers = connection.scalars(
            sa.text(
                "SELECT proname FROM pg_proc WHERE proname IN "
                "('guard_card_list', 'bump_card_list_version')"
            )
        ).all()
    assert leftovers == []

    migrate.upgrade("head", url=database_url)

    assert {"current_day", "captain_id", "wip_from_day"} <= columns(engine, "teams")
    assert "game_event_teams" in sa.inspect(engine).get_table_names()


def test_revision_0018_can_be_undone(engine: Engine, database_url: str) -> None:
    migrate.downgrade("0017", url=database_url)

    assert "timer_minutes" not in columns(engine, "game_sessions")
    assert "team_day" not in columns(engine, "ai_drafts")
    with engine.connect() as connection:
        leftovers = connection.scalars(
            sa.text(
                "SELECT tgname FROM pg_trigger WHERE tgname IN "
                "('ai_drafts_feedback_team_version', 'survey_responses_version') "
                "UNION ALL SELECT proname FROM pg_proc WHERE proname = 'bump_survey_version'"
            )
        ).all()
    assert leftovers == []

    migrate.upgrade("head", url=database_url)

    assert "timer_minutes" in columns(engine, "game_sessions")
    assert "team_day" in columns(engine, "ai_drafts")


def test_revision_0019_can_be_undone(engine: Engine, database_url: str) -> None:
    live_objects = sa.text(
        "SELECT tgname FROM pg_trigger WHERE tgname IN "
        "('teams_live_notify', 'game_sessions_live_notify') "
        "UNION ALL SELECT proname FROM pg_proc WHERE proname = 'notify_live_change'"
    )

    migrate.downgrade("0018", url=database_url)

    with engine.connect() as connection:
        assert connection.scalars(live_objects).all() == []

    migrate.upgrade("head", url=database_url)

    with engine.connect() as connection:
        assert sorted(connection.scalars(live_objects).all()) == [
            "game_sessions_live_notify",
            "notify_live_change",
            "teams_live_notify",
        ]


def test_revision_0020_can_be_undone(engine: Engine, database_url: str) -> None:
    migrate.downgrade("0019", url=database_url)

    assert "team_retrospectives" not in sa.inspect(engine).get_table_names()
    assert columns(engine, "game_sessions").isdisjoint({"retro_after_day", "retro_minutes"})

    migrate.upgrade("head", url=database_url)

    assert "team_retrospectives" in sa.inspect(engine).get_table_names()
    assert {"retro_after_day", "retro_minutes"} <= set(columns(engine, "game_sessions"))


def test_revision_0021_can_be_undone(engine: Engine, database_url: str) -> None:
    deferred = sa.text(
        "SELECT tgname FROM pg_trigger WHERE tgdeferrable AND tgname LIKE '%_live_notify'"
    )

    migrate.downgrade("0020", url=database_url)

    assert "refused_actions" not in sa.inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert connection.scalars(deferred).all() == []

    migrate.upgrade("head", url=database_url)

    assert "refused_actions" in sa.inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert len(connection.scalars(deferred).all()) == 2


def test_revision_0022_can_be_undone(engine: Engine, database_url: str) -> None:
    planned = {"planned", "planned_day", "for_all_teams"}

    migrate.downgrade("0021", url=database_url)

    assert columns(engine, "game_events").isdisjoint(planned)
    assert "skipped_reason" not in columns(engine, "game_event_teams")

    migrate.upgrade("head", url=database_url)

    assert planned <= set(columns(engine, "game_events"))
    assert "skipped_reason" in columns(engine, "game_event_teams")
