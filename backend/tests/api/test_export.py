"""Export of the log (US-18): XLSX with a sheet per team and CSV with a row per movement."""

import csv
import io
import re
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import register_facilitator
from tests.api.test_game import Game, new_game

pytestmark = pytest.mark.db

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)


def play_card_six_to_done(game: Game, dice: list[int]) -> None:
    dice.extend([6, 6, 6])
    for stage in ("analysis", "development", "testing"):
        game.roll(stage)
    game.spend(6, "analysis", 2)
    game.move(6, "development")
    game.spend(6, "development", 3)
    game.move(6, "testing")
    game.spend(6, "testing", 2)
    game.move(6, "done")


def sheet_rows(content: bytes, sheet: int = 1) -> list[dict[str, str]]:
    """The cells of a sheet as {reference: text}, one dict per row (enough for the checks)."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        xml = archive.read(f"xl/worksheets/sheet{sheet}.xml").decode()
    rows = []
    for row in re.findall(r"<row [^>]*>(.*?)</row>", xml):
        cells = {}
        for ref, body in re.findall(r'<c r="([A-Z]+)\d+"[^>]*>(.*?)</c>', row):
            cells[ref] = re.sub(r"<[^>]+>", "", body)
        rows.append(cells)
    return rows


def test_the_xlsx_has_a_sheet_per_team_in_the_logging_table_layout(
    client: TestClient, game: Game, dice: list[int]
):
    play_card_six_to_done(game, dice)

    response = client.get(f"/v1/sessions/{game.session_id}/export.xlsx", headers=game.facilitator)

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_TYPE
    assert re.search(
        r'attachment; filename=".+_log\.xlsx"', response.headers["content-disposition"]
    )
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        workbook = archive.read("xl/workbook.xml").decode()
    assert re.findall(r'<sheet name="([^"]+)"', workbook) == ["Alpha"]
    header, *cards, total = sheet_rows(response.content)
    assert [header[c] for c in "ABCDEFGHI"] == [
        "Card",
        "Title",
        "ANALYSIS in progress",
        "ANALYSIS ready",
        "DEVELOPMENT in progress",
        "DEVELOPMENT ready",
        "TO TEST in progress",
        "TO TEST ready",
        "DONE",
    ]
    assert [header[c] for c in "JKL"] == ["Income", "Lead Time (days)", "Cycle Time (days)"]
    by_card = {row["A"]: row for row in cards}
    assert set(by_card) == {f"ID-{n}" for n in range(1, 7)}
    six = by_card["ID-6"]
    # Day 1 for every state it went through, Done on day 1, its value, Lead and Cycle Time 0.
    states = [six.get(column) for column in "CDEFGHI"]
    assert states == ["1"] * 7
    assert [six.get(column) for column in "JKL"] == ["60", "0", "0"]
    never_pulled = by_card["ID-1"]  # stays in the backlog: a row with empty state cells
    assert set(never_pulled) == {"A", "B"}
    assert total["A"] == "Total"
    assert total["J"] == "60"


def test_the_csv_has_a_row_per_logged_movement(client: TestClient, game: Game, dice: list[int]):
    play_card_six_to_done(game, dice)

    response = client.get(f"/v1/sessions/{game.session_id}/export.csv", headers=game.facilitator)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    text = response.content.decode("utf-8-sig")  # starts with a byte order mark for Excel
    rows = list(csv.DictReader(io.StringIO(text)))
    assert list(rows[0]) == [
        "team",
        "day",
        "time_utc",
        "card",
        "from",
        "to",
        "by",
        "request_id",
        "manual",
        "comment",
    ]
    six = [row for row in rows if row["card"] == "ID-6"]
    assert [(row["from"], row["to"]) for row in six[-2:]] == [
        ("Testing in progress", "Testing ready"),
        ("Testing ready", "Done"),
    ]
    assert six[-1]["by"] == "Anna"
    assert six[-2]["by"] == "Anna"  # crossing the last square made the card ready
    assert six[-1]["request_id"]
    assert six[-1]["day"] == "1"
    assert six[-1]["manual"] == "no"
    assert six[0]["from"] == "Backlog"  # pulled onto the start board
    assert all(row["team"] == "Alpha" for row in rows)


def test_only_the_facilitator_of_the_session_exports(client: TestClient, game: Game):
    other = register_facilitator(client, "other@x.com")
    for kind in ("xlsx", "csv"):
        url = f"/v1/sessions/{game.session_id}/export.{kind}"
        assert client.get(url, headers=other).status_code == 403
        assert client.get(url, headers=game.player).status_code == 403
        assert client.get(url).status_code == 401
