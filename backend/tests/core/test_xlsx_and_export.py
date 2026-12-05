"""The XLSX writer and the export tables, without a database."""

import io
import zipfile
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from xml.etree import ElementTree

import pytest

from agilesim.core.xlsx import Sheet, column_letter, sheet_names, workbook
from agilesim.services.export import (
    csv_safe,
    entered_days,
    movements_csv,
    state_label,
    team_sheet,
)

MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def parts(content: bytes) -> dict[str, ElementTree.Element]:
    """Every XML part of the file, parsed: a broken part raises here."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        # The file was written by the test itself, so the standard parser is safe here.
        return {
            name: ElementTree.fromstring(archive.read(name))  # noqa: S314
            for name in archive.namelist()
        }


def test_column_letters_follow_the_spreadsheet_scheme():
    assert [column_letter(i) for i in (0, 25, 26, 27, 51, 52, 701, 702)] == [
        "A", "Z", "AA", "AB", "AZ", "BA", "ZZ", "AAA"
    ]  # fmt: skip


def test_sheet_names_are_cleaned_shortened_and_unique():
    names = sheet_names(["Team: A/B", "x" * 40, "x" * 40, "", "alpha", "Alpha"])

    assert names[0] == "Team_ A_B"
    assert names[1] == "x" * 31
    assert names[2] == "x" * 27 + " (2)"
    assert names[3] == "Sheet"
    assert names[4:] == ["alpha", "Alpha (2)"]  # Excel compares sheet names without case
    assert all(len(name) <= 31 for name in names)


def test_control_characters_leave_a_sheet_name_valid():
    names = sheet_names(["Al\x07pha", "\x01"])

    assert names == ["Alpha", "Sheet"]
    xml = parts(workbook([Sheet("Be\x1bta", ["Card"], [])]))  # m12: workbook.xml stays valid
    assert [s.get("name") for s in xml["xl/workbook.xml"].iter(f"{MAIN}sheet")] == ["Beta"]


def test_the_workbook_is_valid_xml_with_text_numbers_and_empty_cells():
    rows = [["ID-1 <&>\x01", 3], ["ID-2", None], ["x", 2.5], ["money", Decimal("60.00")]]
    sheet = Sheet("Alpha", ["Card", "Day"], rows)

    xml = parts(workbook([sheet, Sheet("Beta", ["Card"], [])]))

    assert set(xml) >= {
        "[Content_Types].xml",
        "_rels/.rels",
        "xl/workbook.xml",
        "xl/_rels/workbook.xml.rels",
        "xl/styles.xml",
        "xl/worksheets/sheet1.xml",
        "xl/worksheets/sheet2.xml",
    }
    names = [s.get("name") for s in xml["xl/workbook.xml"].iter(f"{MAIN}sheet")]
    assert names == ["Alpha", "Beta"]
    rows = list(xml["xl/worksheets/sheet1.xml"].iter(f"{MAIN}row"))
    assert len(rows) == 5
    header = rows[0].findall(f"{MAIN}c")
    assert [c.get("s") for c in header] == ["1", "1"]  # bold
    first = rows[1].findall(f"{MAIN}c")
    assert first[0].findtext(f"{MAIN}is/{MAIN}t") == "ID-1 <&>"  # control character dropped
    assert first[1].get("t") is None
    assert first[1].findtext(f"{MAIN}v") == "3"
    assert [c.get("r") for c in rows[2].findall(f"{MAIN}c")] == ["A3"]  # empty cell left out
    assert rows[3].findall(f"{MAIN}c")[1].findtext(f"{MAIN}v") == "2.5"
    assert rows[4].findall(f"{MAIN}c")[1].findtext(f"{MAIN}v") == "60"


def test_a_workbook_without_teams_still_has_one_sheet():
    names = parts(workbook([]))["xl/workbook.xml"].iter(f"{MAIN}sheet")

    assert [s.get("name") for s in names] == ["Sheet"]


def move(
    number: int,
    day: int,
    from_stage: str | None,
    to_stage: str,
    to_state: str | None,
    from_state: str | None = None,
):
    return {
        "card_number": number,
        "day": day,
        "from_stage": from_stage,
        "from_state": from_state,
        "to_stage": to_stage,
        "to_state": to_state,
    }


def test_entered_days_start_again_after_a_card_returns_to_the_backlog():
    moves = [
        move(105, 1, "backlog", "analysis", "in_progress"),
        move(105, 1, "analysis", "backlog", None),  # correction
        move(105, 2, "backlog", "analysis", "in_progress"),
        move(105, 3, "analysis", "analysis", "ready"),
        move(105, 4, "analysis", "development", "in_progress"),
        move(104, 1, None, "analysis", "in_progress"),
    ]

    days = entered_days(moves)

    assert days[105] == {
        ("analysis", "in_progress"): 2,
        ("analysis", "ready"): 3,
        ("development", "in_progress"): 4,
    }
    assert days[104] == {("analysis", "in_progress"): 1}


def test_a_correction_backwards_forgets_the_later_states():
    moves = [
        move(104, 1, "backlog", "analysis", "in_progress"),
        move(104, 1, "analysis", "analysis", "ready", "in_progress"),
        move(104, 2, "analysis", "development", "in_progress", "ready"),
        move(104, 2, "development", "development", "ready", "in_progress"),
        move(104, 3, "development", "testing", "in_progress", "ready"),
        move(104, 3, "testing", "development", "in_progress", "in_progress"),  # correction
    ]

    days = entered_days(moves)

    # m2: the row never shows Testing (or a Development ready) before Development.
    assert days[104] == {
        ("analysis", "in_progress"): 1,
        ("analysis", "ready"): 1,
        ("development", "in_progress"): 3,
    }


def test_a_correction_from_ready_back_to_in_progress_restarts_the_column():
    moves = [
        move(105, 1, "backlog", "analysis", "in_progress"),
        move(105, 2, "analysis", "analysis", "ready", "in_progress"),
        move(105, 3, "analysis", "analysis", "in_progress", "ready"),  # correction
    ]

    assert entered_days(moves)[105] == {("analysis", "in_progress"): 3}


def test_the_team_sheet_has_every_card_and_a_total_of_the_done_cards():
    flow = [
        {"card_number": 104, "title": "Pitch deck", "value": Decimal("100.00"), "done_day": 5,
         "lead_time_days": 4, "cycle_time_days": 4},
        {"card_number": 113, "title": "Dark theme", "value": 25, "done_day": None,
         "lead_time_days": None, "cycle_time_days": None},
    ]  # fmt: skip
    moves = [
        move(104, 1, "backlog", "analysis", "in_progress"),
        move(104, 5, "testing", "done", None),
    ]

    sheet = team_sheet("Alpha", flow, moves)

    assert sheet.rows[0][:3] == ["ID-104", "Pitch deck", 1]
    assert sheet.rows[0][-4:] == [5, 100, 4, 4]
    assert sheet.rows[1] == ["ID-113", "Dark theme", *([None] * 10)]  # never pulled: empty
    assert sheet.rows[2][0] == "Total"
    assert sheet.rows[2][-3] == 100


def test_the_csv_names_who_moved_the_card():
    at = datetime(2026, 12, 4, 10, 30, tzinfo=UTC)
    base = {
        "team_name": "Alpha",
        "day": 2,
        "occurred_at": at,
        "card_number": 105,
        "from_stage_name": "Analysis",
        "from_state": "ready",
        "to_stage_name": "Development",
        "to_state": "in_progress",
        "request_id": "r-0192",
        "is_manual": False,
        "comment": None,
    }
    rows = [
        {**base, "participant_name": "Anna", "actor_facilitator_id": None},
        {**base, "participant_name": None, "actor_facilitator_id": "f1", "is_manual": True,
         "comment": "Wrong column"},
        {**base, "participant_name": None, "actor_facilitator_id": None},
    ]  # fmt: skip

    lines = movements_csv(rows).splitlines()

    assert lines[1] == (
        "Alpha,2,2026-12-04T10:30:00+00:00,ID-105,Analysis ready,Development in progress,"
        "Anna,r-0192,no,"
    )
    assert lines[2].endswith(",facilitator,r-0192,yes,Wrong column")
    assert ",system," in lines[3]
    assert state_label(None, None) == ""
    assert state_label("Done", None) == "Done"


def test_the_csv_names_the_facilitator_and_writes_the_time_in_utc():
    vilnius = timezone(timedelta(hours=2))
    row = {
        "team_name": "Alpha",
        "day": 3,
        "occurred_at": datetime(2026, 12, 4, 12, 30, tzinfo=vilnius),
        "card_number": 104,
        "from_stage_name": "Testing",
        "from_state": "in_progress",
        "to_stage_name": "Development",
        "to_state": "in_progress",
        "request_id": "r-1",
        "is_manual": True,
        "comment": "=1+1",
        "participant_name": None,
        "actor_facilitator_id": "f1",
        "facilitator_name": "Katsiaryna",
    }

    [_, line] = movements_csv([row]).splitlines()

    assert line == (
        "Alpha,3,2026-12-04T10:30:00+00:00,ID-104,Testing in progress,Development in progress,"
        "Katsiaryna,r-1,yes,'=1+1"
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("=SUM(A1)", "'=SUM(A1)"),
        ("+1", "'+1"),
        ("-1", "'-1"),
        ("@cmd", "'@cmd"),
        ("\tx", "'\tx"),
        ("\rx", "'\rx"),
        ("Alpha", "Alpha"),
        ("", ""),
        (3, 3),
        (None, None),
    ],
)
def test_csv_cells_that_start_like_a_formula_get_an_apostrophe(value, expected):
    assert csv_safe(value) == expected
