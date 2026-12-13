"""Events: a library the facilitator triggers on any day, for the teams she chooses (0017).

The scenario's event cards (Marketing push, Integration error, Testing pile-up, Technical debt,
Critical bug) are no longer tied to a day: the facilitator triggers any of them, or an event of
her own with an enforced effect, and it applies at once to the current day of every chosen team
(``game_event_teams`` records the team and its day). agilesim.rules.events describes and checks
the effects. Events proposed before 0017 that still wait can be applied or dismissed.
"""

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
from agilesim.db.models import GameEvent, GameEventTeam, GameSession, ScenarioEvent, Team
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
from agilesim.schemas.game import EventCreate, EventOut, LibraryEventOut
from agilesim.services.board import Layout, build_layout, log_move


def event_params_of(template: ScenarioEvent) -> EffectParams:
    """The effect of a library event card."""
    return template_params(template.effect, template.effect_amount, template.effect_card_numbers)


def event_params(event: GameEvent, template: ScenarioEvent | None) -> EffectParams | None:
    """The effect of an event: its own columns for the facilitator's events, the catalogue's
    rules for a library event; None for an own event added before effects existed."""
    effect = event.effect
    if effect is not None:
        return EffectParams(effect, event.effect_stage, event.effect_amount, event.effect_points)
    if template is not None:
        return template_params(
            template.effect, template.effect_amount, template.effect_card_numbers
        )
    return None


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
        rows = self._events.list_for_session(game.id)
        targets = self._events.targets(event.id for event, _ in rows)
        return [self._out(event, template, targets[event.id]) for event, template in rows]

    def library(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> list[LibraryEventOut]:
        """The scenario's event cards of the session (its private copy), usable on any day."""
        game = self._game(session_id)
        self._require_owner(game, facilitator_id)
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        out: list[LibraryEventOut] = []
        for template in self._events.library(game.scenario_id):
            params = template_params(
                template.effect, template.effect_amount, template.effect_card_numbers
            )
            out.append(
                LibraryEventOut(
                    code=template.code,
                    title=template.title,
                    description=template.description,
                    effect=template.effect,
                    stage=params.stage,
                    amount=params.amount,
                    points=params.points,
                    effect_text=effect_text(params),
                )
            )
        return out

    # ------------------------------------------------------------------ facilitator actions

    def trigger(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, body: EventCreate
    ) -> EventOut:
        """Trigger a library event or an event of her own now: it applies at once to the current
        day of every chosen team (default: every team still playing)."""
        game = self._owned_running(session_id, facilitator_id)
        teams = self._chosen_teams(game, body.team_ids)
        first_day = min(team.current_day for team in teams)
        template: ScenarioEvent | None = None
        if body.library_code is not None:
            template = self._events.library_event(game.scenario_id, body.library_code)
            if template is None:
                raise NotFoundError(f"No library event {body.library_code!r} in this session")
            self._check_possible(game, event_params_of(template), teams)
            event = self._events.add(
                session_id=game.id,
                scenario_event_id=template.id,
                day=first_day,
                title=template.title,
                description=template.description,
                source=EventSource.TEMPLATE,
                status=EventStatus.PROPOSED,
            )
        else:
            try:
                params = check_effect(body.effect, body.stage, body.amount, body.points)
            except EffectError as exc:
                raise RuleViolationError(str(exc)) from exc
            event = self._events.add(
                session_id=game.id,
                scenario_event_id=None,
                day=first_day,
                title=body.title,
                description=body.description,
                source=EventSource.AI if body.from_ai else EventSource.MANUAL,
                status=EventStatus.PROPOSED,
                effect=params.effect,
                effect_stage=params.stage,
                effect_amount=params.amount,
                effect_points=params.points,
            )
        return self._apply_now(game, event, template, teams, facilitator_id)

    def apply(
        self, session_id: uuid.UUID, event_id: uuid.UUID, facilitator_id: uuid.UUID
    ) -> EventOut:
        """Apply an event that still waits (proposed before 0017): it hits its teams, or every
        team still playing, on each team's current day."""
        game = self._owned_running(session_id, facilitator_id)
        event, template = self._pending_event(game, event_id)
        named = self._events.targets([event.id])[event.id]
        playing = [
            team for team in self._teams.list_for_session(game.id) if team.finished_at is None
        ]
        if named:
            chosen = {target.team_id for target in named}
            playing = [team for team in playing if team.id in chosen]
        if not playing:
            raise ConflictError("The teams of this event have finished the game")
        self._check_possible(game, event_params(event, template), playing)
        return self._apply_now(game, event, template, playing, facilitator_id)

    def dismiss(
        self, session_id: uuid.UUID, event_id: uuid.UUID, facilitator_id: uuid.UUID
    ) -> EventOut:
        game = self._owned_running(session_id, facilitator_id)
        event, template = self._pending_event(game, event_id)
        event.status = EventStatus.DISMISSED
        self._session.commit()
        return self._out(event, template, self._events.targets([event.id])[event.id])

    def _apply_now(
        self,
        game: GameSession,
        event: GameEvent,
        template: ScenarioEvent | None,
        teams: list[Team],
        facilitator_id: uuid.UUID,
    ) -> EventOut:
        try:
            params = event_params(event, template)
            if params is not None:
                self._run_effect(game, params, teams, facilitator_id)
            existing = {
                target.team_id: target for target in self._events.targets([event.id])[event.id]
            }
            for team in teams:
                target = existing.get(team.id)
                if target is None:
                    self._events.add_target(event, team.id, team.current_day)
                else:
                    target.day = team.current_day
            now = datetime.now(UTC)
            event.day = min(team.current_day for team in teams)
            event.status = EventStatus.APPLIED
            event.confirmed_by = facilitator_id
            event.confirmed_at = now
            event.applied_at = now
            self._session.commit()
        except IntegrityError as exc:
            # A player moved a card that the effect moves too (the movement trigger refuses a
            # card that is no longer where the effect found it).
            self._session.rollback()
            raise ConflictError("The boards changed meanwhile, trigger the event again") from exc
        return self._out(event, template, self._events.targets([event.id])[event.id])

    def _check_possible(
        self, game: GameSession, params: EffectParams | None, teams: list[Team]
    ) -> None:
        """Refuse an effect that cannot happen, before anything is written."""
        if params is None or params.effect is not EventEffect.EMERGENCY_CARD:
            return
        emergency = self._repo.emergency_scenario_card(game.scenario_id)
        if emergency is None:
            raise RuleViolationError("The scenario has no emergency card")
        having = [t.name for t in teams if self._repo.has_scenario_card(t.id, emergency.id)]
        if having:
            verb = "has" if len(having) == 1 else "have"
            raise RuleViolationError(f"{', '.join(having)} already {verb} the emergency card")

    def _chosen_teams(self, game: GameSession, team_ids: list[uuid.UUID] | None) -> list[Team]:
        """The teams an event hits: the chosen ones, or every team still playing."""
        teams = self._teams.list_for_session(game.id)
        if team_ids is None:
            playing = [team for team in teams if team.finished_at is None]
            if not playing:
                raise ConflictError("Every team has finished the game")
            return playing
        if not team_ids:
            raise RuleViolationError("Choose at least one team")
        by_id = {team.id: team for team in teams}
        if any(team_id not in by_id for team_id in team_ids):
            raise NotFoundError("Team not found in this session")
        wanted = set(team_ids)
        chosen = [team for team in teams if team.id in wanted]  # the session's order: locks
        finished = [team.name for team in chosen if team.finished_at is not None]
        if finished:
            verb = "has" if len(finished) == 1 else "have"
            raise ConflictError(f"{', '.join(finished)} {verb} finished the game")
        return chosen

    # ------------------------------------------------------------------ preview (US-24)

    def affected_cards(
        self,
        game: GameSession,
        template: ScenarioEvent,
        team_ids: list[uuid.UUID] | None = None,
    ) -> list[tuple[Team, list[int]]]:
        """The card numbers the event would affect on the board of every team (or of the teams
        in ``team_ids``), without applying it: the allowed list for the AI's wording (US-24)."""
        layout = build_layout(self._repo, game)
        backlog = layout.by_code[STAGE_BACKLOG]
        params = template_params(
            template.effect, template.effect_amount, template.effect_card_numbers
        )
        emergency = self._repo.emergency_scenario_card(game.scenario_id)
        result: list[tuple[Team, list[int]]] = []
        for team in self._teams.list_for_session(game.id):
            if team_ids is not None and team.id not in team_ids:
                continue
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

    def _run_effect(
        self,
        game: GameSession,
        params: EffectParams,
        teams: list[Team],
        facilitator_id: uuid.UUID,
    ) -> None:
        layout = build_layout(self._repo, game)
        match params.effect:
            case EventEffect.PULL_CARDS:
                self._pull_cards(layout, params, teams, facilitator_id)
            case EventEffect.BLOCK_TOP_CARD:
                self._block_cards(layout, params, teams)
            case EventEffect.EMERGENCY_CARD:
                self._add_emergency_card(game, layout, teams, facilitator_id)
            case _:
                # NONE only informs. DEV_ROLL_BONUS needs a choice of each team: the event lets
                # a team refactor on that day (GameService.refactor, US-14). SKIP_ROLL and
                # ROLL_MODIFIER change the dice of the team's day (GameService.roll).
                return

    def _pull_cards(
        self, layout: Layout, params: EffectParams, teams: list[Team], facilitator_id: uuid.UUID
    ) -> None:
        """Every chosen team pulls the named cards still in its backlog (US-11: ID-107, ID-108
        and ID-106 if it is still there), or without names its most valuable backlog cards,
        whatever the WIP limit. The pulled cards entered Analysis today (one step a day)."""
        backlog = layout.by_code[STAGE_BACKLOG]
        analysis = layout.by_code[STAGE_ANALYSIS]
        for team in teams:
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
                has_work = self._repo.squares_left(card.id).get(analysis.id)
                state = CardColumnState.IN_PROGRESS if has_work else CardColumnState.READY
                log_move(
                    self._repo,
                    card,
                    team.current_day,
                    analysis,
                    state,
                    actor_facilitator_id=facilitator_id,
                )

    def _block_cards(self, layout: Layout, params: EffectParams, teams: list[Team]) -> None:
        """The ``amount`` most valuable cards in the stage get BLOCKED on every chosen team's
        board (Integration error: one card in Development); ``points`` of that stage unblock
        each."""
        stage = layout.by_code[params.stage or STAGE_DEVELOPMENT]
        for team in teams:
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

    def _add_emergency_card(
        self, game: GameSession, layout: Layout, teams: list[Team], facilitator_id: uuid.UUID
    ) -> None:
        """Every chosen team gets the $0 emergency card in Analysis, outside the WIP limits.

        It has no Analysis work, so it enters as ready; it moves on from the team's next day,
        and once it can take points every die goes to it until it is Done (US-13,
        ``GameService.spend``)."""
        emergency = self._repo.emergency_scenario_card(game.scenario_id)
        if emergency is None:  # refused before (_check_possible)
            raise RuleViolationError("The scenario has no emergency card")
        work = [
            item
            for item in self._repo.scenario_work(game.scenario_id)
            if item.scenario_card_id == emergency.id
        ]
        backlog = layout.by_code[STAGE_BACKLOG]
        analysis = layout.by_code[STAGE_ANALYSIS]
        for team in teams:
            self._repo.add_cards(team.id, [emergency], work, backlog.id)
            card = next(
                c for c, sc in self._repo.cards_with_scenario(team.id) if sc.id == emergency.id
            )
            squares = self._repo.squares_left(card.id)
            state = (
                CardColumnState.IN_PROGRESS if squares.get(analysis.id) else CardColumnState.READY
            )
            log_move(
                self._repo,
                card,
                team.current_day,
                analysis,
                state,
                actor_facilitator_id=facilitator_id,
            )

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
        # Locked like closing a team's day: an event never hits a team while its day is being
        # closed, so it lands on the day the team is on (m5).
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
    def out_of(
        event: GameEvent,
        template: ScenarioEvent | None = None,
        targets: list[GameEventTeam] | None = None,
    ) -> EventOut:
        """The response body of an event (used by the assistant for the events it shows)."""
        return EventService._out(event, template, targets or [])

    @staticmethod
    def _out(
        event: GameEvent, template: ScenarioEvent | None, targets: list[GameEventTeam]
    ) -> EventOut:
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
            team_ids=[target.team_id for target in targets],
            team_days={
                str(target.team_id): target.day for target in targets if target.day is not None
            },
        )
