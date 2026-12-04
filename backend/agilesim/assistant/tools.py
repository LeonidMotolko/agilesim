"""Tools of the assistant: what the model may read or do, always within one session.

Every tool reads through the same services and repositories as the API, with the facilitator's
own rights, and returns plain JSON. Personal data never leaves here: tools know team names,
cards and numbers, not the people who play.
"""

import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from agilesim.assistant.knowledge import KnowledgeBase, default_knowledge_base
from agilesim.core.constants import GAME_DAYS, ROLE_FACILITATOR, STAGE_BACKLOG, STAGE_DONE
from agilesim.db.enums import CardColumnState, EventSource, EventStatus, SessionStatus
from agilesim.db.models import GameEvent, GameSession, Team
from agilesim.repositories.events import EventRepository
from agilesim.repositories.game import GameRepository
from agilesim.repositories.sessions import TeamRepository
from agilesim.services.board import build_layout
from agilesim.services.game import GameService

MAX_EVENT_TITLE = 80
MAX_EVENT_DESCRIPTION = 400

_TEAM_ARGUMENT = {
    "type": "object",
    "properties": {"team": {"type": "string", "description": "Team name as in the session"}},
    "required": ["team"],
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_game_overview",
        "description": (
            "State of this session: status, current day, WIP limits, team names and the events "
            "so far. Call it first when you need to know which teams exist."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_team_metrics",
        "description": (
            "Numbers of one team: cards done, money earned, average Lead Time, rank, cards per "
            "stage against the WIP limits, blocked and ready cards, today's dice."
        ),
        "input_schema": _TEAM_ARGUMENT,
    },
    {
        "name": "get_card_flow",
        "description": (
            "Every card a team has pulled: value, pull day, Done day and Lead Time. Use it to "
            "explain Lead Time or which cards waited long."
        ),
        "input_schema": _TEAM_ARGUMENT,
    },
    {
        "name": "search_rules",
        "description": (
            "Search the rules of Startup Flow and the facilitation notes. Returns the best "
            "matching passages. Use it for every question about how the game works. The rules "
            "are written in English: write the query in English keywords, whatever the "
            "language of the conversation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "English keywords or a question"}
            },
            "required": ["query"],
        },
    },
    {
        "name": "propose_event",
        "description": (
            "Create an event proposal for the current day. It appears in the facilitator's "
            "Events panel as 'proposed' and has no automatic effect until the facilitator "
            "applies it. Only while the game is running."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "maxLength": MAX_EVENT_TITLE},
                "description": {"type": "string", "maxLength": MAX_EVENT_DESCRIPTION},
            },
            "required": ["title", "description"],
        },
    },
]

TOOL_NAMES = [tool["name"] for tool in TOOL_DEFINITIONS]


class ToolError(Exception):
    """A tool could not do what was asked; the message goes back to the model."""


def number(value: Any) -> int | float | None:
    """JSON-friendly number: whole values as int, others rounded to two decimals."""
    if value is None:
        return None
    as_float = float(value) if isinstance(value, Decimal | int | float) else float(str(value))
    return int(as_float) if as_float.is_integer() else round(as_float, 2)


def create_ai_event(session: Session, game: GameSession, title: str, description: str) -> GameEvent:
    """An AI proposal on the current day, waiting for the facilitator like any other event."""
    title, description = title.strip(), description.strip()
    if game.status is not SessionStatus.RUNNING:
        raise ToolError("The game is not running; events can be proposed only during a game")
    if not title or not description:
        raise ToolError("An event needs a title and a description")
    if len(title) > MAX_EVENT_TITLE or len(description) > MAX_EVENT_DESCRIPTION:
        raise ToolError(
            f"Title at most {MAX_EVENT_TITLE} and description at most "
            f"{MAX_EVENT_DESCRIPTION} characters"
        )
    return EventRepository(session).add(
        session_id=game.id,
        scenario_event_id=None,
        day=game.current_day,
        title=title,
        description=description,
        source=EventSource.AI,
        status=EventStatus.PROPOSED,
    )


