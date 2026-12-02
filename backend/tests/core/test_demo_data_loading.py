"""Loading the demo data (backlog cards) on first start: once, and only into an empty catalogue."""

from pathlib import Path

import pytest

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
