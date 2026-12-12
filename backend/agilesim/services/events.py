"""Events: the scenario's proposed on their day, the facilitator's own added by her; applied by
the facilitator, with their effect (agilesim.rules.events describes and checks the effects)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from agilesim.core.constants import (
    ROLE_FACILITATOR,
    STAGE_ANALYSIS,
    STAGE_BACKLOG,
    STAGE_DEVELOPMENT,
)
from agilesim.core.errors import ConflictError, ForbiddenError, NotFoundError, RuleViolationError
from agilesim.db.enums import (
    CardColumnState,
    EventEffect,
    EventSource,
    EventStatus,
    SessionStatus,
)
from agilesim.db.models import GameEvent, GameSession, ScenarioEvent, Team
from agilesim.repositories.events import EventRepository
from agilesim.repositories.game import GameRepository
from agilesim.repositories.sessions import (
    ParticipantRepository,
    SessionRepository,
    TeamRepository,
)
from agilesim.rules.events import (
    EffectError,
    EffectParams,
    check_effect,
    effect_text,
    template_params,
)
from agilesim.schemas.game import EventCreate, EventOut
from agilesim.services.board import Layout, build_layout, log_move


def event_params(event: GameEvent, template: ScenarioEvent | None) -> EffectParams | None:
    """The effect of an event: its own columns for the facilitator's events, the catalogue's
    rules for a scenario event; None for an own event added before effects existed."""
    effect = event.effect
    if effect is not None:
        return EffectParams(effect, event.effect_stage, event.effect_amount, event.effect_points)
    if template is not None:
        return template_params(
            template.effect, template.effect_amount, template.effect_card_numbers
        )
    return None


def propose_events(session: Session, game: GameSession, day: int) -> None:
    """Put the scenario's events of ``day`` on the session's list, waiting for the facilitator."""
    repo = EventRepository(session)
    for template in repo.scenario_events_for_day(game.scenario_id, day):
        if repo.has_scenario_event(game.id, template.id):
            continue
        repo.add(
            session_id=game.id,
            scenario_event_id=template.id,
            day=day,
            title=template.title,
            description=template.description,
            source=EventSource.TEMPLATE,
            status=EventStatus.PROPOSED,
        )


class EventService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._events = EventRepository(session)
        self._repo = GameRepository(session)
        self._games = SessionRepository(session)
        self._teams = TeamRepository(session)
        self._participants = ParticipantRepository(session)

    # ------------------------------------------------------------------ reading

    def list_events(self, session_id: uuid.UUID, caller_id: uuid.UUID, role: str) -> list[EventOut]:
        game = self._game(session_id)
        if role == ROLE_FACILITATOR:
            self._require_owner(game, caller_id)
        else:
            participant = self._participants.get(caller_id)
            if participant is None or participant.session_id != game.id:
                raise ForbiddenError("You are not a player of this session")
        return [
            self._out(event, template) for event, template in self._events.list_for_session(game.id)
        ]

    # ------------------------------------------------------------------ facilitator actions

    def create_manual(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, body: EventCreate
    ) -> EventOut:
        """An event the facilitator invents on the spot, with an effect the server enforces
        once she applies it (an extension after the supervisor's feedback)."""
        game = self._owned_running(session_id, facilitator_id)
        try:
            params = check_effect(body.effect, body.stage, body.amount, body.points)
        except EffectError as exc:
            raise RuleViolationError(str(exc)) from exc
        event = self._events.add(
            session_id=game.id,
            scenario_event_id=None,
            day=game.current_day,
            title=body.title,
            description=body.description,
            source=EventSource.AI if body.from_ai else EventSource.MANUAL,
            status=EventStatus.PROPOSED,
            effect=params.effect,
            effect_stage=params.stage,
            effect_amount=params.amount,
            effect_points=params.points,
        )
        self._session.commit()
        return self._out(event, None)

    def apply(
        self, session_id: uuid.UUID, event_id: uuid.UUID, facilitator_id: uuid.UUID
    ) -> EventOut:
        game = self._owned_running(session_id, facilitator_id)
        event, template = self._pending_event(game, event_id)
        if event.day != game.current_day:
            # An effect written for one day (for example pulling cards before the WIP limits
            # start on day 5) would break the rules on a later day; it can only be dismissed.
            raise ConflictError(f"This event was for day {event.day}; it can only be dismissed now")
        try:
            params = event_params(event, template)
            if params is not None:
                self._run_effect(game, params)
            now = datetime.now(UTC)
            event.status = EventStatus.APPLIED
            event.confirmed_by = facilitator_id
            event.confirmed_at = now
            event.applied_at = now
            self._session.commit()
        except IntegrityError as exc:
            # A player moved a card that the effect moves too (the movement trigger refuses a
            # card that is no longer where the effect found it).
            self._session.rollback()
            raise ConflictError("The boards changed meanwhile, apply the event again") from exc
        return self._out(event, template)

    def dismiss(
        self, session_id: uuid.UUID, event_id: uuid.UUID, facilitator_id: uuid.UUID
    ) -> EventOut:
        game = self._owned_running(session_id, facilitator_id)
        event, template = self._pending_event(game, event_id)
        event.status = EventStatus.DISMISSED
        self._session.commit()
        return self._out(event, template)

    # ------------------------------------------------------------------ preview (US-24)

    def affected_cards(
        self, game: GameSession, template: ScenarioEvent
    ) -> list[tuple[Team, list[int]]]:
        """The card numbers the event would affect on every team's board, without applying it:
        the allowed list for the AI's wording of the event (US-24)."""
        layout = build_layout(self._repo, game)
        backlog = layout.by_code[STAGE_BACKLOG]
        params = template_params(
            template.effect, template.effect_amount, template.effect_card_numbers
        )
        emergency = self._repo.emergency_scenario_card(game.scenario_id)
        result: list[tuple[Team, list[int]]] = []
        for team in self._teams.list_for_session(game.id):
            numbers: list[int] = []
            match params.effect:
                case EventEffect.PULL_CARDS:
                    waiting = self._repo.backlog_cards(team.id, backlog.id)
                    if params.cards:
                        present = {scenario_card.number for _, scenario_card in waiting}
                        numbers = [n for n in params.cards if n in present]
                    else:
                        numbers = [sc.number for _, sc in waiting[: params.amount or 0]]
                case EventEffect.BLOCK_TOP_CARD:
                    stage = layout.by_code[params.stage or STAGE_DEVELOPMENT]
                    blocked = self._repo.top_cards_in_stage(team.id, stage.id, params.amount or 1)
                    numbers = [scenario_card.number for _, scenario_card in blocked]
                case EventEffect.EMERGENCY_CARD:
                    numbers = [emergency.number] if emergency is not None else []
                case _:
                    numbers = []
            result.append((team, numbers))
        return result

    # ------------------------------------------------------------------ effects

    def _run_effect(self, game: GameSession, params: EffectParams) -> None:
        layout = build_layout(self._repo, game)
        match params.effect:
            case EventEffect.PULL_CARDS:
                self._pull_cards(game, layout, params)
            case EventEffect.BLOCK_TOP_CARD:
                self._block_cards(game, layout, params)
            case EventEffect.EMERGENCY_CARD:
                self._add_emergency_card(game, layout)
            case _:
                # NONE only informs. DEV_ROLL_BONUS needs a choice of each team: applying it lets
                # a team refactor today (GameService.refactor, US-14). SKIP_ROLL and
                # ROLL_MODIFIER change the dice of the day once applied (GameService.roll).
                return

    def _pull_cards(self, game: GameSession, layout: Layout, params: EffectParams) -> None:
        """Every team pulls the named cards still in its backlog (US-11: ID-107, ID-108 and
        ID-106 if it is still there), or without names its most valuable backlog cards,
        whatever the WIP limit."""
        backlog = layout.by_code[STAGE_BACKLOG]
        analysis = layout.by_code[STAGE_ANALYSIS]
        for team in self._teams.list_for_session(game.id):
            # Locked before the first move, in a fixed order, and picked under the lock: no
            # deadlock with a player's spend or move, and no pull of a card a player has just
            # pulled (see GameRepository._ranked).
            waiting = self._repo.backlog_cards(team.id, backlog.id, lock=True)  # best first
            if params.cards:
                by_number = {scenario_card.number: card for card, scenario_card in waiting}
                cards = [by_number[number] for number in params.cards if number in by_number]
            else:
                cards = [card for card, _ in waiting[: params.amount or 0]]
            for card in cards:
                log_move(self._repo, card, game.current_day, analysis, CardColumnState.IN_PROGRESS)

    def _block_cards(self, game: GameSession, layout: Layout, params: EffectParams) -> None:
        """The ``amount`` most valuable cards in the stage get BLOCKED on every
        team's board (day 3: one card in Development); ``points`` of that stage unblock each."""
        stage = layout.by_code[params.stage or STAGE_DEVELOPMENT]
        for team in self._teams.list_for_session(game.id):
            # Locked and picked as in _pull_cards: a card a player moved out of the stage
            # meanwhile is not blocked where it now is (the next card of the stage is).
            targets = self._repo.top_cards_in_stage(
                team.id, stage.id, params.amount or 1, lock=True
            )
            for card, _ in targets:
                card.is_blocked = True
                card.unblock_points = params.points
                self._session.flush()
                self._repo.refresh(card)  # reads updated_at, the moment the block started

    def _add_emergency_card(self, game: GameSession, layout: Layout) -> None:
        """Every team gets the $0 emergency card in Analysis, outside the WIP limits.

        It has no Analysis work, so it enters as ready and can move on at once; until it is Done
        every die goes to it (US-13, ``GameService.spend``)."""
        emergency = self._repo.emergency_scenario_card(game.scenario_id)
        if emergency is None:
            raise RuleViolationError("The scenario has no emergency card")
        work = [
            item
            for item in self._repo.scenario_work(game.scenario_id)
            if item.scenario_card_id == emergency.id
        ]
        backlog = layout.by_code[STAGE_BACKLOG]
        analysis = layout.by_code[STAGE_ANALYSIS]
        for team in self._teams.list_for_session(game.id):
            self._repo.add_cards(team.id, [emergency], work, backlog.id)
            card = next(
                c for c, sc in self._repo.cards_with_scenario(team.id) if sc.id == emergency.id
            )
            squares = self._repo.squares_left(card.id)
            state = (
                CardColumnState.IN_PROGRESS if squares.get(analysis.id) else CardColumnState.READY
            )
            log_move(self._repo, card, game.current_day, analysis, state)

    # ------------------------------------------------------------------ helpers

    def _game(self, session_id: uuid.UUID) -> GameSession:
        game = self._games.get(session_id)
        if game is None:
            raise NotFoundError("Session not found")
        return game

    @staticmethod
    def _require_owner(game: GameSession, facilitator_id: uuid.UUID) -> None:
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")

    def _owned_running(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        # Locked like next_day: an event is never applied, dismissed or added while the day is
        # being closed (m5).
        game = self._games.get_for_update(session_id)
        if game is None:
            raise NotFoundError("Session not found")
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        self._require_owner(game, facilitator_id)
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        return game

    def _pending_event(
        self, game: GameSession, event_id: uuid.UUID
    ) -> tuple[GameEvent, ScenarioEvent | None]:
        found = self._events.get(game.id, event_id)
        if found is None:
            raise NotFoundError("Event not found")
        event, _ = found
        if event.status not in (EventStatus.PROPOSED, EventStatus.CONFIRMED):
            raise ConflictError(f"The event is already {event.status.value}")
        return found

    @staticmethod
    def out_of(event: GameEvent, template: ScenarioEvent | None = None) -> EventOut:
        """The response body of an event (used by the assistant for the events it creates)."""
        return EventService._out(event, template)

    @staticmethod
    def _out(event: GameEvent, template: ScenarioEvent | None) -> EventOut:
        params = event_params(event, template)
        return EventOut(
            id=event.id,
            day=event.day,
            title=event.title,
            description=event.description,
            source=event.source,
            status=event.status,
            effect=params.effect if params else None,
            effect_stage=params.stage if params else None,
            effect_amount=params.amount if params else None,
            effect_points=params.points if params else None,
            effect_text=effect_text(params)
            if params
            else effect_text(EffectParams(EventEffect.NONE)),
            applied_at=event.applied_at,
        )