class SessionTools:
    """The tools, bound to one session and the facilitator who runs it."""

    def __init__(
        self,
        session: Session,
        game: GameSession,
        facilitator_id: uuid.UUID,
        knowledge: KnowledgeBase | None = None,
    ) -> None:
        self._session = session
        self._game = game
        self._facilitator_id = facilitator_id
        self._knowledge = knowledge or default_knowledge_base()
        self._games = GameService(session)
        self._repo = GameRepository(session)
        self._teams = TeamRepository(session)
        self._events = EventRepository(session)
        self.created_events: list[GameEvent] = []

    # ------------------------------------------------------------------ running a tool

    def run(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """The tool's JSON result and whether it is an error the model should see."""
        try:
            match name:
                case "get_game_overview":
                    result: Any = self.overview()
                case "get_team_metrics":
                    result = self.team_metrics(self.team(arguments.get("team")))
                case "get_card_flow":
                    result = self.card_flow(self.team(arguments.get("team")))
                case "search_rules":
                    result = self.search_rules(str(arguments.get("query") or ""))
                case "propose_event":
                    result = self.propose_event(
                        str(arguments.get("title") or ""), str(arguments.get("description") or "")
                    )
                case _:
                    raise ToolError(f"Unknown tool {name}")
        except ToolError as exc:
            return json.dumps({"error": str(exc)}), True
        return json.dumps(result, ensure_ascii=False), False

    # ------------------------------------------------------------------ the tools

    def overview(self) -> dict[str, Any]:
        game = self._game
        layout = build_layout(self._repo, game)
        return {
            "session": game.name,
            "status": game.status.value,
            "day": game.current_day,
            "days": GAME_DAYS,
            "wip_limits_enabled": game.wip_limits_enabled,
            "lead_time_convention": game.lead_time_convention.value,
            "cycle_time_definition": game.cycle_time_definition.value,
            "wip_limits": {s.code: layout.limits.get(s.id) for s in layout.work_stages()},
            "teams": [team.name for team in self._team_list()],
            "events": [
                {
                    "day": event.day,
                    "title": event.title,
                    "status": event.status.value,
                    "source": event.source.value,
                    # An event can be applied only on its own day; later it can only be dismissed.
                    "can_apply": event.day == game.current_day
                    and event.status in (EventStatus.PROPOSED, EventStatus.CONFIRMED),
                }
                for event, _ in self._events.list_for_session(game.id)
            ],
        }

    def team_metrics(self, team: Team) -> dict[str, Any]:
        result = next(
            (r for r in self._repo.team_results(self._game.id) if r["team_id"] == team.id), None
        )
        board = self._games.board(team.id, self._facilitator_id, ROLE_FACILITATOR)
        by_stage: dict[str, int] = {}
        for card in board.cards:
            by_stage[card.stage] = by_stage.get(card.stage, 0) + 1
        return {
            "team": team.name,
            "day": board.day,
            "cards_done": int(result["done_cards"]) if result else 0,
            "money_earned": number(result["money_earned"]) if result else 0,
            "avg_lead_time_days": number(result["avg_lead_time_days"]) if result else None,
            "avg_cycle_time_days": number(result["avg_cycle_time_days"]) if result else None,
            "rank": int(result["money_rank"]) if result else None,
            "cards_per_stage": by_stage,
            "wip": [{"stage": w.stage, "cards": w.count, "limit": w.limit} for w in board.wip],
            "wip_limits_enabled": board.wip_limits_enabled,
            "blocked_cards": [c.number for c in board.cards if c.is_blocked],
            "ready_to_move": [
                {"card": c.number, "stage": c.stage}
                for c in board.cards
                if c.state is CardColumnState.READY
            ],
            "in_progress": [
                {"card": c.number, "stage": c.stage, "squares_left": c.squares_left}
                for c in board.cards
                if c.stage not in (STAGE_BACKLOG, STAGE_DONE)
            ],
            "dice_today": [
                {
                    "stage": d.stage,
                    "value": d.value,
                    "points": d.points,
                    "points_left": d.points_left,
                }
                for d in board.dice
            ],
            "refactored_on_day": board.refactored_on_day,
        }

    def card_flow(self, team: Team) -> dict[str, Any]:
        flow = self._games.flow(team.id, self._facilitator_id, ROLE_FACILITATOR)
        return {
            "team": team.name,
            "cards": [
                {
                    "card": row.card_number,
                    "title": row.title,
                    "value": number(row.value),
                    "pulled_day": row.pulled_day,
                    "done_day": row.done_day,
                    "lead_time_days": row.lead_time_days,
                    "cycle_time_days": row.cycle_time_days,
                }
                for row in flow
                if row.pulled_day is not None
            ],
        }

    def search_rules(self, query: str) -> dict[str, Any]:
        if not query.strip():
            raise ToolError("Give a query, for example 'WIP limit' or 'blocked card'")
        hits = self._knowledge.search(query)
        return {
            "query": query,
            "passages": [{"title": h.title, "text": h.text, "score": h.score} for h in hits],
            "note": None if hits else "No passage matches; the rules do not cover this.",
        }

    def propose_event(self, title: str, description: str) -> dict[str, Any]:
        event = create_ai_event(self._session, self._game, title, description)
        self.created_events.append(event)
        return {
            "created": True,
            "event_id": str(event.id),
            "day": event.day,
            "status": "proposed",
            "note": "The facilitator must apply or dismiss it in the Events panel.",
        }

    # ------------------------------------------------------------------ helpers

    def _team_list(self) -> list[Team]:
        return self._teams.list_for_session(self._game.id)

    def team(self, name: Any) -> Team:
        """A team of this session by name: exact (any case) or a unique partial match."""
        wanted = str(name or "").strip().casefold()
        teams = self._team_list()
        names = ", ".join(t.name for t in teams) or "none yet"
        if not wanted:
            raise ToolError(f"Say which team; the teams are: {names}")
        exact = [t for t in teams if t.name.casefold() == wanted]
        if exact:
            return exact[0]
        partial = [t for t in teams if wanted in t.name.casefold()]
        if len(partial) == 1:
            return partial[0]
        raise ToolError(f"No team '{name}' in this session; the teams are: {names}")
