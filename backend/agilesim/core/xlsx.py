"""A small XLSX writer: sheets of text and numbers, a bold header row, nothing else.

The export (US-18) needs one simple workbook, so the file is written with the standard library
(``zipfile`` and XML) instead of a spreadsheet dependency. The format is the Office Open XML
spreadsheet (ECMA-376); strings are inline, so no shared-string table is needed.
"""

import io
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from xml.sax.saxutils import escape

Cell = str | int | float | Decimal | None

_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
_SPREADSHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml"


def _override(part: str, kind: str) -> str:
    return f'<Override PartName="{part}" ContentType="{_SPREADSHEET}.{kind}+xml"/>'


def _relationship(rel_id: str, kind: str, target: str, namespace: str = _NS_DOC_REL) -> str:
    return f'<Relationship Id="{rel_id}" Type="{namespace}/{kind}" Target="{target}"/>'


def _content_types(count: int) -> str:
    parts = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        'relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        _override("/xl/workbook.xml", "sheet.main"),
        _override("/xl/styles.xml", "styles"),
        *(_override(f"/xl/worksheets/sheet{n}.xml", "worksheet") for n in range(1, count + 1)),
    ]
    return f'{_XML}<Types xmlns="{_NS_TYPES}">{"".join(parts)}</Types>'


def _root_rels() -> str:
    officedoc = _relationship("rId1", "officeDocument", "xl/workbook.xml")
    return f'{_XML}<Relationships xmlns="{_NS_PKG_REL}">{officedoc}</Relationships>'


def _workbook_xml(names: Sequence[str]) -> str:
    sheets = "".join(
        f'<sheet name="{escape(name, {chr(34): "&quot;"})}" sheetId="{n}" r:id="rId{n}"/>'
        for n, name in enumerate(names, start=1)
    )
    return (
        f'{_XML}<workbook xmlns="{_NS_MAIN}" xmlns:r="{_NS_DOC_REL}">'
        f"<sheets>{sheets}</sheets></workbook>"
    )


def _workbook_rels(count: int) -> str:
    sheets = "".join(
        _relationship(f"rId{n}", "worksheet", f"worksheets/sheet{n}.xml")
        for n in range(1, count + 1)
    )
    styles = _relationship("rIdStyles", "styles", "styles.xml")
    return f'{_XML}<Relationships xmlns="{_NS_PKG_REL}">{sheets}{styles}</Relationships>'


# Style 0: normal; style 1: bold (the header row).
_STYLES = (
    f'{_XML}<styleSheet xmlns="{_NS_MAIN}">'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    "</styleSheet>"
)

# The header row stays visible while scrolling.
_SHEET_VIEW = (
    '<sheetViews><sheetView workbookViewId="0">'
    '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
    "</sheetView></sheetViews>"
)

# Characters Excel does not allow in a sheet name.
_FORBIDDEN_IN_NAME = re.compile(r"[\[\]:*?/\\]")
# XML 1.0 does not allow most control characters, even escaped.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
MAX_SHEET_NAME = 31


@dataclass(frozen=True)
class Sheet:
    name: str
    header: Sequence[str]
    rows: Sequence[Sequence[Cell]]


def column_letter(index: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def sheet_names(names: Sequence[str]) -> list[str]:
    """Names Excel accepts: no forbidden characters, at most 31 characters, unique."""
    result: list[str] = []
    for name in names:
        # Control characters would make workbook.xml invalid (m12).
        base = _FORBIDDEN_IN_NAME.sub("_", _CONTROL.sub("", name)).strip("' ") or "Sheet"
        candidate = base[:MAX_SHEET_NAME]
        number = 2
        while candidate.lower() in (taken.lower() for taken in result):
            suffix = f" ({number})"
            candidate = base[: MAX_SHEET_NAME - len(suffix)] + suffix
            number += 1
        result.append(candidate)
    return result


def _cell(reference: str, value: Cell, style: int) -> str:
    style_attr = f' s="{style}"' if style else ""
    if value is None or value == "":
        return ""
    if isinstance(value, bool):  # a bool is an int in Python; write it as text
        value = str(value).lower()
    if isinstance(value, Decimal):  # money from the database: 60.00 is written as 60
        value = int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, int | float):
        return f'<c r="{reference}"{style_attr}><v>{value}</v></c>'
    text = escape(_CONTROL.sub("", value))
    return (
        f'<c r="{reference}"{style_attr} t="inlineStr"><is><t xml:space="preserve">{text}'
        "</t></is></c>"
    )


def _sheet_xml(sheet: Sheet) -> str:
    lines = []
    for row_index, (values, style) in enumerate(
        [(sheet.header, 1)] + [(row, 0) for row in sheet.rows], start=1
    ):
        cells = "".join(
            _cell(f"{column_letter(col)}{row_index}", value, style)
            for col, value in enumerate(values)
        )
        lines.append(f'<row r="{row_index}">{cells}</row>')
    return (
        f'{_XML}<worksheet xmlns="{_NS_MAIN}">{_SHEET_VIEW}'
        f"<sheetData>{''.join(lines)}</sheetData></worksheet>"
    )


def workbook(sheets: Sequence[Sheet]) -> bytes:
    """The XLSX file with the given sheets, in order."""
    if not sheets:
        sheets = [Sheet("Sheet", [], [])]
    names = sheet_names([sheet.name for sheet in sheets])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _content_types(len(sheets)))
        archive.writestr("_rels/.rels", _root_rels())
        archive.writestr("xl/workbook.xml", _workbook_xml(names))
        archive.writestr("xl/_rels/workbook.xml.rels", _workbook_rels(len(sheets)))
        archive.writestr("xl/styles.xml", _STYLES)
        for n, sheet in enumerate(sheets, start=1):
            archive.writestr(f"xl/worksheets/sheet{n}.xml", _sheet_xml(sheet))
    return buffer.getvalue()
