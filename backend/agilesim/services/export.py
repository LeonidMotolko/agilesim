"""Export of the movement log (US-18): XLSX in the layout of the supervisor's logging table, CSV.

XLSX: one sheet per team, one row per card (also the cards never pulled, with empty cells), the
day each state was entered, the income of Done cards, Lead Time and Cycle Time under the
session's conventions, and a total row. CSV: one row per logged movement with the columns of
US-17 (day, time, card, from, to, who, request id), plus the team, manual corrections and their
comment.
"""

import csv
import io
import uuid
from collections import defaultdict
from datetime import UTC
from typing import Any

from sqlalchemy.orm import Session

from agilesim.core.errors import ForbiddenError, NotFoundError
from agilesim.core.xlsx import Cell, Sheet, workbook
from agilesim.db.enums import CardColumnState
from agilesim.db.models import GameSession
from agilesim.repositories.game import GameRepository
from agilesim.repositories.sessions import SessionRepository, TeamRepository

# The columns of the supervisor's logging table: (stage code, state) -> header.
STATE_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("analysis", CardColumnState.IN_PROGRESS.value, "ANALYSIS in progress"),
    ("analysis", CardColumnState.READY.value, "ANALYSIS ready"),
    ("development", CardColumnState.IN_PROGRESS.value, "DEVELOPMENT in progress"),
    ("development", CardColumnState.READY.value, "DEVELOPMENT ready"),
    ("testing", CardColumnState.IN_PROGRESS.value, "TO TEST in progress"),
    ("testing", CardColumnState.READY.value, "TO TEST ready"),
)
XLSX_HEADER = (
    "Card",
    "Title",
    *(header for _, _, header in STATE_COLUMNS),
    "DONE",
    "Income",
    "Lead Time (days)",
    "Cycle Time (days)",
)
CSV_HEADER = (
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
)
REFUSED_HEADER = (
    "team",
    "day",
    "time_utc",
    "by",
    "action",
    "card",
    "target",
    "code",
    "reason",
)
FACILITATOR = "facilitator"
SYSTEM = "system"


def card_label(number: int) -> str:
    return f"ID-{number}"


def state_label(stage_name: str | None, state: str | None) -> str:
    """'Analysis in progress', 'Done', '' for the start of the log."""
    if stage_name is None:
        return ""
    if state is None:
        return stage_name
    return f"{stage_name} {state.replace('_', ' ')}"


STAGES_IN_ORDER = ("backlog", "analysis", "development", "testing", "done")
STAGE_ORDER = {stage: position for position, stage in enumerate(STAGES_IN_ORDER)}


def entered_days(movements: list[dict[str, Any]]) -> dict[int, dict[tuple[str, str], int]]:
    """Per card number: the day each (stage, state) was entered since the card's last pull.

    A card returned to the backlog by a correction starts again at its next pull, as the
    ``card_flow`` view counts it; a state entered twice keeps the later day. A correction that
    moves a card back forgets the states from the target column on, so the row never shows
    Testing before Development (m2).
    """
    days: dict[int, dict[tuple[str, str], int]] = defaultdict(dict)
    for move in movements:  # oldest first
        number = move["card_number"]
        if move["to_stage"] == "backlog":
            days[number] = {}
            continue
        if move["from_stage"] in (None, "backlog"):
            days[number] = {}  # a (new) pull
        elif STAGE_ORDER.get(move["to_stage"], 0) < STAGE_ORDER.get(move["from_stage"], 0) or (
            move["to_stage"] == move["from_stage"]
            and move["from_state"] == CardColumnState.READY.value
            and move["to_state"] == CardColumnState.IN_PROGRESS.value
        ):
            target = STAGE_ORDER.get(move["to_stage"], 0)
            days[number] = {
                key: day for key, day in days[number].items() if STAGE_ORDER.get(key[0], 0) < target
            }
        if move["to_state"] is not None:
            days[number][(move["to_stage"], move["to_state"])] = move["day"]
    return days


