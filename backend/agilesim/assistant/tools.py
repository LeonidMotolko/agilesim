"""Tools of the assistant: what the model may read or do, always within one session.

Every tool reads through the same services and repositories as the API, with the facilitator's
own rights, and returns plain JSON. Personal data never leaves here: tools know team names,
cards and numbers, not the people who play. In neutral mode (the facilitator's AI opt-in is off,
US-23 AC1) nothing she typed leaves either: see ``SessionTools``.
"""

import json
import re
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from agilesim.assistant.knowledge import KnowledgeBase, default_knowledge_base
from agilesim.core.constants import GAME_DAYS, ROLE_FACILITATOR, STAGE_BACKLOG, STAGE_DONE
from agilesim.db.enums import CardColumnState, EventSource, EventStatus
from agilesim.db.models import GameEvent, GameSession, ScenarioEvent, Team
from agilesim.repositories.events import EventRepository
from agilesim.repositories.game import GameRepository
from agilesim.repositories.sessions import TeamRepository
from agilesim.services.board import build_layout
from agilesim.services.events import EventService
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


def neutral_team_labels(teams: list[Team]) -> dict[uuid.UUID, str]:
    """Labels "Team 1", "Team 2"... in the session's stable team order (creation, then name)."""
    return {team.id: f"Team {position}" for position, team in enumerate(teams, start=1)}


_TEAM_LABEL = re.compile(r"\bTeam \d+\b")


def restore_team_names(text: str, names: dict[str, str]) -> str:
    """Put the real team names back where the model wrote a neutral label ("Team 1")."""
    if not names:
        return text
    return _TEAM_LABEL.sub(lambda match: names.get(match.group(0), match.group(0)), text)


def own_event_label(event: GameEvent) -> str:
    """An event of the facilitator's own told by its effect only, without the text she typed:
    "custom event: skip_roll testing"."""
    parts = ["custom event:", event.effect.value if event.effect else "none"]
    if event.effect_stage:
        parts.append(event.effect_stage)
    return " ".join(parts)


class SessionTools:
    """The tools, bound to one session and the facilitator who runs it.

    ``neutral`` is for the facilitator's AI opt-in switched off (US-23 AC1): nothing she typed
    goes to the model. Teams are "Team 1", "Team 2"... (``team_labels``), the session has no
    name, her own events (source manual or ai) are told by their effect only, and a scheduled
    event keeps the scenario's title, not a wording she edited. The chat never runs in this mode
    (it needs the opt-in).
    """

    def __init__(
        self,
        session: Session,
        game: GameSession,
        facilitator_id: uuid.UUID,
        knowledge: KnowledgeBase | None = None,
        *,
        neutral: bool = False,
    ) -> None:
        self._session = session
        self._game = game
        self._facilitator_id = facilitator_id
        self.neutral = neutral
        self._labels: dict[uuid.UUID, str] | None = None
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
            "session": None if self.neutral else game.name,
            "status": game.status.value,
            "day": game.current_day,
            "days": GAME_DAYS,
            "wip_limits_enabled": game.wip_limits_enabled,
            "lead_time_convention": game.lead_time_convention.value,
            "cycle_time_definition": game.cycle_time_definition.value,
            "wip_limits": {s.code: layout.limits.get(s.id) for s in layout.work_stages()},
            "teams": [self.team_label(team) for team in self._team_list()],
            "events": [
                {
                    "day": event.day,
                    "title": self.event_title(event, template),
                    "status": event.status.value,
                    "source": event.source.value,
                    # What the server does when the event is applied (the same sentence the
                    # facilitator and the players read).
                    "effect": EventService.out_of(event, template).effect_text,
                    # An event can be applied only on its own day; later it can only be dismissed.
                    "can_apply": event.day == game.current_day
                    and event.status in (EventStatus.PROPOSED, EventStatus.CONFIRMED),
                }
                for event, template in self._events.list_for_session(game.id)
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
            "team": self.team_label(team),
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
            "team": self.team_label(team),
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

    # ------------------------------------------------------------------ helpers

    def _team_list(self) -> list[Team]:
        return self._teams.list_for_session(self._game.id)

    def team_labels(self) -> dict[uuid.UUID, str]:
        """The name the model sees for every team: its own, or "Team N" in neutral mode (read
        once per use case, so the labels stay the same within one prompt)."""
        if self._labels is None:
            teams = self._team_list()
            self._labels = (
                neutral_team_labels(teams)
                if self.neutral
                else {team.id: team.name for team in teams}
            )
        return self._labels

    def team_label(self, team: Team) -> str:
        return self.team_labels().get(team.id, team.name)

    def label_names(self) -> dict[str, str]:
        """Neutral label -> real team name, to put the names back into the model's answer for
        the facilitator; empty outside neutral mode."""
        if not self.neutral:
            return {}
        labels = self.team_labels()
        return {labels[team.id]: team.name for team in self._team_list() if team.id in labels}

    def event_title(self, event: GameEvent, template: ScenarioEvent | None) -> str:
        """The title the model sees: the stored one, or in neutral mode the scenario's own
        title of a scheduled event and the effect of an own event."""
        if not self.neutral:
            return event.title
        if event.source is EventSource.TEMPLATE and template is not None:
            return template.title
        return own_event_label(event)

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
