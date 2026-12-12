"""Loading the reference data on first start: the scenario's backlog (always) and the demo
sessions (when asked for), once, and only into an empty catalogue."""

from pathlib import Path

import pytest

from agilesim.config import Settings
from agilesim.db import migrate


class FakeConnection:
    """Stands in for a psycopg connection: answers the card count and records the script."""

    def __init__(self, cards: int) -> None:
        self.cards = cards
        self.executed: list[str] = []
        self.autocommit: bool | None = None

    def __enter__(self) -> "FakeConnection":
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def execute(self, query: str) -> "FakeConnection":
        self.executed.append(query)
        return self

    def fetchone(self) -> tuple[int]:
        return (self.cards,)


@pytest.fixture
def script(tmp_path: Path) -> Path:
    path = tmp_path / "demo_data.sql"
    path.write_text("SELECT 'demo script';", encoding="utf-8")
    return path


def connect_to(monkeypatch: pytest.MonkeyPatch, connection: FakeConnection) -> list[tuple]:
    calls: list[tuple] = []

    def fake_connect(conninfo: str, **options: object) -> FakeConnection:
        calls.append((conninfo, options))
        return connection

    monkeypatch.setattr(migrate.psycopg, "connect", fake_connect)
    return calls


def test_the_script_runs_when_the_catalogue_has_no_cards(
    monkeypatch: pytest.MonkeyPatch, script: Path
) -> None:
    connection = FakeConnection(cards=0)
    calls = connect_to(monkeypatch, connection)

    loaded = migrate.load_demo_data("postgresql+psycopg://owner@db/agilesim", script)

    assert loaded is True
    assert connection.executed[-1] == "SELECT 'demo script';"
    conninfo, options = calls[0]
    assert conninfo == "postgresql://owner@db/agilesim"
    assert options == {"autocommit": True}


def test_nothing_runs_when_the_cards_are_already_there(
    monkeypatch: pytest.MonkeyPatch, script: Path
) -> None:
    connection = FakeConnection(cards=18)
    connect_to(monkeypatch, connection)

    loaded = migrate.load_demo_data("postgresql://owner@db/agilesim", script)

    assert loaded is False
    assert "SELECT 'demo script';" not in connection.executed


# --------------------------------------------------------------------------- load_reference_data

OWNER_URL = "postgresql://owner@db/agilesim"


def reference_settings(
    tmp_path: Path,
    *,
    load_demo_data: bool = False,
    load_backlog: bool = True,
    backlog_file: Path | None = None,
    migration_database_url: str | None = OWNER_URL,
    database_url: str | None = None,
) -> Settings:
    backlog = tmp_path / "backlog.sql"
    backlog.write_text("SELECT 'backlog';", encoding="utf-8")
    demo = tmp_path / "demo_data.sql"
    demo.write_text("SELECT 'demo';", encoding="utf-8")
    return Settings(
        database_url=database_url,
        migration_database_url=migration_database_url,
        load_demo_data=load_demo_data,
        load_backlog=load_backlog,
        backlog_file=backlog_file or backlog,
        demo_data_file=demo,
    )


def record_loads(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, answers: list[bool] | None = None
) -> list[tuple[str, Path]]:
    """Use ``settings`` and record the scripts load_demo_data is asked to run."""
    calls: list[tuple[str, Path]] = []
    replies = list(answers or [])

    def fake_load(url: str, script: Path) -> bool:
        calls.append((url, script))
        return replies.pop(0) if replies else True

    monkeypatch.setattr(migrate, "get_settings", lambda: settings)
    monkeypatch.setattr(migrate, "load_demo_data", fake_load)
    return calls


def test_the_backlog_is_loaded_by_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = reference_settings(tmp_path)
    calls = record_loads(monkeypatch, settings)

    migrate.load_reference_data()

    assert calls == [(OWNER_URL, settings.backlog_file)]
    assert "backlog loaded" in capsys.readouterr().out


def test_the_demo_data_comes_first_when_asked_for(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = reference_settings(
        tmp_path, load_demo_data=True, migration_database_url=None, database_url=OWNER_URL
    )
    calls = record_loads(monkeypatch, settings, answers=[True, False])

    migrate.load_reference_data()

    assert calls == [(OWNER_URL, settings.demo_data_file), (OWNER_URL, settings.backlog_file)]
    out = capsys.readouterr().out
    assert "demo data loaded" in out
    assert "backlog skipped: backlog cards exist" in out  # the demo data brought the cards


def test_a_missing_backlog_file_is_skipped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = reference_settings(tmp_path, backlog_file=tmp_path / "missing.sql")
    calls = record_loads(monkeypatch, settings)

    migrate.load_reference_data()

    assert calls == []
    assert "backlog skipped" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("has_cards", "stops"), [(False, True), (True, False)], ids=["no-cards", "cards-exist"]
)
def test_a_missing_backlog_stops_a_production_start_only_without_cards(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    has_cards: bool,
    stops: bool,
) -> None:
    """Render starts with demo data off: without the file and without cards nobody could play."""
    settings = reference_settings(tmp_path, backlog_file=tmp_path / "missing.sql").model_copy(
        update={"app_env": "production"}
    )
    calls = record_loads(monkeypatch, settings)
    monkeypatch.setattr(migrate, "has_playable_cards", lambda url: has_cards)

    if stops:
        with pytest.raises(SystemExit, match="backlog not found"):
            migrate.load_reference_data()
    else:
        migrate.load_reference_data()
        assert "backlog skipped" in capsys.readouterr().out
    assert calls == []


def test_nothing_is_loaded_when_both_are_switched_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = reference_settings(tmp_path, load_backlog=False, migration_database_url=None)
    calls = record_loads(monkeypatch, settings)

    migrate.load_reference_data()  # no database URL is needed either

    assert calls == []


def test_loading_needs_a_database_url(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    settings = reference_settings(tmp_path, migration_database_url=None)
    record_loads(monkeypatch, settings)

    with pytest.raises(SystemExit, match="AGILESIM_MIGRATION_DATABASE_URL"):
        migrate.load_reference_data()