# A cell that starts with one of these is a formula to Excel (CSV injection, OWASP).
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: Any) -> Any:
    """Text that a spreadsheet would read as a formula gets a leading apostrophe (M3)."""
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def team_sheet(name: str, flow: list[dict[str, Any]], movements: list[dict[str, Any]]) -> Sheet:
    days = entered_days(movements)
    rows: list[list[Cell]] = []
    income = 0
    for card in flow:  # every card of the team, ordered by number
        entered = days.get(card["card_number"], {})
        done = card["done_day"] is not None
        if done:
            income += card["value"]
        rows.append(
            [
                card_label(card["card_number"]),
                card["title"],
                *(entered.get((stage, state)) for stage, state, _ in STATE_COLUMNS),
                card["done_day"],
                card["value"] if done else None,
                card["lead_time_days"],
                card["cycle_time_days"],
            ]
        )
    rows.append(["Total", None, *([None] * len(STATE_COLUMNS)), None, income, None, None])
    return Sheet(name, XLSX_HEADER, rows)


def movements_csv(movements: list[dict[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CSV_HEADER)
    for move in movements:
        if move["participant_name"] is not None:
            actor = move["participant_name"]
        elif move["actor_facilitator_id"] is not None:
            # US-06: a manual row names the facilitator who made it.
            actor = move.get("facilitator_name") or FACILITATOR
        else:
            actor = SYSTEM  # moves made by the game itself, such as the start board
        row = [
            move["team_name"],
            move["day"],
            move["occurred_at"].astimezone(UTC).isoformat(timespec="seconds"),
            card_label(move["card_number"]),
            state_label(move["from_stage_name"], move["from_state"]),
            state_label(move["to_stage_name"], move["to_state"]),
            actor,
            move["request_id"],
            "yes" if move["is_manual"] else "no",
            move["comment"] or "",
        ]
        writer.writerow([csv_safe(cell) for cell in row])
    return buffer.getvalue()


def refusals_csv(refusals: list[dict[str, Any]]) -> str:
    """The refused actions (UC-02 4a): what the rules stopped, and why."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(REFUSED_HEADER)
    for refusal in refusals:
        number = refusal["card_number"]
        row = [
            refusal["team_name"],
            refusal["day"],
            refusal["occurred_at"].astimezone(UTC).isoformat(timespec="seconds"),
            refusal["participant_name"] or "",
            refusal["action"].value,
            card_label(number) if number is not None else "",
            refusal["target"] or "",
            refusal["code"],
            refusal["reason"],
        ]
        writer.writerow([csv_safe(cell) for cell in row])
    return buffer.getvalue()


class ExportService:
    def __init__(self, session: Session) -> None:
        self._games = SessionRepository(session)
        self._teams = TeamRepository(session)
        self._repo = GameRepository(session)

    def _owned_game(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        game = self._games.get(session_id)
        if game is None:
            raise NotFoundError("Session not found")
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")
        return game

    def xlsx(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> tuple[str, bytes]:
        game = self._owned_game(session_id, facilitator_id)
        movements = self._repo.movements_for_session(game.id)
        by_team: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
        for move in movements:
            by_team[move["team_id"]].append(move)
        sheets = [
            team_sheet(team.name, self._repo.card_flow(team.id), by_team[team.id])
            for team in self._teams.list_for_session(game.id)
        ]
        return f"{file_stem(game)}.xlsx", workbook(sheets)

    def csv(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> tuple[str, str]:
        game = self._owned_game(session_id, facilitator_id)
        return f"{file_stem(game)}.csv", movements_csv(self._repo.movements_for_session(game.id))

    def refusals(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> tuple[str, str]:
        game = self._owned_game(session_id, facilitator_id)
        rows = self._repo.refusals_for_session(game.id)
        return f"{file_stem(game, 'refused')}.csv", refusals_csv(rows)


def file_stem(game: GameSession, suffix: str = "log") -> str:
    """A file name from the session name and join code: ASCII only, safe on every system and
    in an HTTP header."""
    safe = "".join(
        ch if (ch.isascii() and ch.isalnum()) or ch in "-_ " else "_" for ch in game.name
    ).strip()
    return f"{safe or 'session'} {game.join_code} {suffix}".replace(" ", "_")
